#!/usr/bin/env bash
# CI 에서 명령 하나(./gradlew, docker build 등)를 부른다. Maven Central 이 러너 IP 에 429(Too Many Requests)를 돌려줘
# 의존성을 못 받은 경우에만 다시 시도한다(2026-12-03 PR #28 에서 gradle 잡과 이미지 빌드 안의 Gradle 이 여러 번 맞았다).
# 시험이 하나라도 실패했으면 다시 시도하지 않는다: 간헐 실패 시험을 재시도로 가리지 않는다(절대 규칙 4).
#
#   bash .github/retry-on-429.sh ./gradlew test
#   bash .github/retry-on-429.sh docker build -f collector/Dockerfile -t x .
#   MAX_ATTEMPTS=3 RETRY_DELAY=60 bash .github/retry-on-429.sh <명령...>
# 시험은 .github/test-retry-on-429.sh(가짜 명령).
set -uo pipefail

[ "$#" -gt 0 ] || { echo "usage: retry-on-429.sh <command> [args...]" >&2; exit 2; }
MAX_ATTEMPTS="${MAX_ATTEMPTS:-3}"
RETRY_DELAY="${RETRY_DELAY:-60}"   # 초. 시도마다 배로 늘린다
log="$(mktemp)"
trap 'rm -f "$log"' EXIT

attempt=1
while :; do
    "$@" 2>&1 | tee "$log"
    rc="${PIPESTATUS[0]}"
    [ "$rc" = 0 ] && exit 0
    if ! grep -q 'Received status code 429' "$log"; then
        exit "$rc"   # 429 가 아닌 실패(컴파일·시험 실패 등)는 그대로 실패
    fi
    if grep -qE 'There were failing tests|tests completed, [0-9]+ failed' "$log"; then
        echo "retry-on-429: tests failed in this attempt; not retrying" >&2
        exit "$rc"
    fi
    if [ "$attempt" -ge "$MAX_ATTEMPTS" ]; then
        echo "retry-on-429: still rate limited (HTTP 429) after $attempt attempts" >&2
        exit "$rc"
    fi
    wait_s=$((RETRY_DELAY * (1 << (attempt - 1))))
    echo "retry-on-429: dependency download rate limited (HTTP 429), retrying in ${wait_s}s (attempt $((attempt + 1))/$MAX_ATTEMPTS)" >&2
    sleep "$wait_s"
    attempt=$((attempt + 1))
done
