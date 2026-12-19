#!/usr/bin/env bash
# check-env.sh 시험. 실제 도구를 부르지 않고 합성 버전 출력(CHECK_ENV_FAKE_DIR)을 쓴다.
#
#   bash scripts/test-check-env.sh
set -euo pipefail
cd "$(dirname "$0")"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
unset JAVA_HOME

fail() { echo "FAIL: $*" >&2; exit 1; }

# 모두 맞는 상태의 합성 출력
good() {
    rm -rf "$tmp/f"
    mkdir -p "$tmp/f"
    echo 'javac 17.0.9' > "$tmp/f/javac.txt"
    echo 'git version 2.46.2' > "$tmp/f/git.txt"
    echo '28.3.2' > "$tmp/f/docker.txt"
    echo '28.3.2' > "$tmp/f/docker-daemon.txt"
    echo '2.38.2-desktop.1' > "$tmp/f/docker-compose.txt"
    echo 'OpenSSL 3.0.13 30 Jan 2024' > "$tmp/f/openssl.txt"
    echo 'curl 8.5.0 (x86_64)' > "$tmp/f/curl.txt"
    echo 'Client Version: v1.32.5' > "$tmp/f/kubectl.txt"
    echo 'v4.3.2+g8346aaa' > "$tmp/f/helm.txt"
    printf 'k3d version v5.9.0\nk3s version v1.35.5-k3s1 (default)\n' > "$tmp/f/k3d.txt"
}

# expect <이름> <종료코드> <출력에 있어야 할 정규식> [인자...]
expect() {
    local name="$1" want="$2" pattern="$3" out rc=0
    shift 3
    out="$(CHECK_ENV_FAKE_DIR="$tmp/f" bash ./check-env.sh "$@" 2>&1)" || rc=$?
    [ "$rc" = "$want" ] || fail "$name: exit $rc, want $want"$'\n'"$out"
    printf '%s\n' "$out" | grep -qE "$pattern" || fail "$name: no line matching '$pattern'"$'\n'"$out"
    echo "ok: $name"
}

good; expect "stage 1 all good" 0 '^OK +javac +17\.0\.9'
good; expect "stage 2 all good" 0 '^OK +k3d +5\.9\.0' --stage 2
good; expect "stage 1 skips k8s tools" 0 '^OK +curl'
good; rm "$tmp/f/kubectl.txt"; expect "stage 1 ignores missing kubectl" 0 '^OK +javac'
good; rm "$tmp/f/kubectl.txt"; expect "stage 2 reports missing kubectl" 1 '^MISSING +kubectl' --stage 2
good; rm "$tmp/f/docker-daemon.txt"; expect "docker not running" 1 '^MISSING +docker-daemon'
good; echo 'javac 1.8.0_392' > "$tmp/f/javac.txt"; expect "JDK 8 is too old" 1 '^FAIL +javac +1\.8\.0'
good; echo 'javac 25' > "$tmp/f/javac.txt"; expect "JDK 25 cannot run this Gradle" 1 '^FAIL +javac +25 '
good; echo 'javac 24.0.1' > "$tmp/f/javac.txt"; expect "JDK 24 is allowed" 0 '^OK +javac +24\.0\.1'
good; echo '2.1.0' > "$tmp/f/docker-compose.txt"; expect "compose without --wait" 1 '^FAIL +docker-compose +2\.1\.0'
good; echo 'v2.1.1' > "$tmp/f/docker-compose.txt"; expect "compose 2.1.1" 0 '^OK +docker-compose +2\.1\.1'
good; echo '24.0.7' > "$tmp/f/docker.txt"; expect "older docker warns only" 0 '^WARN +docker +24\.0\.7'
good; echo 'Client Version: v1.30.1' > "$tmp/f/kubectl.txt"; expect "kubectl too old" 1 '^FAIL +kubectl +1\.30\.1' --stage 2
good; echo 'Client Version: v1.34.0' > "$tmp/f/kubectl.txt"; expect "kubectl too new" 1 '^FAIL +kubectl +1\.34\.0' --stage 2
good; echo 'v3.16.1+g5a5449d' > "$tmp/f/helm.txt"; expect "helm 3 warns only" 0 '^WARN +helm +3\.16\.1' --stage 2
good; expect "bad stage" 2 'usage' --stage 3
echo "all check-env.sh tests passed"
