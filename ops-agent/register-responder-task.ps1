# 응답기(run-responder.ps1)를 Windows 예약 작업 mw-responder 로 등록하거나 지운다. 사용자가 한 번 실행한다(관리자 권한 필요 없음).
#
#   powershell -ExecutionPolicy Bypass -File ops-agent\register-responder-task.ps1 [-WhatIf]
#   powershell -ExecutionPolicy Bypass -File ops-agent\register-responder-task.ps1 -Stop         # 멈추기(다음 로그온이나 Start-ScheduledTask 까지)
#   powershell -ExecutionPolicy Bypass -File ops-agent\register-responder-task.ps1 -Unregister
#
# 로그온할 때 시작해 계속 돈다(15초마다 Alertmanager 를 읽는다). 끝나면 1분 간격으로 3번까지 다시 시작한다.
# 지금 로그인한 사용자로, 로그인해 있을 때만 돈다(암호를 저장하지 않는다). 그래야 그 사용자의 Claude Code 로그인(구독)을 쓴다.
# 다른 계정·SYSTEM 으로 돌리지 않는다.
# 멈추기는 -Stop 으로 한다. Stop-ScheduledTask 만 쓰면 래퍼(powershell)만 끝나고 uv·python 이 남는다(2026-12-12 확인).
# 상태: Get-ScheduledTask -TaskName mw-responder | Get-ScheduledTaskInfo
# 로그·기록: %LOCALAPPDATA%\margin-watch\responder\(responder.log, runs-YYYY-MM.jsonl, state.json)
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$Unregister,
    [switch]$Stop,
    [string]$TaskName = "mw-responder"
)
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path $PSScriptRoot 'run-responder.ps1'

# 예약 작업을 멈추고, 남은 응답기 프로세스(uv·python)까지 끝낸다
function Stop-Responder {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $wrapper -Stop
}

if ($Stop) {
    if ($PSCmdlet.ShouldProcess($TaskName, "stop task and responder processes")) {
        Stop-Responder
        Write-Output "stopped: $TaskName (start again with: Start-ScheduledTask -TaskName $TaskName)"
    }
    exit 0
}

if ($Unregister) {
    if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) {
        Write-Output "not registered: $TaskName"
        exit 0
    }
    if ($PSCmdlet.ShouldProcess($TaskName, "stop and unregister task")) {
        Stop-Responder
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Output "unregistered: $TaskName (logs and records were kept)"
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $wrapper)) { throw "run-responder.ps1 not found next to this script" }
# worktree 는 지워질 수 있으므로 거기서 등록하지 않는다
if ($wrapper -match '\\\.claude\\worktrees\\') { throw "run this from the main checkout, not from a worktree" }
$envFile = Join-Path (Split-Path $PSScriptRoot -Parent) '.env'
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw ".env not found next to ops-agent (SLACK_AI_WEBHOOK goes there)" }
Get-Command uv -ErrorAction Stop | Out-Null
Get-Command claude -ErrorAction Stop | Out-Null
Get-Command kubectl -ErrorAction Stop | Out-Null

$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $wrapper
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $PSScriptRoot
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
# 5분마다 다시 띄우기(2026-12-15). 로그온 뒤 꺼지면(0xC000013A 로 두 번 확인, 원인 미확인) RestartCount 는 다시 띄우지 않는다.
# MultipleInstances IgnoreNew 라 도는 중이면 아무 일도 하지 않고, 꺼져 있을 때만 새로 띄운다.
$watchdog = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$trigger = @($logon, $watchdog)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
# ExecutionTimeLimit 0 = 시간 제한 없음(상주). 같은 작업이 이미 돌면 새로 띄우지 않는다
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
if ($PSCmdlet.ShouldProcess($TaskName, "register at-logon task (re-started every 5 minutes if it stopped) for $user")) {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
        -Description 'margin-watch alert responder: investigates firing alerts with claude -p (read-only MCP) and posts to Slack' -Force | Out-Null
    Write-Output "registered: $TaskName (at logon of $user, re-started within 5 minutes if it stops; start now with: Start-ScheduledTask -TaskName $TaskName)"
}
