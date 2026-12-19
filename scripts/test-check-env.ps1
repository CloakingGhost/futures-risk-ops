# check-env.ps1 시험. 실제 도구를 부르지 않고 합성 버전 출력(CHECK_ENV_FAKE_DIR)을 쓴다. 윈도우·리눅스 pwsh.
#
#   pwsh ./scripts/test-check-env.ps1
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'check-env.ps1'
$dir = Join-Path ([IO.Path]::GetTempPath()) ("check-env-" + [guid]::NewGuid().ToString('N'))
$shell = (Get-Process -Id $PID).Path
$env:JAVA_HOME = ''

function Set-Good {
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
    New-Item -ItemType Directory $dir | Out-Null
    $files = @{
        'javac' = 'javac 17.0.9'; 'git' = 'git version 2.46.2'; 'docker' = '28.3.2'; 'docker-daemon' = '28.3.2'
        'docker-compose' = '2.38.2-desktop.1'; 'bash' = 'GNU bash, version 5.2.37(1)-release'
        'kubectl' = 'Client Version: v1.32.5'; 'helm' = 'v4.3.2+g8346aaa'; 'k3d' = 'k3d version v5.9.0'
    }
    foreach ($name in $files.Keys) { Set-Content (Join-Path $dir "$name.txt") $files[$name] }
}

function Assert-Run([string]$Name, [int]$Want, [string]$Pattern, [string[]]$More = @()) {
    $env:CHECK_ENV_FAKE_DIR = $dir
    $out = & $shell -NoProfile -ExecutionPolicy Bypass -File $script @More 2>&1 | Out-String
    $code = $LASTEXITCODE
    $env:CHECK_ENV_FAKE_DIR = $null
    if ($code -ne $Want) { Write-Host "FAIL: ${Name}: exit $code, want $Want`n$out"; exit 1 }
    if ($out -notmatch "(?m)$Pattern") { Write-Host "FAIL: ${Name}: no line matching '$Pattern'`n$out"; exit 1 }
    Write-Host "ok: $Name"
}

try {
    Set-Good; Assert-Run 'stage 1 all good' 0 '^OK +javac +17\.0\.9'
    Set-Good; Assert-Run 'stage 2 all good' 0 '^OK +k3d +5\.9\.0' @('-Stage', '2')
    Set-Good; Remove-Item (Join-Path $dir 'kubectl.txt'); Assert-Run 'stage 2 reports missing kubectl' 1 '^MISSING +kubectl' @('-Stage', '2')
    Set-Good; Set-Content (Join-Path $dir 'javac.txt') 'javac 25'; Assert-Run 'JDK 25 cannot run this Gradle' 1 '^FAIL +javac +25 '
    Set-Good; Set-Content (Join-Path $dir 'javac.txt') 'javac 1.8.0_392'; Assert-Run 'JDK 8 is too old' 1 '^FAIL +javac +1\.8\.0'
    Set-Good; Set-Content (Join-Path $dir 'docker-compose.txt') '2.1.0'; Assert-Run 'compose without --wait' 1 '^FAIL +docker-compose +2\.1\.0'
    Set-Good; Set-Content (Join-Path $dir 'docker.txt') '24.0.7'; Assert-Run 'older docker warns only' 0 '^WARN +docker +24\.0\.7'
    Set-Good; Set-Content (Join-Path $dir 'kubectl.txt') 'Client Version: v1.34.0'; Assert-Run 'kubectl too new' 1 '^FAIL +kubectl +1\.34\.0' @('-Stage', '2')
    Write-Host 'all check-env.ps1 tests passed'
}
finally {
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
}
exit 0
