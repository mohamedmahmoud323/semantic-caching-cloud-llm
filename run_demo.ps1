# Starts the interactive command-line demo (Windows). Extra arguments are passed on, e.g.
#   powershell -File run_demo.ps1 --approach 4 --ask "Why is the sea salty?"
Set-Location $PSScriptRoot
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m semcache.cli @args
