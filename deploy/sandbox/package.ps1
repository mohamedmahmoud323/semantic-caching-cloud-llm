# Run on your computer from the project folder:
#   powershell -ExecutionPolicy Bypass -File deploy\sandbox\package.ps1
# Writes deploy\sandbox\out\semcache.zip: code, config, calibration results, the packaged final
# results and the deployment scripts. No .env, datasets, models, results or documents.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$out = Join-Path $PSScriptRoot 'out'
New-Item -ItemType Directory -Force $out | Out-Null

$git = (Get-Command git -ErrorAction SilentlyContinue).Source
if (-not $git) { $git = 'C:\Program Files\Git\cmd\git.exe' }
# Only files Git would accept, so ignored files (secrets, data, models, results) stay out.
$files = & $git -C $root ls-files --cached --others --exclude-standard | Where-Object {
    $_ -match '^(src|scripts|config|deploy|docs/calibration|docs/dataset|docs/final_results)/|^requirements\.txt$|^\.env\.example$|^pyproject\.toml$' -and
    $_ -notmatch '^deploy/sandbox/out/' }

Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$zipPath = Join-Path $out 'semcache.zip'
if (Test-Path $zipPath) { Remove-Item $zipPath }
$zip = [IO.Compression.ZipFile]::Open($zipPath, 'Create')
try {
    foreach ($f in $files) {
        $path = Join-Path $root $f
        if (-not (Test-Path $path)) { continue }
        if ($f -like 'deploy/*' -or $f -like '*.py') {
            # Linux needs LF line endings.
            $writer = New-Object IO.StreamWriter($zip.CreateEntry($f).Open(), (New-Object Text.UTF8Encoding($false)))
            $writer.Write([IO.File]::ReadAllText($path).Replace("`r`n", "`n"))
            $writer.Dispose()
        }
        else { [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $path, $f) }
    }
}
finally { $zip.Dispose() }
"wrote $zipPath ($([math]::Round((Get-Item $zipPath).Length / 1KB)) KB)"