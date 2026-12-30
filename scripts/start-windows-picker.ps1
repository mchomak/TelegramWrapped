param([string]$Container = 'telegramwrapped-local04-backend-1')

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the project .venv before starting the Windows folder picker.'
}
$mounts = docker inspect --format '{{json .Mounts}}' $Container
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the panel container mounts.' }
$import = ($mounts | ConvertFrom-Json) | Where-Object { $_.Destination -eq '/imports' -and $_.Type -eq 'bind' }
if (-not $import -or -not (Test-Path -LiteralPath $import.Source -PathType Container)) {
    throw 'The panel import directory is not available on Windows.'
}
$published = docker port $Container '8765/tcp'
if ($LASTEXITCODE -ne 0 -or $published -notmatch '^127\.0\.0\.1:(\d+)$') {
    throw 'The panel must be published on IPv4 loopback.'
}
$panelPort = $Matches[1]

$previousPythonPath = $env:PYTHONPATH
$previousImport = $env:TW_WINDOWS_IMPORT_DIR
try {
    $env:PYTHONPATH = Join-Path $project 'src'
    $env:TW_WINDOWS_IMPORT_DIR = $import.Source
    $process = Start-Process -FilePath $python -ArgumentList '-m', 'telegram_wrapped.windows_picker', '--panel-port', $panelPort -WorkingDirectory $project -WindowStyle Hidden -PassThru
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        Start-Sleep -Milliseconds 200
        if ($process.HasExited) { throw 'The Windows folder picker exited during startup.' }
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Method Options -Uri 'http://127.0.0.1:8767/pick' -Headers @{ Origin = "http://127.0.0.1:$panelPort" } -TimeoutSec 1
            if ($response.StatusCode -eq 204 -and $response.Headers['Access-Control-Allow-Origin'] -eq "http://127.0.0.1:$panelPort") { return }
        } catch [System.Net.WebException] {
            continue
        }
    }
    throw 'The Windows folder picker did not become ready.'
} finally {
    $env:PYTHONPATH = $previousPythonPath
    $env:TW_WINDOWS_IMPORT_DIR = $previousImport
}
