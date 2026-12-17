#!/usr/bin/env bash
# One-time setup on Linux/macOS. Run from the repository root:  bash setup.sh
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3.13}
command -v "$PY" >/dev/null || { echo "Python 3.13 is required (set PYTHON=/path/to/python3.13)"; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install --upgrade pip
# CPU-only torch first (much smaller than the default CUDA build)
.venv/bin/pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install -r requirements-dev.txt
[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example (local Ollama settings, no credentials)."; }
echo "Downloading the embedding model (about 60 MB, pinned revision)..."
.venv/bin/python scripts/download_model.py
if command -v ollama >/dev/null; then
  echo "Pulling the language model (about 2.5 GB)..."; ollama pull qwen3:4b-instruct
else
  echo "WARNING: Ollama is not installed. Install it (https://ollama.com/download), then run: ollama pull qwen3:4b-instruct"
fi
echo "Setup finished. Start the demo with:  bash run_demo.sh"
