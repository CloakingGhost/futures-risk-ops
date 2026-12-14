# run-actions.ps1 시험(가짜 uv, 합성 .env). 통과하면 0. CI scripts 잡이 pwsh 로 부른다. PC 에서도:
#   pwsh -NoProfile -File ops-agent/test-run-actions.ps1      (또는 powershell -NoProfile -ExecutionPolicy Bypass -File ...)
# 실행기·클러스터·Slack 을 쓰지 않는다. 값은 모두 합성이다(FAKE 표시, 토큰 모양 아님).
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path $PSScriptRoot 'run-actions.ps1'
$root = Join-Path ([System.IO.Path]::GetTempPath()) ("mw-run-actions-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$synthetic = [ordered]@{
    SLACK_APP_TOKEN = 'FAKEAPPVALUE01'
    SLACK_BOT_TOKEN = 'FAKEBOTVALUE01'
    SLACK_APPROVALS_CHANNEL = 'CFAKE00001'
    SLACK_MEMBER_ID = 'UFAKE00001'
}
$rotation = [ordered]@{
    SLACK_APP_REFRESH_TOKEN = 'FAKEREFRESH01'
    SLACK_CLIENT_ID = 'FAKECLIENTID01'
    SLACK_CLIENT_SECRET = 'FAKECLIENTSECRET01'
}

# 가짜 uv: 받은 인자와, 환경변수가 기대한 값인지(참·거짓)만 적는다. 값 자체는 적지 않는다
$fakeUv = Join-Path $root 'fake-uv.ps1'
Set-Content -LiteralPath $fakeUv -Encoding UTF8 -Value @'
$record = [ordered]@{
    args = @($args)
    values_match = ($env:SLACK_APP_TOKEN -eq 'FAKEAPPVALUE01' -and $env:SLACK_BOT_TOKEN -eq 'FAKEBOTVALUE01' -and
                    $env:SLACK_APPROVALS_CHANNEL -eq 'CFAKE00001' -and $env:SLACK_MEMBER_ID -eq 'UFAKE00001')
    other_key_set = [bool]$env:FAKE_OTHER_KEY
    rotation_match = ($env:SLACK_APP_REFRESH_TOKEN -eq 'FAKEREFRESH01' -and $env:SLACK_CLIENT_ID -eq 'FAKECLIENTID01' -and
                      $env:SLACK_CLIENT_SECRET -eq 'FAKECLIENTSECRET01')
    rotation_set = [bool]($env:SLACK_APP_REFRESH_TOKEN -or $env:SLACK_CLIENT_ID -or $env:SLACK_CLIENT_SECRET)
    webhook_set = [bool]$env:SLACK_AI_WEBHOOK
    uv_env = $env:UV_PROJECT_ENVIRONMENT
}
$record | ConvertTo-Json | Set-Content -LiteralPath $env:FAKE_RECORD -Encoding UTF8
exit 0
'@

$failed = 0
function Check([string]$what, [bool]$ok) {
    if ($ok) { Write-Host "  ok: $what" } else { Write-Host "  FAIL: $what"; $script:failed++ }
}
function Clear-Names {
    Remove-Item Env:SLACK_APP_TOKEN, Env:SLACK_BOT_TOKEN, Env:SLACK_APPROVALS_CHANNEL, Env:SLACK_MEMBER_ID,
        Env:SLACK_AI_WEBHOOK, Env:UV_PROJECT_ENVIRONMENT, Env:FAKE_OTHER_KEY, Env:SLACK_APP_REFRESH_TOKEN,
        Env:SLACK_CLIENT_ID, Env:SLACK_CLIENT_SECRET -ErrorAction SilentlyContinue
}
function Good-Lines { return @($synthetic.Keys | ForEach-Object { "$_=$($synthetic[$_])" }) }
function Rotation-Lines { return @($rotation.Keys | ForEach-Object { "$_=$($rotation[$_])" }) }
function Invoke-Case([string]$name, [string[]]$lines) {
    Write-Host "== $name"
    $dir = Join-Path $root ([guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $dir | Out-Null
    $envFile = Join-Path $dir '.env'
    if ($null -ne $lines) { Set-Content -LiteralPath $envFile -Value $lines -Encoding UTF8 }
    $env:FAKE_RECORD = Join-Path $dir 'record.json'
    Clear-Names
    $output = & $wrapper -EnvFile $envFile -DataDir (Join-Path $dir 'data') -UvPath $fakeUv -ActionsArgs '--once' 2>&1 | Out-String
    $code = $LASTEXITCODE
    $logFile = Join-Path $dir 'data/actions.log'
    $logText = if (Test-Path -LiteralPath $logFile) { Get-Content -LiteralPath $logFile -Raw } else { '' }
    $record = if (Test-Path -LiteralPath $env:FAKE_RECORD) { Get-Content -LiteralPath $env:FAKE_RECORD -Raw | ConvertFrom-Json } else { $null }
    $shown = $false
    foreach ($value in @($synthetic.Values) + @($rotation.Values)) { if (($output + $logText).Contains($value)) { $shown = $true } }
    Check 'no value shows in output or log' (-not $shown)
    return [pscustomobject]@{ Code = $code; Record = $record; Dir = $dir; Log = $logText }
}

$r = Invoke-Case 'four lines: passed only to this process, separate venv, data dir and log file' (
    @('# synthetic .env for the wrapper test', 'FAKE_OTHER_KEY=FAKEOTHER1', 'SLACK_AI_WEBHOOK=FAKEWEBHOOK1') + (Good-Lines))
Check 'exit 0' ($r.Code -eq 0)
Check 'the executor saw all four values' ($r.Record.values_match -eq $true)
Check 'no other line was loaded (not even the responder webhook)' ($r.Record.other_key_set -eq $false -and $r.Record.webhook_set -eq $false)
Check 'no rotation values when .env has none' ($r.Record.rotation_set -eq $false)
Check 'separate venv under the data dir' ($r.Record.uv_env -eq (Join-Path (Join-Path $r.Dir 'data') 'venv'))
Check 'runs the executor daemon' ((@($r.Record.args) -join ' ') -match '^run --frozen --directory .+ python -m ops_agent\.actions --data-dir .+data --log-file .+actions\.log run --once$')

$quoted = @($synthetic.Keys | ForEach-Object { "  $_ = `"$($synthetic[$_])`"  " })
$r = Invoke-Case 'quoted values and spaces are trimmed' $quoted
Check 'exit 0' ($r.Code -eq 0)
Check 'the executor saw the unquoted values' ($r.Record.values_match -eq $true)

foreach ($name in $synthetic.Keys) {
    $missing = @((Good-Lines) | Where-Object { -not $_.StartsWith("$name=") })
    $r = Invoke-Case "refused: $name missing" $missing
    Check 'exit 2' ($r.Code -eq 2)
    Check 'the executor was not started' ($null -eq $r.Record)
    Check 'the name (not the value) is in the log' ($r.Log -match "ERROR $name must appear exactly once")
}
foreach ($case in @(
        @{ name = 'empty value'; lines = @((Good-Lines) | ForEach-Object { if ($_.StartsWith('SLACK_BOT_TOKEN=')) { 'SLACK_BOT_TOKEN=' } else { $_ } }) },
        @{ name = 'two lines'; lines = (Good-Lines) + @('SLACK_MEMBER_ID=UFAKE00002') },
        @{ name = 'no .env file'; lines = $null })) {
    $r = Invoke-Case "refused: $($case.name)" $case.lines
    Check 'exit 2' ($r.Code -eq 2)
    Check 'the executor was not started' ($null -eq $r.Record)
}

$r = Invoke-Case 'token rotation: the three rotation lines are passed too' ((Good-Lines) + (Rotation-Lines))
Check 'exit 0' ($r.Code -eq 0)
Check 'the executor saw the four values and the three rotation values' ($r.Record.values_match -eq $true -and $r.Record.rotation_match -eq $true)

foreach ($name in $rotation.Keys) {
    $partial = (Good-Lines) + @((Rotation-Lines) | Where-Object { -not $_.StartsWith("$name=") })
    $r = Invoke-Case "refused: rotation without $name" $partial
    Check 'exit 2' ($r.Code -eq 2)
    Check 'the executor was not started' ($null -eq $r.Record)
    Check 'the log names what is missing (not the values)' ($r.Log -match 'ERROR token rotation needs all of')
}

# 이전 실행기 끝내기: 명령줄에 모듈 이름과 같은 로그 경로가 든 가짜 프로세스를 띄워 둔다
$shell = (Get-Process -Id $PID).Path
function Start-FakeActions([string]$logPath) {
    $command = "Start-Sleep -Seconds 120 # ops_agent.actions --log-file $logPath"
    return Start-Process -FilePath $shell -ArgumentList @('-NoProfile', '-Command', "`"$command`"") -PassThru
}
Write-Host "== -Stop: ends a previous executor of the same data dir, leaves others alone"
$data = Join-Path $root 'stop/data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
$mine = Start-FakeActions (Join-Path $data 'actions.log')
$other = Start-FakeActions (Join-Path $root 'elsewhere/actions.log')
Start-Sleep -Seconds 2
& $wrapper -Stop -DataDir $data -UvPath $fakeUv 2>&1 | Out-Null
Check 'exit 0' ($LASTEXITCODE -eq 0)
Check 'the same data dir executor was stopped' ($mine.WaitForExit(20000))
Check 'an executor of another data dir keeps running' (-not $other.HasExited)
Stop-Process -Id $other.Id -Force -ErrorAction SilentlyContinue

Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
Clear-Names
Remove-Item Env:FAKE_RECORD -ErrorAction SilentlyContinue
if ($failed -gt 0) { Write-Output "FAILED: $failed check(s)"; exit 1 }
Write-Output "OK: run-actions tests passed"
exit 0
