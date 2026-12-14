# 조치 실행기(U5) 실행 래퍼. 예약 작업 mw-actions(register-actions-task.ps1)가 로그온 때 이 파일을 실행한다.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File ops-agent\run-actions.ps1 [-EnvFile <경로>] [-DataDir <경로>]
#   powershell -NoProfile -ExecutionPolicy Bypass -File ops-agent\run-actions.ps1 -Stop     # 도는 실행기만 끝낸다
#
# 하는 일(run-responder.ps1 과 같은 방식):
#   1) .env 에서 아래 네 이름으로 시작하는 줄만 하나씩 읽어 이 프로세스의 환경변수로만 넣는다.
#      SLACK_APP_TOKEN, SLACK_BOT_TOKEN, SLACK_APPROVALS_CHANNEL, SLACK_MEMBER_ID
#      앱 토큰 회전용 SLACK_APP_REFRESH_TOKEN, SLACK_CLIENT_ID, SLACK_CLIENT_SECRET 는 있으면 함께 넘긴다
#      (셋 다 있거나 셋 다 없어야 한다. 실행기가 12시간마다 앱 토큰을 갱신하고 새 값은 <DataDir> 에만 쓴다).
#      사용자·시스템 환경변수(setx)에 저장하지 않고, 값은 화면·로그 어디에도 쓰지 않는다. 다른 줄(키 등)은 읽지 않는다.
#   2) 실행기를 별도 가상환경(<DataDir>\venv)에서 띄운다. 저장소의 ops-agent\.venv 를 잡지 않는다.
#   3) 실행기의 데이터(요청·감사 로그·받은편지함·KILL)는 <DataDir> 에, 로그는 <DataDir>\actions.log 에 둔다(영어, 값 없음).
#      응답기는 같은 <DataDir>\inbox 에 제안 파일을 넣는다(기본 %LOCALAPPDATA%\margin-watch\actions).
#   4) 띄우기 직전(.env 확인을 통과한 뒤)에 같은 <DataDir> 를 쓰는 이전 실행기(uv·python 트리)를 끝낸다.
#      실행 중에 끝나도 다시 실행하지 않는다: 감사 로그에 'executing' 이 남은 요청은 끝 상태로 본다.
# 실행기는 claude 를 부르지 않는다. 클러스터 쓰기는 사람이 승인한 요청만, ops-agent-operator 를 흉내내어(--as) 한다.
[CmdletBinding()]
param(
    [string]$EnvFile = "",
    [string]$DataDir = "",
    [string]$UvPath = "uv",          # 시험용(test-run-actions.ps1 이 가짜를 넘긴다)
    [string[]]$ActionsArgs = @(),    # 'run' 뒤에 그대로 넘길 인자(예: --once, --no-slack)
    [switch]$Stop                    # 이전 실행기만 끝내고 띄우지 않는다
)
$ErrorActionPreference = 'Stop'
$Names = @('SLACK_APP_TOKEN', 'SLACK_BOT_TOKEN', 'SLACK_APPROVALS_CHANNEL', 'SLACK_MEMBER_ID')
$RotationNames = @('SLACK_APP_REFRESH_TOKEN', 'SLACK_CLIENT_ID', 'SLACK_CLIENT_SECRET')

$opsAgent = $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path (Split-Path $opsAgent -Parent) '.env' }
if (-not $DataDir) {
    if (-not $env:LOCALAPPDATA) { throw "LOCALAPPDATA is not set; pass -DataDir" }
    $DataDir = Join-Path $env:LOCALAPPDATA 'margin-watch\actions'
}
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$log = Join-Path $DataDir 'actions.log'

function Write-Log([string]$message, [string]$level = 'ERROR') {
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss,fff')
    Add-Content -LiteralPath $log -Value "$stamp $level $message" -Encoding UTF8
    [Console]::Error.WriteLine($message)
}

# 같은 로그 파일(= 같은 DataDir)로 도는 실행기 프로세스. 명령줄에 모듈 이름과 로그 경로가 둘 다 있는 것만 고른다
function Get-ActionsProcessId {
    $isWindowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
    if ($isWindowsHost) {
        $found = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine } |
            ForEach-Object { [pscustomobject]@{ Id = [int]$_.ProcessId; CommandLine = $_.CommandLine } }
    } else {
        $found = Get-Process | Where-Object { $_.CommandLine } |
            ForEach-Object { [pscustomobject]@{ Id = $_.Id; CommandLine = $_.CommandLine } }
    }
    $found | Where-Object { $_.Id -ne $PID -and $_.CommandLine.Contains('ops_agent.actions') -and $_.CommandLine.Contains($log) } |
        ForEach-Object { $_.Id }
}

function Stop-PreviousActions {
    $ids = @(Get-ActionsProcessId)
    foreach ($id in $ids) {
        if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
            & cmd.exe /c "taskkill /T /F /PID $id >nul 2>&1"
        } else {
            Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
        }
    }
    if ($ids.Count -gt 0) { Write-Log "stopped previous actions daemon (pids $($ids -join ','))" 'INFO' }
    return $ids.Count
}

if ($Stop) {
    Stop-PreviousActions | Out-Null
    exit 0
}

# .env 에서 네 이름의 줄만 고른다. 주석(#)·다른 이름은 보지 않는다. 값은 변수에만 담고 출력하지 않는다
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Write-Log "env file not found: $EnvFile"
    exit 2
}
$lines = @(Get-Content -LiteralPath $EnvFile -Encoding UTF8)
$values = @{}
$present = @($RotationNames | Where-Object { $n = $_; @($lines | Where-Object { $_ -match "^\s*$n\s*=" }).Count -gt 0 })
if ($present.Count -ne 0 -and $present.Count -ne $RotationNames.Count) {
    Write-Log "token rotation needs all of $($RotationNames -join ', ') in $EnvFile (found $($present -join ', '))"
    exit 2
}
if ($present.Count -eq $RotationNames.Count) { $Names = $Names + $RotationNames }
foreach ($name in $Names) {
    $found = @($lines | Where-Object { $_ -match "^\s*$name\s*=" })
    if ($found.Count -ne 1) {
        Write-Log "$name must appear exactly once in $EnvFile (found $($found.Count))"
        exit 2
    }
    $value = ($found[0] -replace "^\s*$name\s*=", '').Trim()
    if ($value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))) {
        $value = $value.Substring(1, $value.Length - 2).Trim()
    }
    if (-not $value) {
        Write-Log "$name is empty in $EnvFile"
        exit 2
    }
    $values[$name] = $value
}
foreach ($name in $Names) { [Environment]::SetEnvironmentVariable($name, $values[$name], 'Process') }
Remove-Variable values, value, found, lines, present

Stop-PreviousActions | Out-Null
$env:UV_PROJECT_ENVIRONMENT = Join-Path $DataDir 'venv'
$arguments = @('run', '--frozen', '--directory', $opsAgent, 'python', '-m', 'ops_agent.actions',
    '--data-dir', $DataDir, '--log-file', $log, 'run') + $ActionsArgs
& $UvPath @arguments
exit $LASTEXITCODE
