param([Parameter(ValueFromRemainingArguments=$true)][string[]] $Arguments)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Python environment missing; see docs/asr.md' }
$HadPythonPath = Test-Path Env:PYTHONPATH
$PreviousPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = Join-Path $ProjectRoot 'src'
Push-Location $ProjectRoot
try { & $Python -m telegram_wrapped @Arguments; exit $LASTEXITCODE }
finally {
    Pop-Location
    if ($HadPythonPath) { $env:PYTHONPATH = $PreviousPythonPath }
    else { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue }
}
