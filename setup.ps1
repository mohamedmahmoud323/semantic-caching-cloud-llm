# One-time setup on Windows (PowerShell 7 or Windows PowerShell). Run from the repository root.
#   powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python 3.13 (64-bit) is required: https://www.python.org/downloads/" }
$v = (python -c "import sys; print('%d.%d' % sys.version_info[:2])")
if ($v -ne "3.13") { Write-Warning "Python $v found; the project was developed and tested with 3.13 (pyproject.toml pins >=3.13,<3.14)." }
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env from .env.example (local Ollama settings, no credentials)." }
Write-Host "Downloading the embedding model (about 60 MB, pinned revision)..."
.\.venv\Scripts\python.exe scripts\download_model.py
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host "Pulling the language model (about 2.5 GB)..."
    ollama pull qwen3:4b-instruct
} else {
    Write-Warning "Ollama is not installed. Install it from https://ollama.com/download (or: winget install -e --id Ollama.Ollama), then run: ollama pull qwen3:4b-instruct"
}
Write-Host "Setup finished. Start the demo with:  powershell -File run_demo.ps1"
