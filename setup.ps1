[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvDir = Join-Path $projectDir '.venv'
$python = Join-Path $venvDir 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    py -3 -m venv $venvDir
}

& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Не удалось обновить pip.' }
& $python -m pip install -r (Join-Path $projectDir 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить зависимости.' }
& $python -m pytest
if ($LASTEXITCODE -ne 0) { throw 'Тесты InKnowledge MCP завершились с ошибкой.' }

Write-Host ''
Write-Host 'InKnowledge MCP установлен, тесты пройдены.'
Write-Host 'Следующий шаг: задайте INKNOWLEDGE_BASE_URL, INKNOWLEDGE_CLIENT_ID и INKNOWLEDGE_CLIENT_SECRET.'
