# Live demonstration (about 5 minutes)

Start (after `setup.ps1` / `setup.sh` once): `powershell -File run_demo.ps1` (Linux: `bash run_demo.sh`).
The first line must say `Embedding : ... [loaded]`. Ollama must be running (the script starts it if needed).
Cache hits take milliseconds; a miss calls the real model (a few seconds to a minute, depending on the computer).

| Step | Type | What to point out |
|---|---|---|
| 0 | `/reset all` | Start with empty caches |
| 1 | `/approach 1` then `Why is the sea salty?` twice | No Cache: two MISSes, the model is called every time |
| 2 | `/approach 2`, `Why is the sea salty?` twice, then `Why is the sea so salty?` | Exact Match: miss, then HIT (identical); the paraphrase is a MISS |
| 3 | `/approach 3`, `Why is the sea salty?`, `Why is the sea so salty?`, `Why is the sea blue?` | Fixed 0.80: miss; HIT 0.983 (correct); **HIT 0.814 - wrong: the "salty" answer is served to a different question** |
| 4 | `/approach 4`, the same three questions | Calibrated 0.96: miss; HIT 0.983 (correct); **MISS 0.814 < 0.96: rejected, the model answers "blue" correctly** |
| 5 | `/compare Why is the sea cold?` | All four side by side: Fixed reuses (0.833), Calibrated rejects |
| 6 | `/stats`, `/results` | Hit rate, latency, tokens; the held-out numbers: Fixed 60.2 % hits but 22.75 % incorrect reuse; Calibrated 28.1 % hits and 1.83 % incorrect |

Message: the fixed threshold saves more calls but serves wrong answers; the calibrated threshold keeps most of the benefit with far fewer wrong answers.
Other commands: `/help`, `/status`, `/reset [name|all]`, `/quit`. Similarity scores shown (0.983, 0.814, 0.833) were measured on the real Granite model; they can differ slightly on other hardware.

Optional HTTP service (second terminal): `$env:SEMCACHE_API_TOKEN="demo"; $env:PYTHONPATH="src"; .\.venv\Scripts\python.exe -m semcache.http_api --host 127.0.0.1 --port 8099`, then
`curl http://127.0.0.1:8099/health`, and `curl -X POST http://127.0.0.1:8099/ask -H "X-Api-Token: demo" -d "{\"question\":\"Why is the sea salty?\"}"` (a repeat or paraphrase returns `cache_hit: true`).
