#!/usr/bin/env bash
# 설치 점검: 필요한 도구가 있는지, 버전이 맞는지 본다. 아무것도 설치하거나 바꾸지 않는다. Linux·macOS·Git Bash 용
# (Windows PowerShell 은 check-env.ps1, 같은 기준).
#
#   ./scripts/check-env.sh             1단계: 빠른 시작(./gradlew test + compose)
#   ./scripts/check-env.sh --stage 2   위에 더해 2단계: k3d + Helm
#
# 결과: OK / WARN(확인한 버전보다 낮음, 안 될 수 있다) / FAIL(안 되는 것을 아는 버전) / MISSING. FAIL·MISSING 이 있으면 종료 1.
# 기준과 근거는 docs/install-test.md.
# 시험용: CHECK_ENV_FAKE_DIR 가 있으면 명령을 실행하지 않고 그 폴더의 <도구>.txt 를 명령 출력으로 읽는다(없으면 설치 안 됨).
set -u

stage=1
case "${1:-}" in
    "") ;;
    --stage) stage="${2:-}" ;;
    *) echo "usage: $0 [--stage 1|2]" >&2; exit 2 ;;
esac
case "$stage" in 1 | 2) ;; *) echo "usage: $0 [--stage 1|2]" >&2; exit 2 ;; esac

bad=0

# run <도구 이름> <명령...> : 명령 출력(표준 출력+오류). 없거나 실패하면 1
run() {
    local tool="$1"
    shift
    if [ -n "${CHECK_ENV_FAKE_DIR:-}" ]; then
        [ -f "$CHECK_ENV_FAKE_DIR/$tool.txt" ] || return 1
        cat "$CHECK_ENV_FAKE_DIR/$tool.txt"
        return 0
    fi
    command -v "$1" >/dev/null 2>&1 || return 1
    "$@" 2>&1
}

# 출력에서 처음 나오는 버전. 점이 있는 것(1.2.3)을 먼저 본다: 'k3d version v5.9.0' 의 3 을 버전으로 읽지 않게
first_version() {
    local v
    v="$(printf '%s\n' "$1" | grep -oE '[0-9]+(\.[0-9]+)+' | head -n 1)"
    [ -n "$v" ] || v="$(printf '%s\n' "$1" | grep -oE '[0-9]+' | head -n 1)"
    printf '%s' "$v"
}

# lt a b : a < b 이면 참 (점으로 나눈 숫자 비교)
lt() {
    awk -v a="$1" -v b="$2" 'BEGIN {
        n = split(a, x, "."); m = split(b, y, "."); k = n > m ? n : m
        for (i = 1; i <= k; i++) { if (x[i] + 0 < y[i] + 0) exit 0; if (x[i] + 0 > y[i] + 0) exit 1 }
        exit 1 }'
}

line() { printf '%-8s %-15s %-12s %s\n' "$1" "$2" "$3" "$4"; }

# check <이름> <최소|-> <확인한 버전|-> <넘으면 안 되는 major|-> <명령...>
check() {
    local name="$1" min="$2" tested="$3" max="$4" out ver status note=""
    shift 4
    if ! out="$(run "$name" "$@")"; then
        line MISSING "$name" - "not found or command failed: $*"
        bad=1
        return
    fi
    ver="$(first_version "$out")"
    if [ -z "$ver" ]; then
        line WARN "$name" "?" "could not read a version"
        return
    fi
    status=OK
    if [ "$min" != - ] && lt "$ver" "$min"; then
        status=FAIL note="needs $min or newer"
    elif [ "$max" != - ] && [ "${ver%%.*}" -gt "$max" ]; then
        status=FAIL note="major version must be $max or older"
    elif [ "$tested" != - ] && lt "$ver" "$tested"; then
        status=WARN note="older than the version this repo was checked with ($tested)"
    fi
    [ "$status" = FAIL ] && bad=1
    line "$status" "$name" "$ver" "$note"
}

line STATUS TOOL VERSION NOTE

# Gradle 은 JAVA_HOME 이 있으면 그 JDK 를 쓴다
javac_cmd=javac
[ -n "${JAVA_HOME:-}" ] && javac_cmd="$JAVA_HOME/bin/javac"
check javac 17 - 24 "$javac_cmd" -version
check git - - - git --version
check docker - 28.3.2 - docker version --format '{{.Client.Version}}'
check docker-daemon - - - docker info --format '{{.ServerVersion}}'
check docker-compose 2.1.1 - - docker compose version --short
check openssl - - - openssl version
check curl - - - curl --version

if [ "$stage" = 2 ]; then
    check kubectl 1.31 - - kubectl version --client
    # kubectl 은 서버(k3s 1.32)와 마이너 1 차이까지만 지원한다
    if out="$(run kubectl kubectl version --client)"; then
        ver="$(first_version "$out")"
        if [ -n "$ver" ] && ! lt "$ver" 1.34; then
            line FAIL kubectl "$ver" "cluster is 1.32: use 1.31 - 1.33"
            bad=1
        fi
    fi
    check helm 3.0 4.3.2 - helm version --short
    check k3d - 5.9.0 - k3d version
fi

exit "$bad"
