"""Turn the raw QQP file into splits, pair files, workload streams and a manifest.

Outputs with question text go to data/processed (never committed). The manifest
holds only counts and checksums and is written to docs/dataset.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from _bootstrap import ROOT

from semcache.dataprep.qqp import build_corpus, read_tsv, split_corpus
from semcache.dataprep.streams import DEFAULT_SHARES, build_stream
from semcache.experiments.workload import assert_no_leakage, save_workload
from semcache.text import normalise

RAW = ROOT / "data" / "raw" / "quora_duplicate_questions.tsv"
RAW_SHA256 = "b3350dbb1d98db1f5abca85d736ba514bf4da253fae53939303d79fe921ec7c8"
SPLIT_SEED = 20261212
STREAM_SEEDS = [1, 2, 3]
STREAM_SIZE = 2000
MAX_CLUSTER = 30

SOURCE = {
    "name": "Quora Question Pairs (First Quora Dataset Release)",
    "url": "https://qim.fs.quoracdn.net/quora_duplicate_questions.tsv",
    "kaggle_listing": "https://www.kaggle.com/datasets/quora/question-pairs-dataset (version 2)",
    "downloaded": "2026-12-12",
    "licence": "Subject to Quora's Terms of Service, allowing for non-commercial use "
               "(text of the Kaggle listing; the Terms of Service page itself was not read)",
    "server_last_modified": "2017-03-06",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=RAW)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "processed")
    parser.add_argument("--manifest", type=Path, default=ROOT / "docs" / "dataset" / "manifest.json")
    args = parser.parse_args(argv)

    raw_digest = sha256(args.raw)
    if raw_digest != RAW_SHA256:
        raise SystemExit(f"raw file checksum mismatch: {raw_digest}")
    corpus = build_corpus(read_tsv(args.raw), MAX_CLUSTER)
    splits = split_corpus(corpus, SPLIT_SEED)

    files, split_stats = {}, {}
    all_items = {}
    for name, split in splits.items():
        folder = args.out / name
        folder.mkdir(parents=True, exist_ok=True)
        pairs_path = folder / "pairs.jsonl"
        pairs_path.write_bytes("".join(
            json.dumps({"q1": corpus.texts[a], "q2": corpus.texts[b],
                        "c1": corpus.cluster_of[a], "c2": corpus.cluster_of[b], "label": y}) + "\n"
            for a, b, y in split.pairs
        ).encode("utf-8"))
        files[f"{name}/pairs.jsonl"] = sha256(pairs_path)

        positives = sum(y for _, _, y in split.pairs)
        split_stats[name] = {
            "clusters": len(split.clusters),
            "questions": sum(len(n) for n in split.clusters.values()),
            "pairs": len(split.pairs),
            "positive_pairs": positives,
            "negative_pairs": len(split.pairs) - positives,
            "positive_share": positives / len(split.pairs),
            "streams": {},
        }
        all_items[name] = []
        for seed in STREAM_SEEDS:
            items = build_stream(corpus, split, STREAM_SIZE, seed)
            all_items[name] += items
            path = folder / f"workload_seed{seed}.jsonl"
            files[f"{name}/{path.name}"] = save_workload(items, path)
            split_stats[name]["streams"][f"seed{seed}"] = {
                "requests": len(items),
                "categories": dict(sorted(Counter(i.category for i in items).items())),
                "distinct_texts": len({i.text for i in items}),
                "distinct_clusters": len({i.cluster_id for i in items}),
            }

    assert_no_leakage(all_items["calibration"], all_items["test"])
    # The same guarantee over every usable question, not only those in the streams.
    owned = {
        name: {normalise(corpus.texts[n]) for nodes in split.clusters.values() for n in nodes}
        for name, split in splits.items()
    }
    shared_texts = len(owned["calibration"] & owned["test"])
    shared_clusters = len(set(splits["calibration"].clusters) & set(splits["test"].clusters))
    if shared_texts or shared_clusters:
        raise SystemExit(f"leakage: {shared_clusters} clusters, {shared_texts} texts")

    total_pairs = sum(len(s.pairs) for s in splits.values())
    manifest = {
        "source": SOURCE | {"raw_sha256": raw_digest, "raw_bytes": args.raw.stat().st_size},
        "parameters": {
            "split_seed": SPLIT_SEED, "calibration_fraction": 0.5,
            "max_cluster_size": MAX_CLUSTER, "stream_seeds": STREAM_SEEDS,
            "stream_size": STREAM_SIZE, "shares": DEFAULT_SHARES,
        },
        "cleaning": corpus.stats,
        "pairs_unused_across_splits_or_excluded":
            len(corpus.positives) + len(corpus.negatives) - total_pairs,
        "splits": split_stats,
        "leakage_check": {"shared_clusters": shared_clusters, "shared_texts": shared_texts},
        "files_sha256": files,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
