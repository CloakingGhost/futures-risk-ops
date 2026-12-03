#!/usr/bin/env bash
# CI 에서 ./gradlew 를 부른다. Maven Central 이 러너 IP 에 429(Too Many Requests)를 돌려줘 의존성을 못 받은 경우에만
# 다시 시도한다(2026-12-03 PR #28 에서 두 번 났다). 시험이 하나라도 실패했으면 다시 시도하지 않는다:
# 간헐 실패 시험을 재시도로 가리지 않는다(절대 규칙 4).
#
#   bash .github/gradle-retry.sh test
#   MAX_ATTEMPTS=3 RETRY_DELAY=60 bash .github/gradle-retry.sh :collector:test --tests '...'
#   GRADLEW=<가짜 gradlew> bash .github/gradle-retry.sh ...   # 시험용(.github/test-gradle-retry.sh)
set -uo pipefail

GRADLEW="${GRADLEW:-./gradlew}"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-3}"
RETRY_DELAY="${RETRY_DELAY:-60}"   # 초. 시도마다 배로 늘린다
log="$(mktemp)"
trap 'rm -f "$log"' EXIT

attempt=1
while :; do
    "$GRADLEW" "$@" 2>&1 | tee "$log"
    rc="${PIPESTATUS[0]}"
    [ "$rc" = 0 ] && exit 0
    if ! grep -q 'Received status code 429' "$log"; then
        exit "$rc"   # 429 가 아닌 실패(컴파일·시험 실패 등)는 그대로 실패
    fi
    if grep -qE 'There were failing tests|tests completed, [0-9]+ failed' "$log"; then
        echo "gradle-retry: tests failed in this attempt; not retrying" >&2
        exit "$rc"
    fi
    if [ "$attempt" -ge "$MAX_ATTEMPTS" ]; then
        echo "gradle-retry: still rate limited (HTTP 429) after $attempt attempts" >&2
        exit "$rc"
    fi
    wait_s=$((RETRY_DELAY * (1 << (attempt - 1))))
    echo "gradle-retry: dependency download rate limited (HTTP 429), retrying in ${wait_s}s (attempt $((attempt + 1))/$MAX_ATTEMPTS)" >&2
    sleep "$wait_s"
    attempt=$((attempt + 1))
done
