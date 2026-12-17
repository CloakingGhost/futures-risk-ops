#!/usr/bin/env bash
# chaos/ 시험(가짜 kubectl, 고정 시각, 실제 세션 캘린더). 클러스터 없이 돈다. CI ops-agent 잡이 부른다(uv 필요).
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d "chaos/.test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
export FAKE_LOG="$tmp/log" KUBECTL="$PWD/deploy/replay/tests/fake-kubectl.sh" CHAOS_STATE_DIR="$tmp/state" CHAOS_SLEEP=0
chmod +x "$KUBECTL"
fail() { echo "FAIL: $*" >&2; exit 1; }
OPEN=2026-12-15T10:00:00     # 화요일 주간장
CLOSED=2026-12-15T16:30:00   # 화요일 주간장 마감 뒤, 야간장 전
INJECT=("pod-kill.sh --times 2 --gap 1" "db-exhaust.sh --minutes 2" "net-latency.sh --ms 800" "disk-fill.sh --gb 2" \
        "ws-kill.sh --times 2 --gap 1 --down 1" "replay-burst.sh --speed 10")
writes() { grep -E ' (apply|exec|delete|create|patch|scale|set|annotate|label) ' "$FAKE_LOG" || true; }

echo "== session_open.py follows the real calendar"
py() { uv run --frozen --quiet --project ops-agent python chaos/session_open.py "$@" >/dev/null 2>&1; }
check_open() { local rc=0; py --now "$1" || rc=$?; [ "$rc" = "$2" ] || fail "session_open $1: exit $rc, want $2"; }
check_open 2026-12-15T10:00:00 3   # 주간장
check_open 2026-12-15T08:30:00 3   # 20분 안에 열림
check_open 2026-12-15T16:30:00 0
check_open 2026-12-15T17:45:00 3   # 야간장 18:00 전 20분
check_open 2026-12-16T03:00:00 3   # 야간장(자정 넘김)
check_open 2026-12-19T12:00:00 0   # 토요일
check_open 2026-12-25T12:00:00 0   # 휴장일
check_open 2026-11-19T16:30:00 3   # 수능일 덮어쓰기(16:45 마감)
rc=0; uv run --frozen --quiet --project ops-agent python chaos/session_open.py --calendar "$tmp/none.yaml" >/dev/null 2>&1 || rc=$?
[ "$rc" = 4 ] || fail "unreadable calendar must exit 4, got $rc"

for s in "${INJECT[@]}"; do
    name=${s%% *}
    echo "== $name"
    # 다른 네임스페이스는 2
    : > "$FAKE_LOG"; rc=0
    CHAOS_NOW=$CLOSED bash chaos/$s --namespace margin-watch >/dev/null 2>&1 || rc=$?
    [ "$rc" = 2 ] || fail "$name --namespace margin-watch: exit $rc, want 2"
    rc=0; CHAOS_NAMESPACE=margin-watch CHAOS_NOW=$CLOSED bash chaos/$s >/dev/null 2>&1 || rc=$?
    [ "$rc" = 2 ] || fail "$name CHAOS_NAMESPACE=margin-watch: exit $rc, want 2"
    [ -z "$(writes)" ] || fail "$name wrote with a wrong namespace"
    # 장 열림은 3, 쓰기 없음
    : > "$FAKE_LOG"; rc=0
    CHAOS_NOW=$OPEN bash chaos/$s >/dev/null 2>&1 || rc=$?
    [ "$rc" = 3 ] || fail "$name in market hours: exit $rc, want 3"
    [ -z "$(writes)" ] || fail "$name wrote in market hours"
    # --dry-run 은 쓰기 0, 기록 파일도 안 씀
    : > "$FAKE_LOG"
    CHAOS_NOW=$CLOSED bash chaos/$s --dry-run > "$tmp/dry" 2>&1 || { cat "$tmp/dry"; fail "$name --dry-run failed"; }
    grep -q '^+ ' "$tmp/dry" || fail "$name --dry-run printed no commands"
    [ -z "$(writes)" ] || fail "$name --dry-run called kubectl to write: $(writes)"
    [ ! -e "$CHAOS_STATE_DIR/chaos-log.tsv" ] || fail "$name --dry-run wrote the chaos log"
    # 실제 실행(가짜): 쓰기는 모두 리플레이 네임스페이스
    : > "$FAKE_LOG"
    CHAOS_NOW=$CLOSED bash chaos/$s > "$tmp/run" 2>&1 </dev/null || { cat "$tmp/run"; fail "$name failed"; }
    [ -n "$(writes)" ] || fail "$name wrote nothing"
    if writes | grep -v -- '--context k3d-margin-watch -n margin-watch-replay '; then fail "$name wrote outside the replay namespace"; fi
    grep -q "${name%.sh}" "$CHAOS_STATE_DIR/chaos-log.tsv" || fail "$name did not log"
    # 되돌리기는 장중에도 된다
    : > "$FAKE_LOG"
    CHAOS_NOW=$OPEN bash chaos/$s --revert > "$tmp/rev" 2>&1 </dev/null || { cat "$tmp/rev"; fail "$name --revert failed"; }
    rm -f "$CHAOS_STATE_DIR/chaos-log.tsv"
done

echo "== specifics"
: > "$FAKE_LOG"; CHAOS_NOW=$CLOSED bash chaos/pod-kill.sh --times 3 --gap 1 >/dev/null 2>&1
[ "$(grep -c "exec deploy/collector -- sh -c kill 1" "$FAKE_LOG")" = 3 ] || fail "pod-kill must signal PID 1 three times"
grep -q 'delete pod' "$FAKE_LOG" && fail "pod-kill must not delete the pod"
: > "$FAKE_LOG"; CHAOS_NOW=$CLOSED bash chaos/ws-kill.sh --times 3 --gap 1 --down 1 >/dev/null 2>&1
[ "$(grep -c 'toxic add -t reset_peer --toxicName chaos-reset' "$FAKE_LOG")" = 3 ] || fail "ws-kill adds"
[ "$(grep -c 'toxic remove --toxicName chaos-reset ws' "$FAKE_LOG")" = 3 ] || fail "ws-kill must remove each toxic"
: > "$FAKE_LOG"; CHAOS_NOW=$CLOSED bash chaos/net-latency.sh --revert >/dev/null 2>&1
grep -q 'toxic remove --toxicName chaos-latency pg' "$FAKE_LOG" || fail "net-latency revert"
: > "$FAKE_LOG"; rc=0
FAKE_DISK=46000000000 CHAOS_NOW=$CLOSED bash chaos/disk-fill.sh --gb 2 >/dev/null 2>&1 || rc=$?
[ "$rc" = 5 ] || fail "disk-fill near the real alarm: exit $rc, want 5"
[ -z "$(writes)" ] || fail "disk-fill wrote near the real alarm"
bash chaos/disk-fill.sh --gb 3 >/dev/null 2>&1 && fail "disk-fill accepted 3GB"
bash chaos/replay-burst.sh --speed '1;rm' >/dev/null 2>&1 && fail "replay-burst accepted a bad speed"
bash chaos/db-exhaust.sh --minutes 60 >/dev/null 2>&1 && fail "db-exhaust accepted 60 minutes"
: > "$FAKE_LOG"; FAKE_NS_MISSING=1 CHAOS_NOW=$CLOSED bash chaos/net-latency.sh >/dev/null 2>&1 && fail "ran without the replay namespace"
[ -z "$(writes)" ] || fail "wrote without the replay namespace"

echo "== scripts call kubectl only through deploy/replay/lib.sh"
for f in chaos/*.sh; do
    case "$f" in */lib.sh|*/test-chaos.sh) continue ;; esac
    if grep -nE '(^|[;&|(]|\s)(kubectl|helm|"\$KUBECTL")\s' "$f" | grep -vE '^\s*[0-9]+:\s*#'; then fail "$f calls kubectl directly"; fi
    if grep -nE '\bckc\s+(apply|delete|exec|create|patch|scale|set)' "$f"; then fail "$f writes without the namespace guard"; fi
done

echo "OK: chaos"
