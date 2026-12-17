"""Calibration arithmetic and rules, with hand-worked values."""

import numpy as np
import pytest

from conftest import FakeLLM, TableEmbedder
from semcache.cache import SemanticCache
from semcache.calibration import calibrate, pairwise_metrics, replay, select_threshold
from semcache.embeddings.cache import embed_cached
from semcache.experiments import WorkloadItem
from semcache.fingerprint import config_fingerprint
from semcache.pipeline import handle_query

# 2-D unit directions given by angle, so cosine similarity is cos(difference).
ANGLES = {"q0": 0, "q1": 10, "q2": 40, "q3": 90, "q4": 95, "q5": 35}
CLUSTERS = {"q0": "A", "q1": "A", "q2": "B", "q3": "C", "q4": "C", "q5": "A"}
TABLE = {k: [np.cos(np.radians(a)), np.sin(np.radians(a))] for k, a in ANGLES.items()}
STREAM = [WorkloadItem(f"calibration-{k}", k, CLUSTERS[k], "x") for k in TABLE]
VECTORS = TableEmbedder(TABLE).encode(list(TABLE))


def test_pairwise_metrics_hand_worked():
    scores = [0.95, 0.90, 0.60, 0.92, 0.50]
    labels = [1, 1, 1, 0, 0]
    row = pairwise_metrics(scores, labels, 0.90)
    assert (row["tp"], row["fp"], row["fn"], row["tn"]) == (2, 1, 1, 1)
    assert row["precision"] == pytest.approx(2 / 3)
    assert row["recall"] == pytest.approx(2 / 3)
    assert row["f1"] == pytest.approx(2 / 3)
    assert row["false_positive_rate"] == pytest.approx(1 / 2)
    assert row["false_negative_rate"] == pytest.approx(1 / 3)
    assert pairwise_metrics(scores, labels, 0.99)["precision"] is None  # nothing predicted


def test_replay_depends_on_stream_order_and_counts_wrong_reuse():
    clusters = [CLUSTERS[k] for k in TABLE]
    # cos 30 deg = .866. At .85: q1 reuses q0; q2 (30 deg from q1) is a miss because
    # q1 was never cached; q4 reuses q3; q5 reuses q2 (5 deg) although clusters differ.
    assert replay(VECTORS, clusters, 0.85) == (3, 1)
    assert replay(VECTORS, clusters, 1.0) == (0, 0)


def test_replay_matches_the_real_cache(store):
    llm = FakeLLM()
    for threshold in (0.5, 0.85, 0.99):
        embedder = TableEmbedder(TABLE)
        cache = SemanticCache(store, embedder, threshold, f"n{threshold}",
                              config_fingerprint(llm, embedder))
        records = [handle_query(i.text, i.query_id, "r", cache, llm).record for i in STREAM]
        hits = sum(r.cache_hit for r in records)
        wrong = sum(
            r.cache_hit and CLUSTERS[r.matched_query_id.removeprefix("calibration-")]
            != CLUSTERS[r.query_id.removeprefix("calibration-")]
            for r in records
        )
        assert (hits, wrong) == replay(VECTORS, [i.cluster_id for i in STREAM], threshold)


def test_selection_rule():
    rows = [
        {"threshold": 0.7, "hit_rate": 0.9, "incorrect_hit_rate": 0.30},
        {"threshold": 0.8, "hit_rate": 0.5, "incorrect_hit_rate": 0.02},
        {"threshold": 0.9, "hit_rate": 0.5, "incorrect_hit_rate": 0.01},
        {"threshold": 0.95, "hit_rate": 0.2, "incorrect_hit_rate": 0.00},
    ]
    assert select_threshold(rows, 0.02)["threshold"] == 0.9  # tie: the stricter one
    assert select_threshold(rows, 0.50)["threshold"] == 0.7
    with pytest.raises(ValueError):
        select_threshold(rows[:1], 0.02)


def test_calibrate_reports_edges_and_refuses_the_test_split():
    scores, labels = [0.9, 0.1], [1, 0]
    result = calibrate([STREAM], [VECTORS], scores, labels, 0.2, [0.99, 0.85])
    assert result.threshold == 0.85 and result.at_grid_edge
    assert result.hit_rate == pytest.approx(0.5)
    assert result.incorrect_hit_rate == pytest.approx(1 / 6)

    leaked = [WorkloadItem("test-s1-0", "q0", "A", "x")]
    with pytest.raises(ValueError, match="calibration-split"):
        calibrate([leaked], [VECTORS[:1]], scores, labels, 0.2, [0.9])


def test_embedding_cache_is_keyed_by_precision_and_revision(tmp_path):
    embedder = TableEmbedder(TABLE)
    embedder.dtype = "float32"
    embed_cached(embedder, ["q0"], tmp_path)
    embed_cached(embedder, ["q0"], tmp_path)
    assert embedder.calls == 1
    embedder.dtype = "bfloat16"
    embed_cached(embedder, ["q0"], tmp_path)
    embedder.revision = "other"
    embed_cached(embedder, ["q0"], tmp_path)
    assert embedder.calls == 3
