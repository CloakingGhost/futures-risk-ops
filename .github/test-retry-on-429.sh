#!/usr/bin/env bash
# .github/retry-on-429.sh 시험. 가짜 명령으로 429 만 다시 시도하고, 시험 실패·다른 실패는 다시 시도하지 않는지 본다.
# 네트워크·Gradle 을 쓰지 않는다. 출력은 합성값이다.
#
#   bash .github/test-retry-on-429.sh
set -euo pipefail

cd "$(dirname "$0")"
RETRY="$(pwd)/retry-on-429.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# 가짜 명령: 부를 때마다 $tmp/calls 에 한 줄 더하고, $tmp/script 의 n번째 줄(결과)대로 행동한다
cat > "$tmp/gradlew" <<'EOF'
#!/usr/bin/env bash
dir="$(dirname "$0")"
echo x >> "$dir/calls"
n="$(wc -l < "$dir/calls" | tr -d ' ')"
what="$(sed -n "${n}p" "$dir/script")"
case "$what" in
    ok)       echo "BUILD SUCCESSFUL"; exit 0 ;;
    429)      echo "> Could not GET 'https://repo.example.invalid/x.pom'. Received status code 429 from server: Too Many Requests"; exit 1 ;;
    429+test) echo "Received status code 429 from server"; echo "5 tests completed, 1 failed"; exit 1 ;;
    testfail) echo "There were failing tests."; exit 1 ;;
    *)        echo "compile error"; exit 1 ;;
esac
EOF
chmod +x "$tmp/gradlew"

check() {   # check <이름> <기대 종료 코드> <기대 호출 수> <결과...>
    local name="$1" want_rc="$2" want_calls="$3"; shift 3
    : > "$tmp/calls"
    printf '%s\n' "$@" > "$tmp/script"
    set +e
    MAX_ATTEMPTS=3 RETRY_DELAY=0 bash "$RETRY" "$tmp/gradlew" test >/dev/null 2>&1
    rc=$?
    set -e
    calls="$(wc -l < "$tmp/calls" | tr -d ' ')"
    if [ "$rc" != "$want_rc" ] || [ "$calls" != "$want_calls" ]; then
        echo "FAIL: $name: exit $rc (want $want_rc), calls $calls (want $want_calls)" >&2
        exit 1
    fi
    echo "ok: $name"
}

check "success first time"            0 1 ok
check "429 then success"              0 2 429 ok
check "429 twice then success"        0 3 429 429 ok
check "429 until the limit"           1 3 429 429 429
check "test failure is not retried"   1 1 testfail ok
check "429 with a failed test"        1 1 429+test ok
check "other failure is not retried"  1 1 other ok

set +e; bash "$RETRY" >/dev/null 2>&1; rc=$?; set -e
[ "$rc" = 2 ] || { echo "FAIL: no command should exit 2, got $rc" >&2; exit 1; }
echo "ok: no command is a usage error"

echo "OK: retry-on-429.sh tests passed"
