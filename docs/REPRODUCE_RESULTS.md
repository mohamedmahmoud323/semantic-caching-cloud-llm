# Reproducing the experiments

This needs the Quora Question Pairs file, which is **not in this repository** (its terms allow non-commercial use and the Kaggle listing
restricts redistribution). Download it yourself (first release, `quora_duplicate_questions.tsv`, from the URL in
`docs/dataset/manifest.json`) and check its SHA-256 against `raw_sha256` there. Commands are for the repository root with the venv created by `setup`.
On Linux replace `.\.venv\Scripts\python.exe` by `.venv/bin/python`.

## 1. Prepare the dataset

```powershell
New-Item -ItemType Directory -Force data\raw | Out-Null
Invoke-WebRequest https://qim.fs.quoracdn.net/quora_duplicate_questions.tsv -OutFile data\raw\quora_duplicate_questions.tsv
.\.venv\Scripts\python.exe scripts\prepare_dataset.py
```

Verifies the checksum, removes duplicates, splits by duplicate cluster into a calibration and a test split (seed 20261212, 50/50, no shared
cluster or question text), and writes three request streams per split to `data/processed/` and a manifest. The result must match the
hashes recorded in `docs/dataset/manifest.json`. `data/` is git-ignored.

## 2. Calibrate (calibration split only)

```powershell
.\.venv\Scripts\python.exe scripts\calibrate.py --out calibration_check
```

Writes curves and `calibration.json` to `calibration_check/`; the published copy in `docs/calibration/` (threshold 0.96) is what the application
loads, so compare rather than overwrite. The test split is never used for choosing the threshold.

## 3. Run an arm (real LLM; Ollama running)

```powershell
.\.venv\Scripts\python.exe scripts\run_experiment.py --arm semantic_calibrated --run-id my-run-1 `
    --workload data\processed\calibration\workload_seed1.jsonl --limit 50
.\.venv\Scripts\python.exe scripts\compare_runs.py results\my-run-1 results\my-other-run
```

Arms: `no_cache`, `exact_match`, `semantic_fixed`, `semantic_calibrated`. Test-split workloads need `--final-evaluation` and were used once
for the reported results; do not use them to tune anything. `--resume` continues an interrupted run. `scripts/local_pilot.py` runs a short
four-arm pilot on one computer.

## 4. The model-free replay behind the headline table

`deploy/sandbox/decisions.py` replays only the cache decisions (hit or miss and whether the reused answer's question was a duplicate by
label) without calling the model, for the three test streams. The Fargate job in `deploy/container/` runs it in the cloud and the Lambda in
`deploy/lambda/` summarises it per split; it reproduced the table in `docs/final_results/FINAL_RESULTS_TABLES.md` exactly.

## What is original and what is verification

| Item | What it is |
|---|---|
| Held-out results, 14-15 Dec 2026 (AWS Academy sandbox, `t3.medium`) | The original cloud research experiments: `docs/final_results/` |
| Later work in a personal AWS account (17 Dec 2026) | Deployment verification: CloudFormation, Auto Scaling, load balancer, Lambda, Fargate. The Fargate replay re-derived the same table; no result was altered |

Raw run logs, screenshots and checksums of the original runs are kept outside this repository.

## 5. Tests

`python -m pytest` (offline). Real-model tests are opt-in (see QUICK_START).
