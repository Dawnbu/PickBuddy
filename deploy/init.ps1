$ErrorActionPreference='Stop'
$dest = Join-Path $PSScriptRoot '.env'
if (!(Test-Path -LiteralPath $dest)) {
    $secrets = foreach ($key in 'PB_DB','PB_ROOT','PB_CDC','PB_INTERNAL','PB_DEMO') {
        "$key=$([Guid]::NewGuid().ToString('N'))"
    }
    [IO.File]::WriteAllLines($dest, $secrets)
}
Get-Content -LiteralPath $dest | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=(.+)$') { [Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process') }
}
