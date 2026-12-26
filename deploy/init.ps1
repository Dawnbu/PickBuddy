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
