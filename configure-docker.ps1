[CmdletBinding()]
param(
    [string]$BaseUrl = 'https://kb.modusbi.ru',
    [string]$ClientId,
    [Security.SecureString]$ClientSecret,
    [string]$Username,
    [Security.SecureString]$Password,
    [int]$SiteId = 20124,
    [string]$GroupIds = '',
    [switch]$EnableWrite,
    [switch]$EnableDelete,
    [switch]$UseUserAccount,
    [switch]$UseBasicAuth,
    [switch]$SkipConnectionTest,
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $projectDir '.env'

function Read-DotEnv {
    param([Parameter(Mandatory)][string]$Path)
    $result = @{}
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $result }
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ([string]::IsNullOrWhiteSpace($line) -or $line.TrimStart().StartsWith('#')) { continue }
        $separator = $line.IndexOf('=')
        if ($separator -le 0) { continue }
        $result[$line.Substring(0, $separator).Trim()] = $line.Substring($separator + 1)
    }
    return $result
}

function Assert-DotEnvValue {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][AllowEmptyString()][string]$Value
    )
    if ($Value.Contains("`r") -or $Value.Contains("`n") -or $Value.Contains([char]0)) {
        throw "$Name содержит недопустимый перевод строки или NUL."
    }
}

$existing = Read-DotEnv -Path $envFile
if ($Check) {
    $authMode = if ($existing.ContainsKey('INKNOWLEDGE_AUTH_MODE')) { $existing['INKNOWLEDGE_AUTH_MODE'] } else { 'oauth2_client_credentials' }
    $required = if ($authMode -in @('basic', 'portal_session')) {
        'INKNOWLEDGE_BASE_URL', 'INKNOWLEDGE_USERNAME', 'INKNOWLEDGE_PASSWORD'
    }
    else {
        'INKNOWLEDGE_BASE_URL', 'INKNOWLEDGE_CLIENT_ID', 'INKNOWLEDGE_CLIENT_SECRET'
    }
    $missing = @($required | Where-Object { -not $existing.ContainsKey($_) -or [string]::IsNullOrWhiteSpace($existing[$_]) -or $existing[$_] -eq 'replace_me' })
    [pscustomobject]@{
        Configured = $missing.Count -eq 0
        AuthMode = $authMode
        BrowserLoginRequired = $false
        EnvFile = $envFile
        Missing = $missing -join ', '
        WriteEnabled = $existing['INKNOWLEDGE_ALLOW_WRITE'] -eq 'true'
        DeleteEnabled = $existing['INKNOWLEDGE_ALLOW_DELETE'] -eq 'true'
        DockerInstalled = $null -ne (Get-Command docker -ErrorAction SilentlyContinue)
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
        if ([string]::IsNullOrWhiteSpace($Username) -and $existing.ContainsKey('INKNOWLEDGE_USERNAME')) {
            $Username = $existing['INKNOWLEDGE_USERNAME']
        }
        if ([string]::IsNullOrWhiteSpace($Username)) {
            $Username = Read-Host 'Логин или email вашей учетной записи InKnowledge'
        }
        if ([string]::IsNullOrWhiteSpace($Username)) { throw 'Логин не может быть пустым.' }
        if ($null -eq $Password -and $existing.ContainsKey('INKNOWLEDGE_PASSWORD') -and -not [string]::IsNullOrWhiteSpace($existing['INKNOWLEDGE_PASSWORD']) -and $existing['INKNOWLEDGE_PASSWORD'] -ne 'replace_me') {
            $plainPassword = $existing['INKNOWLEDGE_PASSWORD']
        }
        if ($null -eq $Password -and $null -eq $plainPassword) {
            $Password = Read-Host 'Пароль учетной записи InKnowledge' -AsSecureString
        }
        if ($null -eq $plainPassword) {
            $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Password)
            $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
        }
        if ([string]::IsNullOrWhiteSpace($plainPassword)) { throw 'Пароль не может быть пустым.' }
        $ClientId = ''
        $plainSecret = ''
    }
    else {
        if ([string]::IsNullOrWhiteSpace($ClientId) -and $existing.ContainsKey('INKNOWLEDGE_CLIENT_ID')) {
            $ClientId = $existing['INKNOWLEDGE_CLIENT_ID']
        }
        if ([string]::IsNullOrWhiteSpace($ClientId)) { $ClientId = Read-Host 'ID OAuth 2 клиента' }
        if ([string]::IsNullOrWhiteSpace($ClientId)) { throw 'ID клиента не может быть пустым.' }
        if ($null -eq $ClientSecret -and $existing.ContainsKey('INKNOWLEDGE_CLIENT_SECRET') -and $existing['INKNOWLEDGE_CLIENT_SECRET'] -ne 'replace_me') {
            $plainSecret = $existing['INKNOWLEDGE_CLIENT_SECRET']
        }
        if ($null -eq $ClientSecret -and $null -eq $plainSecret) {
            $ClientSecret = Read-Host 'Секрет OAuth 2 клиента' -AsSecureString
        }
        if ($null -eq $plainSecret) {
            $secretPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($ClientSecret)
            $plainSecret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($secretPointer)
        }
        if ([string]::IsNullOrWhiteSpace($plainSecret)) { throw 'Секрет клиента не может быть пустым.' }
        $Username = ''
        $plainPassword = ''
    }

    $settings = [ordered]@{
        INKNOWLEDGE_BASE_URL = $BaseUrl.TrimEnd('/')
        INKNOWLEDGE_AUTH_MODE = $authMode
        INKNOWLEDGE_CLIENT_ID = $ClientId.Trim()
        INKNOWLEDGE_CLIENT_SECRET = $plainSecret
        INKNOWLEDGE_USERNAME = $Username.Trim()
        INKNOWLEDGE_PASSWORD = $plainPassword
        INKNOWLEDGE_GROUP_IDS = $GroupIds
        INKNOWLEDGE_LANGUAGE_ID = 'ru_RU'
        INKNOWLEDGE_SITE_ID = $SiteId.ToString()
        INKNOWLEDGE_TIMEOUT_SECONDS = '30'
        INKNOWLEDGE_VERIFY_SSL = 'true'
        INKNOWLEDGE_DOWNLOAD_DIR = '/app/downloads'
        INKNOWLEDGE_MAX_DOWNLOAD_BYTES = '52428800'
        INKNOWLEDGE_ALLOW_WRITE = $EnableWrite.ToString().ToLowerInvariant()
        INKNOWLEDGE_ALLOW_DELETE = $EnableDelete.ToString().ToLowerInvariant()
        INKNOWLEDGE_UPLOAD_ROOTS = '/data/uploads'
        INKNOWLEDGE_MAX_UPLOAD_BYTES = '52428800'
        INKNOWLEDGE_TEMPLATE_ROOTS = '/app/templates'
        INKNOWLEDGE_MAX_TEMPLATE_BYTES = '1048576'
        INKNOWLEDGE_MAX_BATCH_ITEMS = '100'
    }
    foreach ($entry in $settings.GetEnumerator()) {
        Assert-DotEnvValue -Name $entry.Key -Value $entry.Value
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

    $lines = @(
        '# Local secrets for InKnowledge MCP. Never commit this file.'
        '# Generated by configure-docker.ps1.'
    ) + @($settings.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" })
    [IO.File]::WriteAllLines($envFile, $lines, [Text.UTF8Encoding]::new($false))

    Write-Host 'Локальный .env создан. Он игнорируется Git.'
    Write-Host "Запись: $($settings.INKNOWLEDGE_ALLOW_WRITE). Удаление: $($settings.INKNOWLEDGE_ALLOW_DELETE)."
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
