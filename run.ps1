[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $projectDir '.venv\Scripts\python.exe'
$settingNames = @(
    'INKNOWLEDGE_BASE_URL',
    'INKNOWLEDGE_AUTH_MODE',
    'INKNOWLEDGE_CLIENT_ID',
    'INKNOWLEDGE_CLIENT_SECRET',
    'INKNOWLEDGE_USERNAME',
    'INKNOWLEDGE_PASSWORD',
    'INKNOWLEDGE_GROUP_IDS',
    'INKNOWLEDGE_SITE_ID',
    'INKNOWLEDGE_LANGUAGE_ID',
    'INKNOWLEDGE_DOWNLOAD_DIR',
    'INKNOWLEDGE_MAX_DOWNLOAD_BYTES',
    'INKNOWLEDGE_ALLOW_WRITE',
    'INKNOWLEDGE_ALLOW_DELETE',
    'INKNOWLEDGE_UPLOAD_ROOTS',
    'INKNOWLEDGE_MAX_UPLOAD_BYTES',
    'INKNOWLEDGE_TEMPLATE_ROOTS',
    'INKNOWLEDGE_MAX_TEMPLATE_BYTES',
    'INKNOWLEDGE_MAX_BATCH_ITEMS',
    'INKNOWLEDGE_TIMEOUT_SECONDS',
    'INKNOWLEDGE_VERIFY_SSL'
)

if (-not (Test-Path -LiteralPath $python)) {
    throw 'Run .\setup.ps1 first.'
}

foreach ($name in $settingNames) {
    $current = [Environment]::GetEnvironmentVariable($name, 'Process')
    if ([string]::IsNullOrWhiteSpace($current)) {
        $saved = [Environment]::GetEnvironmentVariable($name, 'User')
        if (-not [string]::IsNullOrWhiteSpace($saved)) {
            Set-Item -LiteralPath "Env:$name" -Value $saved
        }
    }
}

Push-Location $projectDir
try {
    & $python -m inknowledge_mcp.server
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
