param(
    [string]$ComposeEnvFile = 'private_transfer/data_local/docker-runtime/local04.env',
    [string]$ComposeProject = 'telegramwrapped-local04',
    [string]$ComposeOverride = 'private_transfer/data_local/docker-runtime/local04-networks.yaml',
    [switch]$PrepareInfrastructure
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$composeArgs = @('--env-file', $ComposeEnvFile, '-p', $ComposeProject, '-f', 'compose.yaml', '-f', $ComposeOverride, '-f', 'compose.semantic.yaml')
if ($PrepareInfrastructure) {
    & docker compose @composeArgs build backend
    if ($LASTEXITCODE -ne 0) { throw 'Failed to build application image.' }
    & docker compose @composeArgs up -d --no-deps --wait postgres
    if ($LASTEXITCODE -ne 0) { throw 'Failed to start healthy PostgreSQL with loopback override.' }
    & docker compose @composeArgs run --no-deps --rm migrate
    if ($LASTEXITCODE -ne 0) { throw 'Semantic migration failed.' }
    & docker compose @composeArgs up -d --no-deps --force-recreate backend worker
    if ($LASTEXITCODE -ne 0) { throw 'Failed to refresh backend and worker containers.' }
}
if (-not $env:TW_DATABASE_URL) {
    # Compose resolves the private env file in the child process; keep its output in memory only.
    $resolved = (& docker compose @composeArgs config --format json | Out-String)
    if ($LASTEXITCODE -ne 0) { throw 'Unable to resolve local Compose configuration.' }
    $config = $resolved | ConvertFrom-Json
    $appUrl = $config.services.backend.environment.TW_DATABASE_URL
    $pgPort = @($config.services.postgres.ports | Where-Object { $_.target -eq 5432 -and $_.host_ip -eq '127.0.0.1' })
    if (-not $appUrl -or $pgPort.Count -ne 1) { throw 'Local PostgreSQL configuration is unavailable or ambiguous.' }
    $uri = [System.UriBuilder]::new($appUrl)
    $uri.Host = '127.0.0.1'
    $uri.Port = [int]$pgPort[0].published
    $env:TW_DATABASE_URL = $uri.Uri.AbsoluteUri
    $resolved = $null; $config = $null; $appUrl = $null; $uri = $null
}
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
if (-not $env:TW_SEMANTIC_PROFILES) {
    $env:TW_SEMANTIC_PROFILES = Join-Path (Get-Location) 'private_transfer/models/semantic/profiles.json'
}
& .\.venv\Scripts\python.exe -m telegram_wrapped.core.semantic_jobs
exit $LASTEXITCODE
