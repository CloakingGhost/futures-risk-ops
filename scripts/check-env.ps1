# 설치 점검(Windows PowerShell 5.1 이상, pwsh): check-env.sh 와 같은 기준. 아무것도 설치하거나 바꾸지 않는다.
#
#   .\scripts\check-env.ps1             1단계: 빠른 시작(.\gradlew test + compose)
#   .\scripts\check-env.ps1 -Stage 2    위에 더해 2단계: k3d + Helm
#
# 결과: OK / WARN / FAIL / MISSING. FAIL·MISSING 이 있으면 종료 1. 기준과 근거는 docs/install-test.md.
# 시험용: 환경변수 CHECK_ENV_FAKE_DIR 가 있으면 명령을 실행하지 않고 그 폴더의 <도구>.txt 를 명령 출력으로 읽는다.
param([ValidateSet(1, 2)][int]$Stage = 1)

$script:bad = $false

function Invoke-Tool([string]$Name, [string]$Command, [string[]]$Arguments) {
    if ($env:CHECK_ENV_FAKE_DIR) {
        $file = Join-Path $env:CHECK_ENV_FAKE_DIR "$Name.txt"
        if (-not (Test-Path $file)) { return $null }
        return (Get-Content $file -Raw)
    }
    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) { return $null }
    try { $out = & $Command @Arguments 2>&1 | Out-String } catch { return $null }
    if ($LASTEXITCODE -ne 0) { return $null }
    return $out
}

# 점이 있는 것(1.2.3)을 먼저 본다: 'k3d version v5.9.0' 의 3 을 버전으로 읽지 않게
function Get-FirstVersion([string]$Text) {
    $m = [regex]::Match($Text, '\d+(\.\d+)+')
    if (-not $m.Success) { $m = [regex]::Match($Text, '\d+') }
    if ($m.Success) { return $m.Value }
    return $null
}

# a < b (점으로 나눈 숫자 비교)
function Test-Older([string]$A, [string]$B) {
    $x = $A.Split('.'); $y = $B.Split('.')
    for ($i = 0; $i -lt [Math]::Max($x.Count, $y.Count); $i++) {
        $p = 0; $q = 0
        if ($i -lt $x.Count) { $p = [int]$x[$i] }
        if ($i -lt $y.Count) { $q = [int]$y[$i] }
        if ($p -lt $q) { return $true }
        if ($p -gt $q) { return $false }
    }
    return $false
}

function Write-Row([string]$Status, [string]$Tool, [string]$Version, [string]$Note) {
    '{0,-8} {1,-15} {2,-12} {3}' -f $Status, $Tool, $Version, $Note
}

function Test-Tool([string]$Name, [string]$Min, [string]$Tested, [int]$MaxMajor, [string]$Command, [string[]]$Arguments) {
    $out = Invoke-Tool $Name $Command $Arguments
    if ($null -eq $out) {
        $script:bad = $true
        return (Write-Row 'MISSING' $Name '-' "not found or command failed: $Command $($Arguments -join ' ')")
    }
    $ver = Get-FirstVersion $out
    if (-not $ver) { return (Write-Row 'WARN' $Name '?' 'could not read a version') }
    $status = 'OK'; $note = ''
    if ($Min -and (Test-Older $ver $Min)) { $status = 'FAIL'; $note = "needs $Min or newer" }
    elseif ($MaxMajor -and ([int]$ver.Split('.')[0] -gt $MaxMajor)) { $status = 'FAIL'; $note = "major version must be $MaxMajor or older" }
    elseif ($Tested -and (Test-Older $ver $Tested)) { $status = 'WARN'; $note = "older than the version this repo was checked with ($Tested)" }
    if ($status -eq 'FAIL') { $script:bad = $true }
    return (Write-Row $status $Name $ver $note)
}

Write-Row 'STATUS' 'TOOL' 'VERSION' 'NOTE'

# Gradle 은 JAVA_HOME 이 있으면 그 JDK 를 쓴다
$javac = 'javac'
if ($env:JAVA_HOME) { $javac = Join-Path $env:JAVA_HOME 'bin/javac' }
Test-Tool 'javac' '17' '' 24 $javac @('-version')
Test-Tool 'git' '' '' 0 'git' @('--version')
Test-Tool 'docker' '' '28.3.2' 0 'docker' @('version', '--format', '{{.Client.Version}}')
Test-Tool 'docker-daemon' '' '' 0 'docker' @('info', '--format', '{{.ServerVersion}}')
Test-Tool 'docker-compose' '2.1.1' '' 0 'docker' @('compose', 'version', '--short')
# 빠른 시작의 명령은 Bash 용이다. Git Bash 에는 openssl·curl 이 함께 들어 있다
Test-Tool 'bash' '' '' 0 'bash' @('--version')

if ($Stage -eq 2) {
    Test-Tool 'kubectl' '1.31' '' 0 'kubectl' @('version', '--client')
    # kubectl 은 서버(k3s 1.32)와 마이너 1 차이까지만 지원한다
    $out = Invoke-Tool 'kubectl' 'kubectl' @('version', '--client')
    if ($out) {
        $ver = Get-FirstVersion $out
        if ($ver -and -not (Test-Older $ver '1.34')) {
            $script:bad = $true
            Write-Row 'FAIL' 'kubectl' $ver 'cluster is 1.32: use 1.31 - 1.33'
        }
    }
    Test-Tool 'helm' '3.0' '4.3.2' 0 'helm' @('version', '--short')
    Test-Tool 'k3d' '' '5.9.0' 0 'k3d' @('version')
}

if ($script:bad) { exit 1 }
exit 0
