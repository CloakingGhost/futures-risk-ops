# 응답기 실행 래퍼. 예약 작업 mw-responder(register-responder-task.ps1)가 로그온 때 이 파일을 실행한다.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File ops-agent\run-responder.ps1 [-EnvFile <경로>] [-DataDir <경로>]
#
# 하는 일(사용자 확인 2026-12-11):
#   1) .env 에서 SLACK_AI_WEBHOOK= 으로 시작하는 줄 '하나만' 읽어 이 프로세스의 환경변수로만 넣는다.
#      사용자·시스템 환경변수(setx)에 저장하지 않고, 값은 화면·로그 어디에도 쓰지 않는다. 다른 줄은 읽지 않는다(키 등).
#   2) 응답기를 별도 가상환경(<DataDir>\venv, UV_PROJECT_ENVIRONMENT)에서 띄운다. 저장소의 ops-agent\.venv 를 잡지 않아
#      응답기가 도는 동안에도 ops-agent\check.sh 가 돈다. claude -p 가 띄우는 MCP 서버도 같은 가상환경을 쓴다.
#   3) 로그는 <DataDir>\responder.log 에 덧붙인다(영어, 값 없음).
# 응답기는 claude·MCP 서버를 띄울 때 SLACK_AI_WEBHOOK 을 넘기지 않는다(ops_agent/responder/investigate.py).
[CmdletBinding()]
param(
    [string]$EnvFile = "",
    [string]$DataDir = "",
    [string]$UvPath = "uv",          # 시험용(test-run-responder.ps1 이 가짜를 넘긴다)
    [string[]]$ResponderArgs = @()   # 응답기에 그대로 넘길 인자(예: --once)
)
$ErrorActionPreference = 'Stop'
$Name = 'SLACK_AI_WEBHOOK'

$opsAgent = $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path (Split-Path $opsAgent -Parent) '.env' }
if (-not $DataDir) {
    if (-not $env:LOCALAPPDATA) { throw "LOCALAPPDATA is not set; pass -DataDir" }
    $DataDir = Join-Path $env:LOCALAPPDATA 'margin-watch\responder'
}
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$log = Join-Path $DataDir 'responder.log'

function Write-Log([string]$message) {
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss,fff')
    Add-Content -LiteralPath $log -Value "$stamp ERROR $message" -Encoding UTF8
    [Console]::Error.WriteLine($message)
}

# .env 에서 이 이름의 줄만 고른다. 주석(#)·다른 이름은 보지 않는다. 값은 변수에만 담고 출력하지 않는다
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Write-Log "env file not found: $EnvFile"
    exit 2
}
$found = @(Get-Content -LiteralPath $EnvFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$Name\s*=" })
if ($found.Count -ne 1) {
    Write-Log "$Name must appear exactly once in $EnvFile (found $($found.Count))"
    exit 2
}
$value = ($found[0] -replace "^\s*$Name\s*=", '').Trim()
if ($value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))) {
    $value = $value.Substring(1, $value.Length - 2).Trim()
}
if (-not $value) {
    Write-Log "$Name is empty in $EnvFile"
    exit 2
}
[Environment]::SetEnvironmentVariable($Name, $value, 'Process')
Remove-Variable value, found

$env:UV_PROJECT_ENVIRONMENT = Join-Path $DataDir 'venv'
$arguments = @('run', '--frozen', '--directory', $opsAgent, 'python', '-m', 'ops_agent.responder', '--log-file', $log) + $ResponderArgs
& $UvPath @arguments
exit $LASTEXITCODE
