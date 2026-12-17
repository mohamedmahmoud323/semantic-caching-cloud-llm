"""Cleaning, clustering, splitting and stream rules on a small synthetic corpus."""

import json
import os
import subprocess
import sys
from collections import Counter

import pytest

from semcache.config import PROJECT_ROOT
from semcache.dataprep.qqp import build_corpus, split_corpus
from semcache.dataprep.streams import build_stream
from semcache.experiments import assert_no_leakage


def _rows(groups=120):
    """Each group: two wordings of one question, plus a non-duplicate neighbour."""
    rows, n = [], 0
    for g in range(groups):
        a, b, c = f"how do i {g}?", f"what is the way to {g}?", f"why do i {g}?"
        for q1, q2, label, i1, i2 in ((a, b, "1", 3 * g, 3 * g + 1),
                                      (a, c, "0", 3 * g, 3 * g + 2)):
            rows.append([str(n), str(i1), str(i2), q1, q2, label])
            n += 1
    return rows


def test_cleaning_counts_and_clusters():
    rows = [
        ["0", "1", "2", "What is AWS?", "Explain AWS", "1"],
        ["1", "2", "3", "explain  aws", "Define AWS", "1"],   # same text, merged
        ["2", "1", "2", "What is AWS?", "Explain AWS", "1"],  # repeated pair
        ["3", "4", "5", "What is S3?", "", "0"],              # empty
        ["4", "6", "7", "???", "What is EC2?", "0"],          # nothing to match on
        ["5", "8", "9", "Same text", "same TEXT", "0"],       # contradicts itself
        ["6", "10", "11", "p1", "p2", "1"],
        ["7", "10", "11", "p1", "p2", "0"],                   # conflicting labels
        ["8", "12", "13", "r1", "r2", "9"],                   # invalid label
    ]
    corpus = build_corpus(rows)
    stats = corpus.stats
    assert stats["repeated_pair_rows"] == 2  # rows 2 and 7
    assert stats["dropped_empty_question"] == 1
    assert stats["dropped_no_alphanumeric"] == 1
    assert stats["dropped_same_text_negative"] == 1
    assert stats["dropped_conflicting_label_pairs"] == 1
    assert stats["dropped_malformed"] == 1
    aws = corpus.cluster_of[:3]  # What is AWS / Explain AWS / Define AWS
    assert len(set(aws)) == 1


def test_contradictory_and_oversize_clusters_are_excluded():
    chain = [["0", "1", "2", "a", "b", "1"], ["1", "2", "3", "b", "c", "1"],
             ["2", "1", "3", "a", "c", "0"]]
    corpus = build_corpus(chain)
    assert corpus.stats["excluded_clusters_contradictory"] == 1
    assert corpus.excluded == {0, 1, 2}

    big = build_corpus(chain[:2], max_cluster_size=2)
    assert big.stats["excluded_clusters_oversize_only"] == 1


def test_split_is_disjoint_and_seeded():
    corpus = build_corpus(_rows())
    first = split_corpus(corpus, 5)
    assert not set(first["calibration"].clusters) & set(first["test"].clusters)
    assert first["calibration"].pairs == split_corpus(corpus, 5)["calibration"].pairs
    assert first["calibration"].clusters != split_corpus(corpus, 6)["calibration"].clusters
    for split in first.values():
        members = {n for nodes in split.clusters.values() for n in nodes}
        assert all(a in members and b in members for a, b, _ in split.pairs)


def test_stream_mix_and_category_meaning():
    corpus = build_corpus(_rows(400))
    splits = split_corpus(corpus, 5)
    split = splits["calibration"]
    items = build_stream(corpus, split, 60, seed=1)
    assert Counter(i.category for i in items) == {
        "unrelated": 24, "paraphrase": 18, "exact_repeat": 9, "hard_negative": 9,
    }
    node_of = {t: n for n, t in enumerate(corpus.texts)}
    texts, clusters = [], set()
    for item in items:
        node = node_of[item.text]
        if item.category == "exact_repeat":
            assert item.text in texts
        else:
            assert item.text not in texts
        if item.category == "paraphrase":
            assert any(corpus.texts[p] in texts for p in split.positive_partners[node])
        if item.category == "unrelated":
            assert item.cluster_id not in clusters
        if item.category == "hard_negative":
            assert item.cluster_id not in clusters
            assert any(corpus.texts[p] in texts for p in split.negative_partners[node])
        texts.append(item.text)
        clusters.add(item.cluster_id)

    other = build_stream(corpus, splits["test"], 60, seed=1)
    assert_no_leakage(items, other)
    assert items == build_stream(corpus, split, 60, seed=1)
    assert items != build_stream(corpus, split, 60, seed=2)


def test_same_streams_under_different_hash_seeds():
    code = (
        "import sys, json; sys.path[:0] = ['src', 'tests']\n"
        "from test_dataprep import _rows\n"
        "from semcache.dataprep.qqp import build_corpus, split_corpus\n"
        "from semcache.dataprep.streams import build_stream\n"
        "c = build_corpus(_rows(200)); s = split_corpus(c, 5)['calibration']\n"
        "print(json.dumps([i.text for i in build_stream(c, s, 40, 1)]))\n"
    )
    outputs = []
    for seed in ("1", "2"):
        run = subprocess.run(
            [sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True,
            env=os.environ | {"PYTHONHASHSEED": seed}, check=True,
        )
        outputs.append(json.loads(run.stdout))
    assert outputs[0] == outputs[1]


def test_shares_must_sum_to_one():
    corpus = build_corpus(_rows())
    split = split_corpus(corpus, 5)["calibration"]
    with pytest.raises(ValueError):
        build_stream(corpus, split, 10, 1, {"unrelated": 0.5})
