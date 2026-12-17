# 응답기 실행 래퍼. 예약 작업 mw-responder(register-responder-task.ps1)가 로그온 때 이 파일을 실행한다.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File ops-agent\run-responder.ps1 [-EnvFile <경로>] [-DataDir <경로>]
#   powershell -NoProfile -ExecutionPolicy Bypass -File ops-agent\run-responder.ps1 -Stop     # 도는 응답기만 끝낸다
#
# 하는 일(사용자 확인 2026-12-11):
#   1) .env 에서 SLACK_AI_WEBHOOK= 으로 시작하는 줄 '하나만' 읽어 이 프로세스의 환경변수로만 넣는다.
#      사용자·시스템 환경변수(setx)에 저장하지 않고, 값은 화면·로그 어디에도 쓰지 않는다. 다른 줄은 읽지 않는다(키 등).
#   2) 응답기를 별도 가상환경(<DataDir>\venv, UV_PROJECT_ENVIRONMENT)에서 띄운다. 저장소의 ops-agent\.venv 를 잡지 않아
#      응답기가 도는 동안에도 ops-agent\check.sh 가 돈다. claude -p 가 띄우는 MCP 서버도 같은 가상환경을 쓴다.
#   3) 로그는 <DataDir>\responder.log 에 덧붙인다(영어, 값 없음).
#   4) 띄우기 직전(.env 확인을 통과한 뒤)에 같은 <DataDir> 를 쓰는 이전 응답기(uv·python 트리)를 끝낸다. Stop-ScheduledTask 는 이 래퍼(powershell)만
#      끝내고 그 밑의 uv·python 은 남긴다(2026-12-12 U4 S9 에서 확인: 재시작 뒤 응답기가 둘 돌았다). 그래서 다시 띄우면 교체가 된다.
# 응답기는 claude·MCP 서버를 띄울 때 SLACK_AI_WEBHOOK 을 넘기지 않는다(ops_agent/responder/investigate.py).
#
# -Replay(U6, 리플레이 연습 때 손으로만 띄운다. 예약 작업으로 등록하지 않는다):
#   .env 에서 SLACK_REPLAY_WEBHOOK 줄 하나만 읽는다(없으면 보고를 파일로만 남긴다). SLACK_AI_WEBHOOK 은 읽지 않는다.
#   기본 DataDir 는 %LOCALAPPDATA%\margin-watch\replay\responder 라서 실 응답기와 로그·상태가 다르고, -Stop 도 서로를 끝내지 않는다.
#   응답기에 --target replay 를 넘긴다. 끝낼 때: run-responder.ps1 -Replay -Stop
[CmdletBinding()]
param(
    [string]$EnvFile = "",
    [string]$DataDir = "",
    [string]$UvPath = "uv",          # 시험용(test-run-responder.ps1 이 가짜를 넘긴다)
    [string[]]$ResponderArgs = @(),  # 응답기에 그대로 넘길 인자(예: --once)
    [switch]$Stop,                   # 이전 응답기만 끝내고 띄우지 않는다
    [switch]$Replay                  # 리플레이 연습 응답기(U6)
)
$ErrorActionPreference = 'Stop'
$Name = if ($Replay) { 'SLACK_REPLAY_WEBHOOK' } else { 'SLACK_AI_WEBHOOK' }

$opsAgent = $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path (Split-Path $opsAgent -Parent) '.env' }
if (-not $DataDir) {
    if (-not $env:LOCALAPPDATA) { throw "LOCALAPPDATA is not set; pass -DataDir" }
    $DataDir = if ($Replay) { Join-Path $env:LOCALAPPDATA 'margin-watch\replay\responder' } else { Join-Path $env:LOCALAPPDATA 'margin-watch\responder' }
}
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$log = Join-Path $DataDir 'responder.log'

function Write-Log([string]$message, [string]$level = 'ERROR') {
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss,fff')
    Add-Content -LiteralPath $log -Value "$stamp $level $message" -Encoding UTF8
    [Console]::Error.WriteLine($message)
}

# 같은 로그 파일(= 같은 DataDir)로 도는 응답기 프로세스. 명령줄에 모듈 이름과 로그 경로가 둘 다 있는 것만 고른다
function Get-ResponderProcessId {
    $isWindowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
    if ($isWindowsHost) {
        # Windows PowerShell 5.1 의 Get-Process 에는 CommandLine 이 없어 CIM 으로 읽는다
        $found = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine } |
            ForEach-Object { [pscustomobject]@{ Id = [int]$_.ProcessId; CommandLine = $_.CommandLine } }
    } else {
        $found = Get-Process | Where-Object { $_.CommandLine } |
            ForEach-Object { [pscustomobject]@{ Id = $_.Id; CommandLine = $_.CommandLine } }
    }
    $found | Where-Object { $_.Id -ne $PID -and $_.CommandLine.Contains('ops_agent.responder') -and $_.CommandLine.Contains($log) } |
        ForEach-Object { $_.Id }
}

function Stop-PreviousResponder {
    $ids = @(Get-ResponderProcessId)
    foreach ($id in $ids) {
        if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
            # 트리째(uv -> python -> python). 이미 끝난 하위 프로세스의 오류는 cmd 안에서 버린다(5.1 은 stderr 를 예외로 바꾼다)
            & cmd.exe /c "taskkill /T /F /PID $id >nul 2>&1"
        } else {
            Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
        }
    }
    if ($ids.Count -gt 0) { Write-Log "stopped previous responder (pids $($ids -join ','))" 'INFO' }
    return $ids.Count
}

if ($Stop) {
    Stop-PreviousResponder | Out-Null
    exit 0
}

# .env 에서 이 이름의 줄만 고른다. 주석(#)·다른 이름은 보지 않는다. 값은 변수에만 담고 출력하지 않는다
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Write-Log "env file not found: $EnvFile"
    exit 2
}
$optional = $false
$found = @(Get-Content -LiteralPath $EnvFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$Name\s*=" })
if ($Replay -and $found.Count -eq 0) {
    # #replay 채널이 아직 없으면 보고를 파일로만 남긴다
    $found = @("$Name=")
    $optional = $true
} elseif ($found.Count -ne 1) {
    Write-Log "$Name must appear exactly once in $EnvFile (found $($found.Count))"
    exit 2
}
$value = ($found[0] -replace "^\s*$Name\s*=", '').Trim()
if ($value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))) {
    $value = $value.Substring(1, $value.Length - 2).Trim()
}
if (-not $value -and -not $optional) {
    Write-Log "$Name is empty in $EnvFile"
    exit 2
}
if ($value) {
    [Environment]::SetEnvironmentVariable($Name, $value, 'Process')
} else {
    Write-Log "$Name is not set; replay reports go to files only" 'INFO'
}
Remove-Variable value, found

# .env 확인을 통과한 뒤에만 이전 응답기를 끝낸다(새로 못 띄우는데 돌던 것까지 끝내지 않게)
Stop-PreviousResponder | Out-Null
$env:UV_PROJECT_ENVIRONMENT = Join-Path $DataDir 'venv'
$arguments = @('run', '--frozen', '--directory', $opsAgent, 'python', '-m', 'ops_agent.responder', '--log-file', $log)
if ($Replay) { $arguments += @('--target', 'replay') }
$arguments += $ResponderArgs
& $UvPath @arguments
exit $LASTEXITCODE
