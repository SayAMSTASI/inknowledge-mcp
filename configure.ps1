[CmdletBinding()]
param(
    [string]$BaseUrl = 'https://kb.modusbi.ru',
    [string]$ClientId,
    [Security.SecureString]$ClientSecret,
    [string]$Username,
    [Security.SecureString]$Password,
    [int]$SiteId = 20124,
    [string]$GroupIds = '',
    [string[]]$UploadRoots,
    [switch]$EnableWrite,
    [switch]$EnableDelete,
    [switch]$UseUserAccount,
    [switch]$UseBasicAuth,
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
    $authMode = Get-UserEnvironmentValue -Name 'INKNOWLEDGE_AUTH_MODE'
    if ([string]::IsNullOrWhiteSpace($authMode)) { $authMode = 'oauth2_client_credentials' }
    $required = if ($authMode -in @('basic', 'portal_session')) {
        'INKNOWLEDGE_BASE_URL', 'INKNOWLEDGE_USERNAME', 'INKNOWLEDGE_PASSWORD'
    }
    else {
        'INKNOWLEDGE_BASE_URL', 'INKNOWLEDGE_CLIENT_ID', 'INKNOWLEDGE_CLIENT_SECRET'
    }
    $missing = @($required | Where-Object { -not (Test-ConfiguredValue -Name $_) })
    [pscustomobject]@{
        Configured = $missing.Count -eq 0
        AuthMode = $authMode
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
if ($UseUserAccount -and $UseBasicAuth) {
    throw 'Выберите только один режим: -UseUserAccount или -UseBasicAuth.'
}

$plainSecret = $null
$plainPassword = $null
$secretPointer = [IntPtr]::Zero
$passwordPointer = [IntPtr]::Zero
try {
    $authMode = if ($UseUserAccount) { 'portal_session' } elseif ($UseBasicAuth) { 'basic' } else { 'oauth2_client_credentials' }
    if ($UseUserAccount -or $UseBasicAuth) {
        if ([string]::IsNullOrWhiteSpace($Username)) {
            $Username = Get-UserEnvironmentValue -Name 'INKNOWLEDGE_USERNAME'
        }
        if ([string]::IsNullOrWhiteSpace($Username)) {
            $Username = Read-Host 'Логин или email вашей учетной записи InKnowledge'
        }
        if ([string]::IsNullOrWhiteSpace($Username)) {
            throw 'Логин не может быть пустым.'
        }
        if ($null -eq $Password) {
            $existingPassword = Get-UserEnvironmentValue -Name 'INKNOWLEDGE_PASSWORD'
            if (-not [string]::IsNullOrWhiteSpace($existingPassword)) {
                $plainPassword = $existingPassword
            }
            else {
                $Password = Read-Host 'Пароль учетной записи InKnowledge' -AsSecureString
            }
        }
        if ($null -eq $plainPassword) {
            $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Password)
            $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
        }
        if ([string]::IsNullOrWhiteSpace($plainPassword)) {
            throw 'Пароль не может быть пустым.'
        }
        $ClientId = ''
        $plainSecret = ''
    }
    else {
        if ([string]::IsNullOrWhiteSpace($ClientId)) {
            $ClientId = Get-UserEnvironmentValue -Name 'INKNOWLEDGE_CLIENT_ID'
        }
        if ([string]::IsNullOrWhiteSpace($ClientId)) {
            $ClientId = Read-Host 'ID OAuth 2 клиента'
        }
        if ([string]::IsNullOrWhiteSpace($ClientId)) {
            throw 'ID клиента не может быть пустым.'
        }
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
        $Username = ''
        $plainPassword = ''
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
        INKNOWLEDGE_AUTH_MODE = $authMode
        INKNOWLEDGE_CLIENT_ID = $ClientId.Trim()
        INKNOWLEDGE_CLIENT_SECRET = $plainSecret
        INKNOWLEDGE_USERNAME = $Username.Trim()
        INKNOWLEDGE_PASSWORD = $plainPassword
        INKNOWLEDGE_LANGUAGE_ID = 'ru_RU'
        INKNOWLEDGE_SITE_ID = $SiteId.ToString()
        INKNOWLEDGE_GROUP_IDS = $GroupIds
        INKNOWLEDGE_ALLOW_WRITE = $EnableWrite.ToString().ToLowerInvariant()
        INKNOWLEDGE_ALLOW_DELETE = $EnableDelete.ToString().ToLowerInvariant()
        INKNOWLEDGE_UPLOAD_ROOTS = $uploadRootsValue
        INKNOWLEDGE_TEMPLATE_ROOTS = (Join-Path $projectDir 'templates')
    }
    if (-not $SkipConnectionTest) {
        if ($authMode -eq 'portal_session') {
            & (Join-Path $projectDir 'test-portal-session.ps1') -BaseUrl $settings.INKNOWLEDGE_BASE_URL -Username $settings.INKNOWLEDGE_USERNAME -Password $plainPassword -LanguageId $settings.INKNOWLEDGE_LANGUAGE_ID
        }
        elseif ($authMode -eq 'basic') {
            $credentialBytes = [Text.Encoding]::UTF8.GetBytes("$($settings.INKNOWLEDGE_USERNAME):$plainPassword")
            $headers = @{ Authorization = "Basic $([Convert]::ToBase64String($credentialBytes))" }
        }
        else {
            $tokenResponse = Invoke-RestMethod -Method Post -Uri "$($settings.INKNOWLEDGE_BASE_URL)/o/oauth2/token" -Body @{
                client_id = $settings.INKNOWLEDGE_CLIENT_ID
                client_secret = $plainSecret
                grant_type = 'client_credentials'
            } -ContentType 'application/x-www-form-urlencoded'
            if ([string]::IsNullOrWhiteSpace([string]$tokenResponse.access_token)) {
                throw 'OAuth endpoint не вернул access_token.'
            }
            $headers = @{ Authorization = "Bearer $($tokenResponse.access_token)" }
        }
        if ($authMode -ne 'portal_session') {
            if ($authMode -eq 'oauth2_client_credentials') {
                try {
                    $null = Invoke-RestMethod -Method Get -Uri "$($settings.INKNOWLEDGE_BASE_URL)/o/headless-delivery/v1.0/sites/$SiteId/structured-contents?pageSize=1" -Headers $headers
                }
                catch {
                    throw 'OAuth-токен получен, но Headless Delivery вернул отказ. В приложении включите Liferay.Headless.Delivery.everything.read/write, выберите Client Credentials User и выдайте этому пользователю права на целевой сайт.'
                }
                Write-Host 'OAuth и Headless Delivery проверены.'
                try {
                    $null = Invoke-RestMethod -Method Get -Uri "$($settings.INKNOWLEDGE_BASE_URL)/o/content/list?from=0&size=1&languageId=ru_RU" -Headers $headers
                    Write-Host 'Расширенный поиск InKnowledge доступен.'
                }
                catch {
                    Write-Warning 'Headless Delivery работает, но расширенный поиск /o/content/list недоступен этому OAuth-приложению.'
                }
            }
            else {
                $null = Invoke-RestMethod -Method Get -Uri "$($settings.INKNOWLEDGE_BASE_URL)/o/content/list?from=0&size=1&languageId=ru_RU" -Headers $headers
                Write-Host "$authMode и чтение InKnowledge проверены."
            }
        }
    }

    foreach ($entry in $settings.GetEnumerator()) {
        Set-UserEnvironmentValue -Name $entry.Key -Value $entry.Value
    }

    Write-Host 'Настройка сохранена в пользовательских переменных Windows.'
    Write-Host "Запись: $($settings.INKNOWLEDGE_ALLOW_WRITE). Удаление: $($settings.INKNOWLEDGE_ALLOW_DELETE)."
    Write-Host 'Перезапустите Codex/ChatGPT Desktop один раз. Далее вход через браузер не требуется.'
}
finally {
    if ($secretPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($secretPointer)
    }
    if ($passwordPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    }
    $plainSecret = $null
    $plainPassword = $null
    $ClientSecret = $null
    $Password = $null
}
