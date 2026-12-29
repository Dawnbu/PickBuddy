$ErrorActionPreference='Stop'
$rootEnv = Join-Path (Split-Path $PSScriptRoot) '.env'
$dest = Join-Path $PSScriptRoot '.env'
if (Test-Path -LiteralPath $rootEnv) {
    $privateSetting = Select-String -LiteralPath $rootEnv -Pattern '^PB_PRIVATE_ENV=(.+)$'
    if ($privateSetting) { $env:PB_PRIVATE_ENV=$privateSetting.Matches[0].Groups[1].Value }
}
if ($env:PB_PRIVATE_ENV) {
    $dest=$env:PB_PRIVATE_ENV
    if (!(Test-Path -LiteralPath $dest)) { throw 'Private configuration missing. Restore it before starting.' }
}
if (!(Test-Path -LiteralPath $dest)) {
    $private = Join-Path $env:LOCALAPPDATA ('PickBuddy/' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $private | Out-Null
    $dest = Join-Path $private 'services.env'
    $secrets = foreach ($key in 'PB_DB','PB_ROOT','PB_CDC','PB_INTERNAL') {
        "$key=$([Guid]::NewGuid().ToString('N'))"
    }
    [IO.File]::WriteAllLines($dest, $secrets)
    $env:PB_PRIVATE_ENV = $dest.Replace('\','/')
    [IO.File]::AppendAllText($rootEnv, "`nPB_PRIVATE_ENV=$env:PB_PRIVATE_ENV`n")
}
Get-Content -LiteralPath $dest | ForEach-Object {
    if ($_ -match '^(PB_DB|PB_ROOT|PB_CDC|PB_INTERNAL)=(.+)$') {
        [Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process')
    }
}
$localSecrets = Join-Path (Split-Path $PSScriptRoot) 'secrets'
$localOverrides = Join-Path $localSecrets 'local/.env'
if (!(Test-Path -LiteralPath $localOverrides)) {
    New-Item -ItemType Directory -Path (Split-Path $localOverrides) -Force | Out-Null
    [IO.File]::WriteAllText($localOverrides, "# 本地覆盖配置。未填写的变量沿用启动环境，删除整行即可恢复。"+[char]10)
}
if (Test-Path -LiteralPath (Join-Path $localSecrets 'admins.json') -PathType Leaf) {
    $env:PB_LOCAL_ADMINS='/bootstrap/admins.json'
    $env:PB_LOCAL_ADMIN_SOURCE='../secrets/admins.json'
}
