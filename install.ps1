[CmdletBinding()]
param(
    [string]$Image = 'ghcr.io/sayamstasi/inknowledge-mcp:latest',
    [string]$ServerName = 'inknowledge',
    [switch]$BuildLocal,
    [switch]$EnableWrite,
    [switch]$EnableDelete,
    [switch]$UseUserAccount,
    [switch]$UseBasicAuth,
    [switch]$SkipConnectionTest,
    [switch]$SkipCodexRegistration,
    [switch]$ForceCodexRegistration
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $projectDir '.env'
$runner = Join-Path $projectDir 'run-docker.ps1'

if ($BuildLocal -and -not $PSBoundParameters.ContainsKey('Image')) {
    $Image = 'inknowledge-mcp:local'
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker Desktop не найден. Установите и запустите Docker Desktop, затем повторите команду.'
}
& docker info --format '{{.ServerVersion}}' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Docker Engine недоступен. Запустите Docker Desktop.' }

if (-not (Test-Path -LiteralPath $envFile -PathType Leaf) -or $UseUserAccount -or $UseBasicAuth) {
    $configureArgs = @{}
    if ($EnableWrite) { $configureArgs.EnableWrite = $true }
    if ($EnableDelete) { $configureArgs.EnableDelete = $true }
    if ($UseUserAccount) { $configureArgs.UseUserAccount = $true }
    if ($UseBasicAuth) { $configureArgs.UseBasicAuth = $true }
    if ($SkipConnectionTest) { $configureArgs.SkipConnectionTest = $true }
    & (Join-Path $projectDir 'configure-docker.ps1') @configureArgs
}

$configurationStatus = & (Join-Path $projectDir 'configure-docker.ps1') -Check
if (-not $configurationStatus.Configured) {
    throw ".env не настроен. Отсутствуют: $($configurationStatus.Missing). Выполните .\configure-docker.ps1."
}

foreach ($name in @('downloads', 'uploads', 'templates')) {
    $path = Join-Path $projectDir $name
    if (-not (Test-Path -LiteralPath $path -PathType Container)) {
        $null = New-Item -ItemType Directory -Path $path
    }
}

if ($BuildLocal) {
    Write-Host 'Собираю Docker-образ локально...'
    & docker build --tag $Image $projectDir
    if ($LASTEXITCODE -ne 0) { throw 'Сборка Docker-образа завершилась с ошибкой.' }
}
else {
    Write-Host "Скачиваю готовый Docker-образ $Image..."
    & docker pull $Image
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось скачать Docker-образ. Для локальной сборки добавьте -BuildLocal.' }
}

& docker run --rm --entrypoint python $Image -c 'import inknowledge_mcp; print(inknowledge_mcp.__version__)'
if ($LASTEXITCODE -ne 0) { throw 'Контейнерный smoke-тест завершился с ошибкой.' }

if (-not $SkipCodexRegistration) {
    $codex = Get-Command codex -ErrorAction SilentlyContinue
    if ($codex) {
        & $codex.Source mcp get $ServerName *> $null
        $alreadyRegistered = $LASTEXITCODE -eq 0
        if ($alreadyRegistered -and $ForceCodexRegistration) {
            & $codex.Source mcp remove $ServerName
            if ($LASTEXITCODE -ne 0) { throw "Не удалось обновить MCP $ServerName." }
            $alreadyRegistered = $false
        }
        if (-not $alreadyRegistered) {
            $powerShellHost = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { 'pwsh.exe' } else { 'powershell.exe' }
            & $codex.Source mcp add $ServerName -- $powerShellHost -NoProfile -ExecutionPolicy Bypass -File $runner -Image $Image
            if ($LASTEXITCODE -ne 0) { throw 'Не удалось зарегистрировать MCP в Codex.' }
        }
        else {
            Write-Host "MCP $ServerName уже зарегистрирован; конфигурация не изменена. Для замены добавьте -ForceCodexRegistration."
        }
    }
    else {
        Write-Warning 'Codex CLI не найден. Docker-образ готов, но MCP не был автоматически добавлен в хост.'
    }
}

Write-Host ''
Write-Host 'InKnowledge MCP установлен и проверен.'
Write-Host 'Перезапустите Codex/ChatGPT Desktop и вызовите inknowledge_check_connection.'
Write-Host 'Для загрузки файла поместите его в .\uploads и передайте MCP путь /data/uploads/<имя>.'
