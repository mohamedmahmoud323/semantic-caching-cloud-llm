# Quick start (interactive demo, no dataset needed)

**You need:** Python 3.13 (64-bit), Git, about 4 GB free disk, internet for the first setup, and [Ollama](https://ollama.com/download).
**Download sizes / time:** Python packages about 1 GB (torch is the largest), embedding model about 60 MB, language model
`qwen3:4b-instruct` 2.5 GB. Allow 10-25 minutes the first time, depending on the connection.
**Hardware:** 8 GB RAM recommended. A cache *miss* calls the real model; on a CPU-only computer it takes from tens of seconds to
a few minutes, a cache *hit* takes milliseconds. No GPU, API key or AWS account is needed.

```text
git clone https://github.com/mohamedmahmoud323/semantic-caching-cloud-llm.git
cd semantic-caching-cloud-llm
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1     # venv, packages, .env, models
powershell -File run_demo.ps1
```

**Linux / macOS**

```bash
bash setup.sh
bash run_demo.sh
```

Ollama must be running (`ollama serve`; on Windows it starts with the app). `setup` installs the embedding model and pulls the language model if
`ollama` is on the PATH; otherwise install Ollama and run `ollama pull qwen3:4b-instruct`.

## Try the four approaches

In the demo, ask a question, then a paraphrase of it:

```text
> Why is the sea salty?
> What makes ocean water salty?
> /approach 3          # 1 No Cache, 2 Exact, 3 Fixed 0.80, 4 Calibrated 0.96 (default)
> What makes ocean water salty?
> /compare Why is the sea salty?     # all four side by side
> /stats                              # hit rate, latency, model calls, tokens per approach
> /results                            # verified held-out experiment results
```

Each answer shows HIT or MISS, the similarity score and the threshold, the latency split (embedding / search / model), tokens and the answer.
One-shot form: `powershell -File run_demo.ps1 --approach 4 --ask "Why is the sea salty?"` (`bash run_demo.sh ...` on Linux).

## Automated tests (offline, no credentials, no model)

```powershell
.\.venv\Scripts\python.exe -m pytest                       # Windows
.venv/bin/python -m pytest                                  # Linux
```

Tests that load the real embedding model are separate: `tests/test_real_model.py` (set `SEMCACHE_RUN_REAL_MODEL=1`) and
`tests/test_real_ollama.py` (set `RUN_REAL_OLLAMA=1`, Ollama running). See [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) if a compiled
package is blocked on your computer.

Full experiment reproduction (needs the research dataset): [docs/REPRODUCE_RESULTS.md](docs/REPRODUCE_RESULTS.md).
AWS deployment (needs your own AWS account, not ours): [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md).
