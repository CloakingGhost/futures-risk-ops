# 백업 꺼내기 예약 작업을 지운다. 이미 복사한 백업 파일은 그대로 둔다. 사용자가 실행한다.
#
#   powershell -ExecutionPolicy Bypass -File deploy\backup\unregister-pull-task.ps1 [-WhatIf]
[CmdletBinding(SupportsShouldProcess = $true)]
param([string]$TaskName = "margin-watch-pull-backups")
$ErrorActionPreference = 'Stop'

if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) {
    Write-Output "not registered: $TaskName"
    exit 0
}
if ($PSCmdlet.ShouldProcess($TaskName, "unregister task")) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "unregistered: $TaskName (backup files were kept)"
}
