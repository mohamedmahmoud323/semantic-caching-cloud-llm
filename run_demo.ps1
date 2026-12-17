# Starts the interactive command-line demo (Windows). Extra arguments are passed on, e.g.
#   powershell -File run_demo.ps1 --approach 4 --ask "Why is the sea salty?"
Set-Location $PSScriptRoot
$env:PYTHONPATH = "src"
# Start the local Ollama server if it is installed but not answering (it normally starts with Windows).
try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 2 | Out-Null }
catch {
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        Write-Host "Starting Ollama..."
        Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep -Seconds 5
    }
}
.\.venv\Scripts\python.exe -m semcache.cli @args
