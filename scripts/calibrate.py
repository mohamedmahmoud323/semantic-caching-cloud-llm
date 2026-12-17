"""Select the semantic threshold on the calibration split (local, no LLM).

Reads only data/processed/calibration. Writes counts and scores, never question
text, to docs/calibration.
"""

import argparse
import csv
import json
import random
from dataclasses import asdict
from pathlib import Path

from _bootstrap import ROOT

from semcache.calibration import calibrate
from semcache.config import Settings
from semcache.embeddings.cache import embed_cached
from semcache.embeddings.sentence_transformer import SentenceTransformerEmbedder
from semcache.experiments.workload import load_workload
from semcache.plots import plot_calibration

EPSILON = 0.02                 # fixed in Phase 0, before any data was seen
SENSITIVITY = [0.01, 0.05]
PAIR_SAMPLE = 20000
PAIR_SEED = 7


def grid(low: float, high: float, step: float = 0.005) -> list[float]:
    return [round(low + i * step, 3) for i in range(round((high - low) / step) + 1)]


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--low", type=float, default=0.70)
    # Planned range was 0.70-0.95. No threshold in it met epsilon on calibration data,
    # so the upper end was extended.
    parser.add_argument("--high", type=float, default=0.995)
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "calibration")
    args = parser.parse_args(argv)

    settings = Settings()
    embedder = SentenceTransformerEmbedder(
        settings.embedding_model, settings.embedding_revision,
        cache_dir=settings.model_cache_dir, local_files_only=True,
    )
    data = ROOT / "data" / "processed" / "calibration"
    cache = ROOT / "data" / "embeddings"

    paths = sorted(data.glob("workload_seed*.jsonl"))
    streams = [load_workload(p) for p in paths]
    vectors = [embed_cached(embedder, [i.text for i in s], cache) for s in streams]

    with open(data / "pairs.jsonl", encoding="utf-8") as handle:
        pairs = [json.loads(line) for line in handle]
    pairs = random.Random(PAIR_SEED).sample(pairs, min(PAIR_SAMPLE, len(pairs)))
    first = embed_cached(embedder, [p["q1"] for p in pairs], cache)
    second = embed_cached(embedder, [p["q2"] for p in pairs], cache)
    scores = (first * second).sum(axis=1).clip(-1, 1)
    labels = [p["label"] for p in pairs]

    candidates = grid(args.low, args.high)
    result = calibrate(streams, vectors, scores, labels, EPSILON, candidates)
    sensitivity = {}
    for epsilon in SENSITIVITY:
        try:
            other = calibrate(streams, vectors, scores, labels, epsilon, candidates)
            sensitivity[str(epsilon)] = {
                "threshold": other.threshold, "hit_rate": other.hit_rate,
                "incorrect_hit_rate": other.incorrect_hit_rate,
                "at_grid_edge": other.at_grid_edge,
            }
        except ValueError as exc:
            sensitivity[str(epsilon)] = {"threshold": None, "reason": str(exc)}

    args.out.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": "preliminary: local CPU, calibration split only, question equivalence only",
        "embedding_model": embedder.model_id,
        "embedding_revision": embedder.revision,
        "objective": "max mean replay hit rate subject to mean incorrect-hit rate <= epsilon",
        "streams": [p.name for p in paths],
        "requests_per_stream": len(streams[0]),
        "pair_sample": len(pairs),
        "pair_positive_share": sum(labels) / len(labels),
        "grid": [candidates[0], candidates[-1], 0.005],
        "planned_grid": [0.70, 0.95],
        **{k: v for k, v in asdict(result).items() if k not in ("replay", "pairwise")},
        "pairwise_at_threshold": next(
            r for r in result.pairwise if r["threshold"] == result.threshold
        ),
        "sensitivity": sensitivity,
    }
    (args.out / "calibration.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    for name, rows in (("replay", result.replay), ("pairwise", result.pairwise)):
        with open(args.out / f"{name}_curve.csv", "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    plot_calibration(
        result, scores, labels, args.out,
        "Preliminary: calibration split, local CPU. Question equivalence, not answer reuse.",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
