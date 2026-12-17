"""Threshold calibration for arm A3, on the calibration split only.

Two levels are reported and must not be confused:

pairwise  is cosine(q1, q2) >= t for labelled duplicate pairs? Precision, recall,
          F1, false-positive and false-negative rate. Precision depends on the
          share of positive pairs, which is reported.
replay    each calibration stream is replayed IN ORDER through an initially empty
          cache, because what is cached depends on earlier hits and misses.
          Gives hit rate and incorrect-hit rate. No LLM call is needed.

Both measure QUESTION EQUIVALENCE (dataset labels), not whether an LLM answer is
reusable. Selection rule, fixed before any data was seen: highest mean replay hit
rate with mean incorrect-hit rate <= epsilon; ties go to the higher threshold.
"""

from dataclasses import dataclass

import numpy as np

from ..cache.semantic import is_hit
from ..experiments.workload import WorkloadItem
from ..search.faiss_index import VectorIndex


@dataclass(frozen=True)
class CalibrationResult:
    threshold: float
    epsilon: float
    hit_rate: float
    incorrect_hit_rate: float
    at_grid_edge: bool
    replay: list[dict]    # per threshold, averaged over streams
    pairwise: list[dict]  # per threshold


def pairwise_metrics(scores, labels, threshold: float) -> dict:
    scores, labels = np.asarray(scores), np.asarray(labels, dtype=bool)
    predicted = scores >= threshold
    tp = int(np.sum(predicted & labels))
    fp = int(np.sum(predicted & ~labels))
    fn = int(np.sum(~predicted & labels))
    tn = int(np.sum(~predicted & ~labels))

    def ratio(a, b):
        return a / b if b else None

    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    f1 = ratio(2 * tp, 2 * tp + fp + fn)
    return {
        "threshold": threshold, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision, "recall": recall, "f1": f1,
        "false_positive_rate": ratio(fp, fp + tn),
        "false_negative_rate": ratio(fn, fn + tp),
    }


def replay(vectors: np.ndarray, clusters: list[str], threshold: float) -> tuple[int, int]:
    """(hits, incorrect hits) of a semantic cache over one ordered stream."""
    index = VectorIndex(vectors.shape[1])
    hits = incorrect = 0
    for position, vector in enumerate(vectors):
        found = index.search(vector)
        if found and is_hit(found[0][1], threshold):
            hits += 1
            incorrect += clusters[found[0][0]] != clusters[position]
        else:
            index.add([position], [vector])
    return hits, incorrect


def select_threshold(rows: list[dict], epsilon: float) -> dict:
    feasible = [r for r in rows if r["incorrect_hit_rate"] <= epsilon]
    if not feasible:
        raise ValueError(f"no candidate threshold keeps the incorrect-hit rate <= {epsilon}")
    return max(feasible, key=lambda r: (r["hit_rate"], r["threshold"]))


def calibrate(
    streams: list[list[WorkloadItem]],
    stream_vectors: list[np.ndarray],
    pair_scores,
    pair_labels,
    epsilon: float,
    candidates: list[float],
) -> CalibrationResult:
    for stream, vectors in zip(streams, stream_vectors, strict=True):
        if any(not item.query_id.startswith("calibration-") for item in stream):
            raise ValueError("calibration must only see calibration-split requests")
        if len(stream) != len(vectors):
            raise ValueError("one embedding per request is required")
    candidates = sorted(candidates)

    rows = []
    for threshold in candidates:
        hit_rates, error_rates = [], []
        for stream, vectors in zip(streams, stream_vectors):
            hits, incorrect = replay(vectors, [i.cluster_id for i in stream], threshold)
            hit_rates.append(hits / len(stream))
            error_rates.append(incorrect / len(stream))
        rows.append({
            "threshold": threshold,
            "hit_rate": float(np.mean(hit_rates)),
            "hit_rate_min": min(hit_rates),
            "hit_rate_max": max(hit_rates),
            "incorrect_hit_rate": float(np.mean(error_rates)),
            "incorrect_hit_rate_min": min(error_rates),
            "incorrect_hit_rate_max": max(error_rates),
        })

    chosen = select_threshold(rows, epsilon)
    return CalibrationResult(
        threshold=chosen["threshold"],
        epsilon=epsilon,
        hit_rate=chosen["hit_rate"],
        incorrect_hit_rate=chosen["incorrect_hit_rate"],
        at_grid_edge=chosen["threshold"] in (candidates[0], candidates[-1]),
        replay=rows,
        pairwise=[pairwise_metrics(pair_scores, pair_labels, t) for t in candidates],
    )
