[CmdletBinding()]
param(
    [string]$BaseUrl = 'https://kb.modusbi.ru',
    [string]$ClientId,
    [Security.SecureString]$ClientSecret,
    [int]$SiteId = 20124,
    [string]$GroupIds = '',
    [string[]]$UploadRoots,
    [switch]$EnableWrite,
    [switch]$EnableDelete,
    [switch]$SkipConnectionTest,
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path

function Get-UserEnvironmentValue {
    param([Parameter(Mandatory)][string]$Name)
    [Environment]::GetEnvironmentVariable($Name, 'User')
}

function Set-UserEnvironmentValue {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Value
    )
    [Environment]::SetEnvironmentVariable($Name, $Value, 'User')
    Set-Item -LiteralPath "Env:$Name" -Value $Value
}

function Test-ConfiguredValue {
    param([Parameter(Mandatory)][string]$Name)
    -not [string]::IsNullOrWhiteSpace((Get-UserEnvironmentValue -Name $Name))
}

if ($Check) {
    $required = 'INKNOWLEDGE_BASE_URL', 'INKNOWLEDGE_CLIENT_ID', 'INKNOWLEDGE_CLIENT_SECRET'
    $missing = @($required | Where-Object { -not (Test-ConfiguredValue -Name $_) })
    [pscustomobject]@{
        Configured = $missing.Count -eq 0
        AuthMode = 'oauth2_client_credentials'
        BrowserLoginRequired = $false
        Missing = $missing -join ', '
        WriteEnabled = (Get-UserEnvironmentValue -Name 'INKNOWLEDGE_ALLOW_WRITE') -eq 'true'
        DeleteEnabled = (Get-UserEnvironmentValue -Name 'INKNOWLEDGE_ALLOW_DELETE') -eq 'true'
    }
    return
}

if ($EnableDelete -and -not $EnableWrite) {
    throw 'Параметр -EnableDelete требует -EnableWrite.'
}

if ([string]::IsNullOrWhiteSpace($ClientId)) {
    $ClientId = Get-UserEnvironmentValue -Name 'INKNOWLEDGE_CLIENT_ID'
}
if ([string]::IsNullOrWhiteSpace($ClientId)) {
    $ClientId = Read-Host 'ID OAuth 2 клиента'
}
if ([string]::IsNullOrWhiteSpace($ClientId)) {
    throw 'ID клиента не может быть пустым.'
}

$plainSecret = $null
$secretPointer = [IntPtr]::Zero
try {
    if ($null -eq $ClientSecret) {
        $existingSecret = Get-UserEnvironmentValue -Name 'INKNOWLEDGE_CLIENT_SECRET'
        if (-not [string]::IsNullOrWhiteSpace($existingSecret)) {
            $plainSecret = $existingSecret
        }
        else {
            $ClientSecret = Read-Host 'Секрет OAuth 2 клиента' -AsSecureString
        }
    }
    if ($null -eq $plainSecret) {
        $secretPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($ClientSecret)
        $plainSecret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($secretPointer)
    }
    if ([string]::IsNullOrWhiteSpace($plainSecret)) {
        throw 'Секрет клиента не может быть пустым.'
    }

    if (-not $UploadRoots -or $UploadRoots.Count -eq 0) {
        $UploadRoots = @(
            [Environment]::GetFolderPath('MyDocuments'),
            (Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Downloads')
        )
    }
    $uploadRootsValue = if ($EnableWrite) { $UploadRoots -join [IO.Path]::PathSeparator } else { '' }

    $settings = [ordered]@{
        INKNOWLEDGE_BASE_URL = $BaseUrl.TrimEnd('/')
        INKNOWLEDGE_CLIENT_ID = $ClientId.Trim()
        INKNOWLEDGE_CLIENT_SECRET = $plainSecret
        INKNOWLEDGE_LANGUAGE_ID = 'ru_RU'
        INKNOWLEDGE_SITE_ID = $SiteId.ToString()
        INKNOWLEDGE_GROUP_IDS = $GroupIds
        INKNOWLEDGE_ALLOW_WRITE = $EnableWrite.ToString().ToLowerInvariant()
        INKNOWLEDGE_ALLOW_DELETE = $EnableDelete.ToString().ToLowerInvariant()
        INKNOWLEDGE_UPLOAD_ROOTS = $uploadRootsValue
        INKNOWLEDGE_TEMPLATE_ROOTS = (Join-Path $projectDir 'templates')
    }
    foreach ($entry in $settings.GetEnumerator()) {
        Set-UserEnvironmentValue -Name $entry.Key -Value $entry.Value
    }

    if (-not $SkipConnectionTest) {
        $tokenResponse = Invoke-RestMethod -Method Post -Uri "$($settings.INKNOWLEDGE_BASE_URL)/o/oauth2/token" -Body @{
            client_id = $settings.INKNOWLEDGE_CLIENT_ID
            client_secret = $plainSecret
            grant_type = 'client_credentials'
        } -ContentType 'application/x-www-form-urlencoded'
        if ([string]::IsNullOrWhiteSpace([string]$tokenResponse.access_token)) {
            throw 'OAuth endpoint не вернул access_token.'
        }
        $headers = @{ Authorization = "Bearer $($tokenResponse.access_token)" }
        $null = Invoke-RestMethod -Method Get -Uri "$($settings.INKNOWLEDGE_BASE_URL)/o/content/list?from=0&size=1&languageId=ru_RU" -Headers $headers
        Write-Host 'OAuth и чтение InKnowledge проверены.'
    }

    Write-Host 'Настройка сохранена в пользовательских переменных Windows.'
    Write-Host "Запись: $($settings.INKNOWLEDGE_ALLOW_WRITE). Удаление: $($settings.INKNOWLEDGE_ALLOW_DELETE)."
    Write-Host 'Перезапустите Codex/ChatGPT Desktop один раз. Далее вход через браузер не требуется.'
}
finally {
    if ($secretPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($secretPointer)
    }
    $plainSecret = $null
    $ClientSecret = $null
}
