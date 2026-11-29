param(
    [Parameter(Mandatory=$true)][string]$ClientJson,
    [string]$Label = 'JobPilot'
)
$ErrorActionPreference = 'Stop'
$clientPath = (Resolve-Path -LiteralPath $ClientJson).Path
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Run start.ps1 -Setup before connecting Gmail.' }
$oauth = & $python (Join-Path $PSScriptRoot 'scripts/connect_gmail.py') $clientPath $Label
if ($LASTEXITCODE -ne 0 -or !$oauth) { exit 1 }
$secure = ConvertTo-SecureString ($oauth -join '') -AsPlainText -Force
$credentials = Join-Path $PSScriptRoot 'data'
[IO.Directory]::CreateDirectory($credentials) | Out-Null
ConvertFrom-SecureString $secure | Set-Content -Encoding ascii -LiteralPath (Join-Path $credentials 'gmail.dpapi')
Write-Output 'Gmail credentials saved with Windows DPAPI. Restart JobPilot.'
