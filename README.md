# Semantic Caching for Cloud-Hosted LLM Applications

CS489 Cloud Computing project (MSA University). Team: Mohamed Mahmoud, Omar Ayman, Rewan Mohamed, Mohamed Yosry. Supervisor: Dr. Rabab Nabawy.

**Problem.** Every call to a cloud-hosted LLM costs time and money, yet many user questions are paraphrases of earlier ones.
**Idea.** Keep a cache that matches a new prompt to earlier prompts with sentence embeddings, and reuse the stored answer
when the match is close enough, so the model is not called again. The risk is reusing an answer to a *different* question,
so the similarity threshold is chosen on a calibration split, not guessed.

## The four approaches

| # | Approach | Rule |
|---|---|---|
| 1 | No Cache | Every question goes to the LLM (baseline) |
| 2 | Exact Match | Reuse only if the normalised text is identical |
| 3 | Semantic, fixed threshold | Cosine similarity >= 0.80 |
| 4 | Semantic, calibrated threshold | Cosine similarity >= 0.96, the smallest threshold whose incorrect-reuse rate on the calibration split stayed within a 2 % budget |

Technologies: Python 3.13, Granite embedding model (`ibm-granite/granite-embedding-30m-english`, pinned revision), FAISS
exact cosine search, SQLite store, Ollama serving `qwen3:4b-instruct` (temperature 0, 512 output tokens), Quora Question Pairs
for evaluation. AWS: EC2, S3, VPC, ALB + Auto Scaling, CloudWatch, Lambda, ECR + Fargate, CloudFormation, SSM.

## Key results (held-out test split, 3 streams x 2,000 requests, model-free replay of cache decisions)

| Approach | Hit rate, mean (range) | Incorrect-reuse rate, mean (range) |
|---|---|---|
| No Cache | 0.0 % | 0.00 % |
| Exact Match | 15.0 % | 0.00 % |
| Fixed 0.80 | 60.2 % (59.2-61.5) | 22.75 % (21.35-24.75) |
| Calibrated 0.96 | 28.1 % (27.4-28.8) | 1.83 % (1.75-1.90) |

"Incorrect reuse" uses the dataset's duplicate labels, which are an imperfect proxy for "the stored answer is a good answer"
(see `docs/LIMITATIONS_AND_FUTURE_WORK.md`). The 2 % budget is a selection rule, not a guarantee. A real-model run on the first
50 test requests and the machine measurements are in `docs/final_results/FINAL_RESULTS_TABLES.md`. These numbers come from the
original cloud experiments (14-15 Dec 2026) and were never modified; the later AWS deployment work only re-verified them (the Fargate replay reproduced the
table above exactly).

## Run it (interactive demo, no dataset needed)

```text
Windows:  powershell -ExecutionPolicy Bypass -File setup.ps1      then   powershell -File run_demo.ps1
Linux:    bash setup.sh                                             then   bash run_demo.sh
```

Needs Python 3.13, about 4 GB of disk, and Ollama (setup pulls the 2.5 GB model). Details: [QUICK_START.md](QUICK_START.md).
In the demo, `/approach 1-4` selects an approach, `/compare <question>` runs all four side by side, `/stats` and `/results` show
statistics and the verified results; every answer shows HIT/MISS, similarity, threshold, latency split and tokens.

## Documentation

| Document | Content |
|---|---|
| [QUICK_START.md](QUICK_START.md) | Shortest reliable procedure |
| [docs/REPRODUCE_RESULTS.md](docs/REPRODUCE_RESULTS.md) | Dataset preparation, calibration, experiments, tests |
| [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md) | CloudFormation stacks, AMI, load balancer, Lambda, Fargate, restoring the demo |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Known problems and fixes |
| [docs/LIMITATIONS_AND_FUTURE_WORK.md](docs/LIMITATIONS_AND_FUTURE_WORK.md) | Honest limitations |
| [docs/architecture/](docs/architecture/) | Architecture diagram (**provisional**, to be replaced) |

## Repository layout

| Path | Contents |
|---|---|
| `src/semcache/` | Application: `cli.py` (command line), `http_api.py` (minimal HTTP service), `service.py`, cache approaches, SQLite, FAISS, embeddings, LLM providers, calibration, metrics, dataset preparation |
| `scripts/` | Dataset preparation, calibration, experiment runner, comparison, S3 sync, model download |
| `config/` | Pricing configuration used for cost estimates |
| `deploy/cfn/` | CloudFormation: `semcache-base.yaml` (VPC, S3, IAM, Lambda, ECR/ECS, logs) and `semcache-serving.yaml` (NAT, ALB, Launch Template, Auto Scaling, CloudWatch) |
| `deploy/container/`, `deploy/lambda/` | Docker image and Fargate job; results-summary Lambda |
| `deploy/sandbox/`, `deploy/*.sh`, `deploy/*.json`, `deploy/semcache-http.service` | EC2 setup scripts, CloudWatch agent configuration, IAM policy, service unit |
| `tests/` | Automated tests (no credentials needed) |
| `docs/` | Technical documentation, calibration outputs, dataset manifest (hashes only), final result tables |
| `data/`, `models/`, `var/`, `results/` | Git-ignored: dataset, model weights, caches, run outputs |

## What was verified where

| Functionality | Verified locally (fresh clone, Windows laptop) | Verified earlier on AWS |
|---|---|---|
| Install scripts, 197 offline tests, CLI with real Ollama model, No Cache and Exact Match (miss then hit) | Yes | Yes |
| Semantic approaches 3 and 4 (Granite embeddings, FAISS), real-embedding and real-Ollama tests | **Blocked on this laptop**: Windows Application Control blocks a scikit-learn DLL loaded by the embedding library. Not bypassed. The CLI then falls back to no caching with a notice | Yes (205 tests on EC2, HTTP miss then hit, four-approach runs) |
| HTTP service, Auto Scaling, ALB, Lambda, Fargate, CloudFormation | Unit tests only (HTTP) | Yes, in our AWS account (no re-run for this release) |

On a normal Windows or Linux computer without that restriction the semantic approaches are expected to run; this has not been tested here.

## Dataset note

The Quora Question Pairs data is **not included** and its derived workloads are not published (the Kaggle rules restrict
redistribution). `scripts/prepare_dataset.py` rebuilds them from the original download and checks its SHA-256.

## Changing the project later

```text
git status                 # see what changed (data/, .env, models/ stay ignored)
git diff                   # review
git add <files>            # approved files only
git commit -m "message"
git push                   # same repository, same URL
```
