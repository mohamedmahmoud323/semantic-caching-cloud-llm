"""Cache decisions only, no LLM: hit rate and incorrect-reuse rate of the four approaches.

    python deploy/sandbox/decisions.py calibration --check --out <folder>
    python deploy/sandbox/decisions.py test --final-evaluation --out <folder>

A hit or miss depends only on the questions, so these rates do not need the model. They say
nothing about latency, tokens or answer correctness. The rules are those of the running cache:
a miss is stored, and a question too long for the embedding model is never reused or stored.
"""

import argparse
import json
from pathlib import Path

from semcache.calibration.loader import calibrated_threshold
from semcache.cache.semantic import is_hit
from semcache.config import Settings
from semcache.embeddings.sentence_transformer import SentenceTransformerEmbedder
from semcache.experiments.runner import FIXED_THRESHOLD
from semcache.experiments.workload import file_sha256, load_workload
from semcache.search.faiss_index import VectorIndex
from semcache.text import normalise

ROOT = Path(__file__).resolve().parents[2]
PREFIX = 50  # requests of the real-model run

# (hits, incorrect hits) of the three calibration streams, from
# docs/calibration/replay_curve.csv (min, the third value from the mean, max; 2,000 each).
# Declared before the first cloud validation, with these tolerances.
CALIBRATION_TARGETS = {
    "semantic_fixed": ([1213, 1214, 1222], [447, 453, 487]),
    "semantic_calibrated": ([555, 559, 563], [36, 38, 46]),
}
PER_STREAM_TOLERANCE = 3
TOTAL_TOLERANCE = 5


def exact_match(items):
    """One (hit, correct) pair per request; correct is None on a miss."""
    seen, out = {}, []
    for item in items:
        key = normalise(item.text)
        if key in seen:
            out.append((True, seen[key] == item.cluster_id))
        else:
            seen[key] = item.cluster_id
            out.append((False, None))
    return out


def semantic(vectors, clusters, fits, threshold):
    index, out = VectorIndex(vectors.shape[1]), []
    for position, vector in enumerate(vectors):
        if not fits[position]:
            out.append((False, None))
            continue
        found = index.search(vector)
        if found and is_hit(found[0][1], threshold):
            out.append((True, clusters[found[0][0]] == clusters[position]))
        else:
            index.add([position], [vector])
            out.append((False, None))
    return out


def rates(decisions):
    hits = sum(hit for hit, _ in decisions)
    incorrect = sum(hit and not correct for hit, correct in decisions)
    n = len(decisions)
    return {
        "requests": n, "hits": hits, "incorrect_hits": incorrect,
        "hit_rate": round(hits / n, 4), "incorrect_hit_rate": round(incorrect / n, 4),
    }


def check(rows):
    """Compare calibration counts with the known ones; return the list of failures."""
    failures = []
    for arm, targets in CALIBRATION_TARGETS.items():
        for field, expected in zip(("hits", "incorrect_hits"), targets):
            got = sorted(r[field] for r in rows if r["arm"] == arm)
            apart = max(abs(a - b) for a, b in zip(got, expected, strict=True))
            total = abs(sum(got) - sum(expected))
            ok = apart <= PER_STREAM_TOLERANCE and total <= TOTAL_TOLERANCE
            print(f"check {arm} {field}: got {got} expected {expected} "
                  f"{'OK' if ok else 'FAIL'}", flush=True)
            if not ok:
                failures.append(f"{arm} {field}")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", choices=["calibration", "test"])
    parser.add_argument("--final-evaluation", action="store_true")
    parser.add_argument("--check", action="store_true",
                        help="calibration only: fail unless the known counts are reproduced")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.split == "test" and not args.final_evaluation:
        raise SystemExit("the test split is reserved for the final evaluation")
    if args.check and args.split != "calibration":
        raise SystemExit("--check is for the calibration split")

    settings = Settings()
    manifest = json.loads((ROOT / "docs/dataset/manifest.json").read_text("utf-8"))
    embedder = SentenceTransformerEmbedder(
        settings.embedding_model, settings.embedding_revision,
        cache_dir=settings.model_cache_dir, local_files_only=True,
    )
    thresholds = {"semantic_fixed": FIXED_THRESHOLD,
                  "semantic_calibrated": calibrated_threshold(settings)}
    fits_rule = getattr(embedder, "fits", None)
    rows, per_request = [], {}
    for seed in (1, 2, 3):
        name = f"{args.split}/workload_seed{seed}.jsonl"
        path = ROOT / "data/processed" / name
        if file_sha256(path) != manifest["files_sha256"][name]:
            raise SystemExit(f"{name} does not match the dataset manifest")
        items = load_workload(path)
        vectors = embedder.encode([i.text for i in items])
        clusters = [i.cluster_id for i in items]
        fits = [fits_rule is None or bool(fits_rule(i.text)) for i in items]
        results = {"no_cache": [(False, None)] * len(items), "exact_match": exact_match(items)}
        for arm, threshold in thresholds.items():
            results[arm] = semantic(vectors, clusters, fits, threshold)
        for arm, decisions in results.items():
            rows.append({"split": args.split, "seed": seed, "arm": arm,
                         "threshold": thresholds.get(arm), "too_long_to_embed": fits.count(False),
                         **rates(decisions),
                         f"first_{PREFIX}": rates(decisions[:PREFIX])})
            print(rows[-1], flush=True)
            per_request[f"seed{seed}/{arm}"] = [
                [items[i].query_id, hit, correct]
                for i, (hit, correct) in enumerate(decisions[:PREFIX])
            ]

    failures = check(rows) if args.check else []
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"decisions_{args.split}.json").write_text(json.dumps(rows, indent=2))
    (args.out / f"decisions_{args.split}_first{PREFIX}.json").write_text(json.dumps(per_request))
    if failures:
        raise SystemExit(f"calibration check failed: {failures}")


if __name__ == "__main__":
    main()
