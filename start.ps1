$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$setup = ($args -contains '-Setup') -or !(Test-Path -LiteralPath $python) -or
    !(Test-Path -LiteralPath 'frontend/dist/index.html')
if (!(Test-Path -LiteralPath $python)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($setup) {
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm.cmd --prefix frontend ci
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm.cmd --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$credentialPath = Join-Path $PSScriptRoot 'data/gmail.dpapi'
$variables = @('JOBPILOT_GMAIL_CLIENT_ID', 'JOBPILOT_GMAIL_CLIENT_SECRET',
               'JOBPILOT_GMAIL_REFRESH_TOKEN', 'JOBPILOT_GMAIL_LABEL_ID')
$overrides = @{}
if (Test-Path -LiteralPath $credentialPath) {
    $secure = ConvertTo-SecureString (Get-Content -Raw -LiteralPath $credentialPath).Trim()
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $store = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) | ConvertFrom-Json
        foreach ($name in $variables) {
            $previous = [Environment]::GetEnvironmentVariable($name)
            if (!$previous) {
                $overrides[$name] = $previous
                [Environment]::SetEnvironmentVariable($name, [string]$store.$name)
            }
        }
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
}
$port = if ($env:JOBPILOT_PORT) { $env:JOBPILOT_PORT } else { 8000 }
try {
    & $python -m uvicorn backend.app:app --host 127.0.0.1 --port $port
    exit $LASTEXITCODE
} finally {
    foreach ($name in $overrides.Keys) {
        [Environment]::SetEnvironmentVariable($name, $overrides[$name])
    }
}
