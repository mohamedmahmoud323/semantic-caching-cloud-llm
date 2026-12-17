# Dataset: Quora Question Pairs (first Quora release)

| Item | Value |
|---|---|
| File | `quora_duplicate_questions.tsv` |
| Source | `http://qim.fs.quoracdn.net/quora_duplicate_questions.tsv` (Quora's release page "First Quora Dataset Release: Question Pairs"; also the Kaggle dataset listing `quora/question-pairs-dataset`) |
| Size / SHA-256 | 58,176,133 bytes / `b3350dbb1d98db1f5abca85d736ba514bf4da253fae53939303d79fe921ec7c8` (same as `raw_sha256` in `manifest.json`) |
| Licence statement | "subject to our Terms of Service, allowing for non-commercial use" (Quora release page); the Kaggle listing says the same. Both were read on 18 Dec 2026. Neither forbids private storage or analysis; this project is non-commercial academic work. |
| Not covered | The Kaggle *competition* rules ("Quora Question Pairs" competition) apply to the competition's own files, not to this TSV. |

## Where it lives

* **Not in this repository, not published, not public.** `data/` is git-ignored; derived workloads are not published either.
* **Private S3 bucket (project bucket, `raw/` prefix):** the unmodified original, for academic research only. The bucket has Block Public Access on (all four settings), default encryption SSE-S3 (AES-256) and versioning enabled.
* `processed/` holds the derived split files and workloads (8 objects, 48,376,351 bytes); `results/` holds run results and evidence.

## Integrity (17 Dec 2026 UTC, CloudShell)

1. The local file hashed to the `raw_sha256` above.
2. It was uploaded with `put-object --checksum-algorithm SHA256`; S3 verified the whole object on its side and reports `ChecksumSHA256` = `szUNux2Y2x9avKhdc2ulFL9NolP65Tk5MD15/pIex8g=`, which is the base64 of the same hash.
3. The object was downloaded again and hashed to the same value. Object size in S3: 58,176,133 bytes.
4. The copies in the temporary upload area were securely deleted afterwards.

Rebuild the workloads yourself with `scripts/prepare_dataset.py` (see `docs/REPRODUCE_RESULTS.md`); it checks the same hash.
