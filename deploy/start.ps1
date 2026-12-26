param([switch]$Rebuild,[switch]$Second,[switch]$NoSeed,[switch]$HostApps)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot
Set-Location -LiteralPath $root
. ./deploy/init.ps1
$run=Join-Path $root '.runtime/v04'
New-Item -Path $run -ItemType Directory -Force | Out-Null
$env:PYTHON_DOTENV_DISABLED='1'
# The per-installation profile key must survive rebuilds. Never rotate it implicitly.
if (!$env:PROFILE_MASTER_KEY) {
    $keyPath=Join-Path $run 'profiles.key'
    if (!(Test-Path -LiteralPath $keyPath)) {
        $bytes=[byte[]]::new(32)
        [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
        [IO.File]::WriteAllText($keyPath,[Convert]::ToBase64String($bytes))
    }
    $env:PB_PROFILE_KEY_FILE=$keyPath
}
$env:PYTHONIOENCODING='utf-8'
$python=Join-Path $root 'pickbuddy-agent/.venv/Scripts/python.exe'
$jar='pickbuddy-server/target/pickbuddy-server-0.4.0.jar'
function Confirm-ExecutableResult([string]$Name){
    if($LASTEXITCODE -ne 0){throw "$Name failed ($LASTEXITCODE)"}
}
function Wait-MarketService([string]$Uri){
    for($i=0;$i -lt 90;$i++){
        try {
            $response=Invoke-RestMethod -Uri $Uri -TimeoutSec 2
            if($null -ne $response){return}
        }catch{}
        Start-Sleep -Seconds 1
    }
    throw "Service timeout $Uri - check $run"
}
function Start-MarketProcess($Name,$Executable,$Arguments,$WorkingDirectory){
    $idPath=Join-Path $run "$Name.pid"
    if(Test-Path $idPath){
        $saved=Get-Content $idPath -Raw | ConvertFrom-Json
        $proc=Get-Process -Id $saved.id -ErrorAction SilentlyContinue
        if($proc -and $proc.StartTime.Ticks.ToString() -eq $saved.start){return}
    }
    $proc=Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $WorkingDirectory -PassThru -WindowStyle Hidden -RedirectStandardOutput "$run/$Name.out.log" -RedirectStandardError "$run/$Name.err.log"
    @{id=$proc.Id;start=$proc.StartTime.Ticks.ToString()}|ConvertTo-Json|Set-Content $idPath
}
docker info --format '{{.ServerVersion}}' 2>$null
if($LASTEXITCODE -ne 0){docker desktop start; Confirm-ExecutableResult 'Docker Desktop'}
$containerApps = !$HostApps -and !$Second
if ($containerApps -and !$env:PROFILE_MASTER_KEY -and
    (!(Test-Path .env) -or !(Select-String -Quiet -Path .env -Pattern '^PROFILE_MASTER_KEY=.+'))) {
    $env:PROFILE_MASTER_KEY=[IO.File]::ReadAllText($keyPath).Trim()
}
if($Rebuild -or !$containerApps){& ./deploy/stop.ps1 -AppsOnly}
if($Rebuild -or !(Test-Path $python)){
    uv sync --project pickbuddy-agent --frozen
    Confirm-ExecutableResult 'uv'
}
if($Rebuild -or !(Test-Path pickbuddy-web/dist/index.html)){
    if(!(Test-Path pickbuddy-web/node_modules/.bin/vite.cmd)){
        npm.cmd --prefix pickbuddy-web ci
        Confirm-ExecutableResult 'npm'
    }
    npm.cmd --prefix pickbuddy-web run build
    Confirm-ExecutableResult 'vite'
}
if($Rebuild -or !(Test-Path $jar)){
    mvn.cmd -B -ntp -gs deploy/settings.xml -s deploy/settings.xml "-Dmaven.repo.local=$HOME\.m2\repository" -f pickbuddy-server/pom.xml package
    Confirm-ExecutableResult 'maven'
}
if ($containerApps) {
    if ($Rebuild) {
        docker compose build agent
        Confirm-ExecutableResult 'agent build'
    }
    docker compose up -d --wait --wait-timeout 180
} else {
    docker compose -f deploy/compose.yaml up -d --wait --wait-timeout 180
}
Confirm-ExecutableResult 'compose'
if (!$containerApps) {
    $env:PB_CANAL='on'
    $env:PB_PORT='8027'
    Start-MarketProcess 'market' 'java' "-XX:ActiveProcessorCount=4 -Xmx420m -jar $jar" $root
}
Wait-MarketService 'http://127.0.0.1:8027/api/health'
if(!$NoSeed){
    & $python deploy/seed.py
    Confirm-ExecutableResult 'seed'
    & $python deploy/guides.py
    Confirm-ExecutableResult 'guides'
    & $python deploy/assortment.py
    Confirm-ExecutableResult 'assortment'
    [IO.File]::WriteAllText("$run/accounts.md","# PickBuddy 0.4 · 本地体验账号`n`n[打开商城](http://127.0.0.1:8027/#login)`n`n- 消费者 buyer`n- 商家 merchant`n- 运营 owner`n`n以上账号的初始密码为 $env:PB_DEMO`n`n仅供本机演示，不要分享此文件或 deploy/.env。")
}
if ($containerApps) {
    Write-Host 'PickBuddy http://127.0.0.1:8027/'
    return
}
# Optional, machine-local GGUF. No credentials or local paths in the repository.
if(!$env:PB_MODELS -and (Test-Path -LiteralPath "$run/local-model.json")){
    $modelConfig=Get-Content -LiteralPath "$run/local-model.json" -Raw|ConvertFrom-Json
    $server=Join-Path $run 'llama-b13678/llama-server.exe'
    if((Test-Path -LiteralPath $server -PathType Leaf) -and $modelConfig.model -like '*.gguf' -and (Test-Path -LiteralPath $modelConfig.model -PathType Leaf)){
        if(!(Test-Path -LiteralPath "$run/inference.key")){
            [IO.File]::WriteAllText("$run/inference.key",[Guid]::NewGuid().ToString('N'))
        }
        $env:PB_MODEL_TOKEN=[IO.File]::ReadAllText("$run/inference.key").Trim()
        $env:PB_MODEL_PORT='18431'
        $env:PB_MODELS='Qwen3-4B'
        Start-MarketProcess 'inference' $server ('--host 127.0.0.1 --port 18431 --alias Qwen3-4B --offline --no-webui --no-slots --no-mmproj --ctx-size 4096 --parallel 1 --cache-ram 0 --threads 4 --chat-template chatml --reasoning off --reasoning-format none --sleep-idle-seconds 180 --api-key-file "'+$run+'/inference.key" -m "'+$modelConfig.model+'"') $root
    }
}
Start-MarketProcess 'agent' $python '-u -m uvicorn market.api:app --host 127.0.0.1 --port 8041 --no-access-log' "$root/pickbuddy-agent"
Wait-MarketService 'http://127.0.0.1:8041/health'
Start-MarketProcess 'jobs' $python '-u -m market.worker' "$root/pickbuddy-agent"
if($Second){
    $env:PB_CANAL='off'
    $env:PB_PORT='8028'
    Start-MarketProcess 'replica' 'java' "-Xmx280m -XX:ActiveProcessorCount=3 -jar $jar" $root
    Start-MarketProcess 'jobs2' $python '-u -m market.worker' "$root/pickbuddy-agent"
    Wait-MarketService 'http://127.0.0.1:8028/api/health'
}
Write-Host 'PickBuddy http://127.0.0.1:8027/'
