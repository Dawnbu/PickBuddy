param([switch]$AppsOnly,[switch]$SecondOnly)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot
$names=@('replica','jobs2')
if(!$SecondOnly){$names+=@('market','agent','jobs','inference')}
foreach($name in $names){
    $idPath=Join-Path $root ".runtime/v04/$name.pid"
    if(!(Test-Path -LiteralPath $idPath)){continue}
    $saved=Get-Content $idPath -Raw|ConvertFrom-Json
    $proc=Get-Process -Id $saved.id -ErrorAction SilentlyContinue
    if($proc -and $proc.StartTime.Ticks.ToString() -eq $saved.start){
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id)" | Where-Object {$_.Name -eq 'python.exe' -and $_.CommandLine -match 'market\.(api|worker)'} | ForEach-Object {Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue}
        Stop-Process -Id $proc.Id -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $idPath
}
if (!$SecondOnly) {
    $services = if ($AppsOnly) { @('web','server','agent','worker') } else { @() }
    $project = docker ps --filter "label=com.docker.compose.project=pickbuddy" --format '{{.Names}}'
    if ($project) {
        if (!$env:PROFILE_MASTER_KEY) { $env:PROFILE_MASTER_KEY='unused-for-stop' }
        try { docker compose -f "$root/compose.yaml" stop @services }
        finally { if ($env:PROFILE_MASTER_KEY -eq 'unused-for-stop') { Remove-Item Env:PROFILE_MASTER_KEY } }
    }
}
