# 백업 꺼내기(pull-backups.sh)를 Windows 예약 작업으로 등록한다. 사용자가 한 번 실행한다(관리자 권한 필요 없음).
#
#   powershell -ExecutionPolicy Bypass -File deploy\backup\register-pull-task.ps1 -Dest <저장소 밖 폴더> [-WhatIf]
#
# 매일 16:15(주간장 마감 뒤)에 실행하고, 그 시각에 PC 가 꺼져 있었으면 켜진 뒤 실행한다. 로그인해 있을 때만 돈다(암호를 저장하지 않는다).
# Docker 가 꺼져 있으면 그 실행은 실패로 끝난다. 백업은 클러스터에 7개 남으므로 다음 성공한 실행이 한꺼번에 복사한다.
# 로그: <Dest>\pull-backups.log. 결과 코드는 Get-ScheduledTaskInfo 의 LastTaskResult (0 정상, 1 실패, 3 새 백업 없음).
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)][string]$Dest,
    [string]$BashPath = "",
    [string]$TaskName = "margin-watch-pull-backups"
)
$ErrorActionPreference = 'Stop'

$script = Join-Path $PSScriptRoot 'pull-backups.sh'
if (-not (Test-Path -LiteralPath $script)) { throw "pull-backups.sh not found next to this script" }
# worktree 는 지워질 수 있으므로 거기서 등록하지 않는다
if ($script -match '\\\.claude\\worktrees\\') { throw "run this from the main checkout, not from a worktree" }
if (-not (Test-Path -LiteralPath $Dest -PathType Container)) { throw "destination folder does not exist: create it first" }
$Dest = (Resolve-Path -LiteralPath $Dest).Path.TrimEnd('\')
if (-not $BashPath) {
    # Windows 의 bash.exe(WSL)가 아니라 Git Bash 를 쓴다
    $git = (Get-Command git.exe -ErrorAction Stop).Source
    # git.exe 는 Git\cmd 또는 Git\mingw64\bin 에 있다. 위로 올라가며 bin\bash.exe 를 찾는다
    for ($d = Split-Path $git; $d; $d = Split-Path $d) {
        $candidate = Join-Path $d 'bin\bash.exe'
        if (Test-Path -LiteralPath $candidate) { $BashPath = $candidate; break }
    }
}
if (-not $BashPath -or -not (Test-Path -LiteralPath $BashPath)) { throw "Git Bash not found; pass -BashPath" }

$arguments = '"{0}" --dest "{1}" --log "{1}\pull-backups.log"' -f $script, $Dest
$action = New-ScheduledTaskAction -Execute $BashPath -Argument $arguments
$trigger = New-ScheduledTaskTrigger -Daily -At '16:15'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
if ($PSCmdlet.ShouldProcess($TaskName, "register daily 16:15 task")) {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Description 'Copy margin-watch database backups from the k3d cluster to this PC' -Force | Out-Null
    Write-Output "registered: $TaskName (daily 16:15, runs after power-on if missed)"
}
