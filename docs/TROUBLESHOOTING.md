# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| "The model call failed" / connection refused | Ollama is not running or the model is missing: `ollama serve`, `ollama pull qwen3:4b-instruct`; check `SEMCACHE_LLM_BASE_URL` in `.env` (default `http://127.0.0.1:11434/v1`). There is intentionally no mock fallback. |
| First request is slow | The model loads into memory on first use; a CPU miss can take 1-2 minutes. Hits are instant. Raise `SEMCACHE_LLM_TIMEOUT_SECONDS` if you see timeouts. |
| `pip install` fails for torch / no Python 3.13 | Install Python 3.13 (64-bit). On Linux `setup.sh` installs the CPU torch wheel first. |
| `ModuleNotFoundError: semcache` when running by hand | Set `PYTHONPATH=src` (the run scripts do), or use `run_demo.ps1` / `run_demo.sh`. |
| Embedding model not found | `python scripts/download_model.py` (about 60 MB, pinned revision); stored in `models/hf`. |
| `ImportError: DLL load failed while importing _datasets_pair ... An Application Control policy has blocked this file` (also `_dist_metrics`, `_cyutility`) | Windows **Smart App Control** blocks unsigned compiled files of scikit-learn **1.10.0** (sentence-transformers imports it; it plays no part in embeddings or caching). Do not disable Windows security. Fix: `requirements.txt` now pins `scikit-learn==1.7.2` (official wheel, loads normally); run `.\.venv\Scripts\python.exe -m pip install scikit-learn==1.7.2`. Check with `python -c "import sklearn.metrics.pairwise"`. If another file is blocked on your machine, see Event Viewer > Code Integrity > Operational for the file name, and try an older scikit-learn/scipy release. |
| Out-of-memory on a small computer | The embedding model plus a 4B model need about 6-8 GB free. Close other programs, or use a smaller Ollama model by changing `SEMCACHE_LLM_MODEL` (results then differ from the reported ones). |
| PowerShell refuses to run the scripts | Use `powershell -ExecutionPolicy Bypass -File setup.ps1`. |
| Port 11434 in use | Another Ollama instance is already running; that is fine, use it. |
