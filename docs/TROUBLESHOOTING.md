# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| "The model call failed" / connection refused | Ollama is not running or the model is missing: `ollama serve`, `ollama pull qwen3:4b-instruct`; check `SEMCACHE_LLM_BASE_URL` in `.env` (default `http://127.0.0.1:11434/v1`). There is intentionally no mock fallback. |
| First request is slow | The model loads into memory on first use; a CPU miss can take 1-2 minutes. Hits are instant. Raise `SEMCACHE_LLM_TIMEOUT_SECONDS` if you see timeouts. |
| `pip install` fails for torch / no Python 3.13 | Install Python 3.13 (64-bit). On Linux `setup.sh` installs the CPU torch wheel first. |
| `ModuleNotFoundError: semcache` when running by hand | Set `PYTHONPATH=src` (the run scripts do), or use `run_demo.ps1` / `run_demo.sh`. |
| Embedding model not found | `python scripts/download_model.py` (about 60 MB, pinned revision); stored in `models/hf`. |
| Windows blocks `.pyd`/`.dll` files of scikit-learn or similar ("Smart App Control", "Application Control policy") | A Windows security feature, not a project bug. Do not disable it. Offline tests that avoid the blocked package still run; run `tests/test_real_model.py` on another computer or Linux. In our case those tests ran on EC2. |
| Out-of-memory on a small computer | The embedding model plus a 4B model need about 6-8 GB free. Close other programs, or use a smaller Ollama model by changing `SEMCACHE_LLM_MODEL` (results then differ from the reported ones). |
| PowerShell refuses to run the scripts | Use `powershell -ExecutionPolicy Bypass -File setup.ps1`. |
| Port 11434 in use | Another Ollama instance is already running; that is fine, use it. |
