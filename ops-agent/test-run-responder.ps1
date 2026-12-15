# run-responder.ps1 시험(가짜 uv, 합성 .env). 통과하면 0. CI scripts 잡이 pwsh 로 부른다. PC 에서도:
#   pwsh -NoProfile -File ops-agent/test-run-responder.ps1      (또는 powershell -NoProfile -ExecutionPolicy Bypass -File ...)
# 응답기·클러스터·Slack 을 쓰지 않는다. 값은 모두 합성이다(FAKE 표시, 웹훅 모양 아님).
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path $PSScriptRoot 'run-responder.ps1'
$root = Join-Path ([System.IO.Path]::GetTempPath()) ("mw-run-responder-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$synthetic = 'FAKEWEBHOOKVALUE01'

# 가짜 uv: 받은 인자와, 환경변수가 기대한 값인지(참·거짓)만 적는다. 값 자체는 적지 않는다
$fakeUv = Join-Path $root 'fake-uv.ps1'
Set-Content -LiteralPath $fakeUv -Encoding UTF8 -Value @'
$record = [ordered]@{
    args = @($args)
    webhook_matches = ($env:SLACK_AI_WEBHOOK -eq $env:FAKE_EXPECTED)
    replay_matches = ($env:SLACK_REPLAY_WEBHOOK -eq $env:FAKE_EXPECTED)
    ai_set = [bool]$env:SLACK_AI_WEBHOOK
    replay_set = [bool]$env:SLACK_REPLAY_WEBHOOK
    other_key_set = [bool]$env:FAKE_OTHER_KEY
    uv_env = $env:UV_PROJECT_ENVIRONMENT
}
$record | ConvertTo-Json | Set-Content -LiteralPath $env:FAKE_RECORD -Encoding UTF8
exit 0
'@

$failed = 0
function Check([string]$what, [bool]$ok) {
    # Write-Host: Invoke-Case 안에서 불려도 함수의 반환값에 섞이지 않게
    if ($ok) { Write-Host "  ok: $what" } else { Write-Host "  FAIL: $what"; $script:failed++ }
}
function Invoke-Case([string]$name, [string[]]$lines, [switch]$Replay) {
    Write-Host "== $name"
    $dir = Join-Path $root ([guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $dir | Out-Null
    $envFile = Join-Path $dir '.env'
    if ($null -ne $lines) { Set-Content -LiteralPath $envFile -Value $lines -Encoding UTF8 }
    $env:FAKE_RECORD = Join-Path $dir 'record.json'
    $env:FAKE_EXPECTED = $synthetic
    Remove-Item Env:SLACK_AI_WEBHOOK, Env:SLACK_REPLAY_WEBHOOK, Env:UV_PROJECT_ENVIRONMENT, Env:FAKE_OTHER_KEY -ErrorAction SilentlyContinue
    $output = & $wrapper -EnvFile $envFile -DataDir (Join-Path $dir 'data') -UvPath $fakeUv -ResponderArgs '--once' -Replay:$Replay 2>&1 | Out-String
    $code = $LASTEXITCODE
    $logFile = Join-Path $dir 'data/responder.log'
    $logText = if (Test-Path -LiteralPath $logFile) { Get-Content -LiteralPath $logFile -Raw } else { '' }
    $record = if (Test-Path -LiteralPath $env:FAKE_RECORD) { Get-Content -LiteralPath $env:FAKE_RECORD -Raw | ConvertFrom-Json } else { $null }
    Check 'the value never shows in output or log' (-not ($output + $logText).Contains($synthetic))
    return [pscustomobject]@{ Code = $code; Record = $record; Dir = $dir; Output = $output; Log = $logText }
}

$r = Invoke-Case 'one line: passed only to this process, separate venv, log file' @(
    '# synthetic .env for the wrapper test', 'FAKE_OTHER_KEY=FAKEOTHER1', "SLACK_AI_WEBHOOK=$synthetic", 'SLACK_MEMBER_ID=')
Check 'exit 0' ($r.Code -eq 0)
Check 'the responder saw the value' ($r.Record.webhook_matches -eq $true)
Check 'no other line was loaded' ($r.Record.other_key_set -eq $false)
Check 'separate venv under the data dir' ($r.Record.uv_env -eq (Join-Path (Join-Path $r.Dir 'data') 'venv'))
Check 'runs the responder module' ((@($r.Record.args) -join ' ') -match '^run --frozen --directory .+ python -m ops_agent\.responder --log-file .+responder\.log --once$')

$r = Invoke-Case 'quoted value and spaces are trimmed' @("  SLACK_AI_WEBHOOK = `"$synthetic`"  ")
Check 'exit 0' ($r.Code -eq 0)
Check 'the responder saw the unquoted value' ($r.Record.webhook_matches -eq $true)

foreach ($case in @(
        @{ name = 'missing line'; lines = @('SLACK_MEMBER_ID=', "# SLACK_AI_WEBHOOK=$synthetic") },
        @{ name = 'empty value'; lines = @('SLACK_AI_WEBHOOK=') },
        @{ name = 'two lines'; lines = @("SLACK_AI_WEBHOOK=$synthetic", "SLACK_AI_WEBHOOK=$synthetic") },
        @{ name = 'no .env file'; lines = $null })) {
    $r = Invoke-Case "refused: $($case.name)" $case.lines
    Check 'exit 2' ($r.Code -eq 2)
    Check 'the responder was not started' ($null -eq $r.Record)
    Check 'the reason is in the log' ($r.Log -match 'ERROR ')
}

# -Replay(U6): #replay 웹훅만, 없으면 파일로만, 실 웹훅은 안 읽음, --target replay
$r = Invoke-Case 'replay: only the replay webhook line' @("SLACK_AI_WEBHOOK=$synthetic", "SLACK_REPLAY_WEBHOOK=$synthetic") -Replay
Check 'exit 0' ($r.Code -eq 0)
Check 'the replay responder saw the replay value' ($r.Record.replay_matches -eq $true)
Check 'the real webhook was not loaded' ($r.Record.ai_set -eq $false)
Check 'runs with --target replay' ((@($r.Record.args) -join ' ') -match 'python -m ops_agent\.responder --log-file .+responder\.log --target replay --once$')
$r = Invoke-Case 'replay: no replay line means files only' @("SLACK_AI_WEBHOOK=$synthetic") -Replay
Check 'exit 0' ($r.Code -eq 0)
Check 'no webhook at all' (($r.Record.ai_set -eq $false) -and ($r.Record.replay_set -eq $false))
Check 'files-only is logged' ($r.Log -match 'INFO SLACK_REPLAY_WEBHOOK is not set')
$r = Invoke-Case 'replay: two replay lines are refused' @("SLACK_REPLAY_WEBHOOK=$synthetic", "SLACK_REPLAY_WEBHOOK=$synthetic") -Replay
Check 'exit 2' ($r.Code -eq 2)

# 이전 응답기 끝내기: 명령줄에 모듈 이름과 같은 로그 경로가 든 가짜 프로세스를 띄워 둔다
$shell = (Get-Process -Id $PID).Path
function Start-FakeResponder([string]$logPath) {
    $command = "Start-Sleep -Seconds 120 # ops_agent.responder --log-file $logPath"
    return Start-Process -FilePath $shell -ArgumentList @('-NoProfile', '-Command', "`"$command`"") -PassThru
}
function Wait-Exit($process) { return $process.WaitForExit(20000) }

Write-Host "== -Stop: ends a previous responder of the same data dir, leaves others alone"
$dir = Join-Path $root 'stop'
$data = Join-Path $dir 'data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
$mine = Start-FakeResponder (Join-Path $data 'responder.log')
$other = Start-FakeResponder (Join-Path $root 'elsewhere/responder.log')
Start-Sleep -Seconds 2
& $wrapper -Stop -DataDir $data -UvPath $fakeUv 2>&1 | Out-Null
Check 'exit 0' ($LASTEXITCODE -eq 0)
Check 'the same data dir responder was stopped' (Wait-Exit $mine)
Check 'a responder of another data dir keeps running' (-not $other.HasExited)
Check 'the stop is logged' ((Get-Content -LiteralPath (Join-Path $data 'responder.log') -Raw) -match 'INFO stopped previous responder')
Stop-Process -Id $other.Id -Force -ErrorAction SilentlyContinue

Write-Host "== start: replaces a previous responder, but a refused start leaves it running"
$dir = Join-Path $root 'replace'
$data = Join-Path $dir 'data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
$envFile = Join-Path $dir '.env'
Set-Content -LiteralPath $envFile -Value 'SLACK_AI_WEBHOOK=' -Encoding UTF8
$old = Start-FakeResponder (Join-Path $data 'responder.log')
Start-Sleep -Seconds 2
$env:FAKE_RECORD = Join-Path $dir 'record.json'
& $wrapper -EnvFile $envFile -DataDir $data -UvPath $fakeUv 2>&1 | Out-Null
Check 'refused: exit 2' ($LASTEXITCODE -eq 2)
Check 'refused: the old responder still runs' (-not $old.HasExited)
Set-Content -LiteralPath $envFile -Value "SLACK_AI_WEBHOOK=$synthetic" -Encoding UTF8
& $wrapper -EnvFile $envFile -DataDir $data -UvPath $fakeUv -ResponderArgs '--once' 2>&1 | Out-Null
Check 'started: exit 0' ($LASTEXITCODE -eq 0)
Check 'started: the old responder was stopped first' (Wait-Exit $old)
Check 'started: the new one ran' (Test-Path -LiteralPath $env:FAKE_RECORD)

Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item Env:SLACK_AI_WEBHOOK, Env:SLACK_REPLAY_WEBHOOK, Env:UV_PROJECT_ENVIRONMENT, Env:FAKE_RECORD, Env:FAKE_EXPECTED -ErrorAction SilentlyContinue
if ($failed -gt 0) { Write-Output "FAILED: $failed check(s)"; exit 1 }
Write-Output "OK: run-responder tests passed"
exit 0
