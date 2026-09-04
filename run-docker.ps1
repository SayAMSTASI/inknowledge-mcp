[CmdletBinding()]
param(
    [string]$Image = 'ghcr.io/sayamstasi/inknowledge-mcp:latest',
    [switch]$Build
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $projectDir '.env'
$downloadsDir = Join-Path $projectDir 'downloads'
$uploadsDir = Join-Path $projectDir 'uploads'
$templatesDir = Join-Path $projectDir 'templates'

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker CLI не найден. Установите Docker Desktop и запустите его.'
}
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    throw 'Нет .env. Выполните .\configure-docker.ps1.'
}

foreach ($path in @($downloadsDir, $uploadsDir, $templatesDir)) {
    if (-not (Test-Path -LiteralPath $path -PathType Container)) {
        $null = New-Item -ItemType Directory -Path $path
    }
}

if ($Build) {
    & docker build --tag $Image $projectDir
    if ($LASTEXITCODE -ne 0) { throw 'Сборка Docker-образа завершилась с ошибкой.' }
}

$dockerArgs = @(
    'run', '--rm', '-i', '--init',
    '--env-file', $envFile,
    '--read-only',
    '--tmpfs', '/tmp:rw,noexec,nosuid,size=64m',
    '--cap-drop', 'ALL',
    '--security-opt', 'no-new-privileges',
    '--volume', "${downloadsDir}:/app/downloads",
    '--volume', "${uploadsDir}:/data/uploads:ro",
    '--volume', "${templatesDir}:/app/templates:ro",
    '--env', 'INKNOWLEDGE_DOWNLOAD_DIR=/app/downloads',
    '--env', 'INKNOWLEDGE_UPLOAD_ROOTS=/data/uploads',
    '--env', 'INKNOWLEDGE_TEMPLATE_ROOTS=/app/templates',
    $Image
)

& docker @dockerArgs
exit $LASTEXITCODE
