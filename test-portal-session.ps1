[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BaseUrl,
    [Parameter(Mandatory)][string]$Username,
    [Parameter(Mandatory)][string]$Password,
    [string]$LanguageId = 'ru_RU'
)

$ErrorActionPreference = 'Stop'
$base = $BaseUrl.TrimEnd('/')
$userAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36'
$browserHeaders = @{
    Accept = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
    'Accept-Language' = 'ru-RU,ru;q=0.9,en;q=0.7'
}

$page = Invoke-WebRequest -Method Get -Uri "$base/c/portal/login" -SessionVariable portalSession -UserAgent $userAgent -Headers $browserHeaders -TimeoutSec 30 -UseBasicParsing
$form = [regex]::Match($page.Content, '<form\b[^>]*action=["'']([^"'']*com_liferay_login[^"'']*)["'']', 'IgnoreCase')
if (-not $form.Success) { throw 'Форма входа InKnowledge не найдена.' }
$action = [Net.WebUtility]::HtmlDecode($form.Groups[1].Value)
$loginUri = [Uri]::new([Uri]$base, $action).AbsoluteUri
$fields = @{}
foreach ($input in [regex]::Matches($page.Content, '<input\b[^>]*>', 'IgnoreCase')) {
    $name = [regex]::Match($input.Value, 'name=["'']([^"'']+)["'']', 'IgnoreCase')
    if (-not $name.Success) { continue }
    $value = [regex]::Match($input.Value, 'value=["'']([^"'']*)["'']', 'IgnoreCase')
    $fields[[Net.WebUtility]::HtmlDecode($name.Groups[1].Value)] = if ($value.Success) {
        [Net.WebUtility]::HtmlDecode($value.Groups[1].Value)
    }
    else { '' }
}
$prefix = '_com_liferay_login_web_portlet_LoginPortlet_'
$fields[$prefix + 'login'] = $Username
$fields[$prefix + 'password'] = $Password
$fields[$prefix + 'rememberMe'] = 'true'
$referer = if ($null -ne $page.BaseResponse.RequestMessage) {
    [string]$page.BaseResponse.RequestMessage.RequestUri
}
else {
    [string]$page.BaseResponse.ResponseUri
}
$response = Invoke-WebRequest -Method Post -Uri $loginUri -WebSession $portalSession -Body $fields -UserAgent $userAgent -Headers @{
    Origin = $base
    Referer = $referer
} -TimeoutSec 30 -UseBasicParsing
if ($response.Content -match [regex]::Escape($prefix + 'password')) {
    throw 'InKnowledge отклонил логин или пароль.'
}
$null = Invoke-RestMethod -Method Get -Uri "$base/o/content/list?from=0&size=1&languageId=$LanguageId" -WebSession $portalSession -UserAgent $userAgent -Headers @{ Referer = $base + '/' } -TimeoutSec 30
Write-Host 'Сессионный вход и чтение InKnowledge проверены.'
