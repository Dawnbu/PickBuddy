#Requires -Version 7.4
$ErrorActionPreference = "Stop"
$homeDir = Join-Path $env:LOCALAPPDATA 'PickBuddy\xhs'
$binary = Join-Path $homeDir 'xiaohongshu-mcp-v2.8.0.exe'
$token = (Get-Content (Join-Path $PSScriptRoot '..\.env') | Where-Object { $_ -match '^XHS_MCP_TOKEN=' }) -replace '^XHS_MCP_TOKEN=', ''
if (!$token) { throw 'Set XHS_MCP_TOKEN in .env first' }
if ((Get-FileHash $binary).Hash -ne 'b687e45f5368c419b8657f93e3247bbec49cd6b11a71c6629b128365f53e54b2') { throw 'Invalid MCP binary checksum' }
$settings = @{
    AUTH_TOKEN = $token.Trim()
    COOKIES_PATH = Join-Path $homeDir 'cookies.json'
}
Start-Process -FilePath $binary -WorkingDirectory $homeDir -Environment $settings -ArgumentList '-port','127.0.0.1:18060' -WindowStyle Hidden -PassThru | Select-Object Id
