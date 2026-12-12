#!/usr/bin/env bash
# drill-alerts.sh 시험(가짜 kubectl, 합성값). 통과하면 0. deploy/monitoring/check.sh 가 부른다. Slack 에 아무것도 보내지 않는다.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="${DRILL_ALERTS:-$DIR/drill-alerts.sh}"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin"

cat > "$T/bin/kubectl" <<'FAKE'
#!/usr/bin/env bash
d="${FAKE_DIR:?}"
echo "$*" >> "$d/calls.log"
[ -z "${FAKE_DOWN:-}" ] || exit 1
case "$*" in
    *"/api/v1/query"*)
        if [ -n "${FAKE_MISSING:-}" ] && [[ "$*" == *"(${FAKE_MISSING})"* ]]; then
            echo '{"status":"success","data":{"resultType":"vector","result":[]}}'
        else
            echo '{"status":"success","data":{"resultType":"vector","result":[{"metric":{"job":"synthetic"},"value":[1,"1"]}]}}'
        fi ;;
    *"/api/v2/alerts?active"*) echo "[${FAKE_ACTIVE:+{\"labels\":{\"alertname\":\"$FAKE_ACTIVE\"\}\}}]" ;;
    *"create --raw"*) echo "fake kubectl: 415 UnsupportedMediaType" >&2; exit 1 ;;
    *"exec -i alertmanager-"*" -c alertmanager -- sh -s") cat > "$d/body.json"; [ -z "${FAKE_REJECT:-}" ] || exit 1 ;;
    *"/metrics")
        n=100; f=0
        if [ -e "$d/body.json" ]; then
            echo x >> "$d/polls"
            p="$(wc -l < "$d/polls")"
            final="${FAKE_FINAL:-16}"
            n=$((100 + final / 2)); [ "$p" -lt 2 ] || n=$((100 + final))
            f="${FAKE_FAILED:-0}"
        fi
        echo "alertmanager_notifications_total{integration=\"slack\"} $n"
        echo "alertmanager_notifications_total{integration=\"email\"} 77"
        echo "alertmanager_notifications_failed_total{integration=\"slack\",reason=\"other\"} $f" ;;
esac
FAKE
chmod +x "$T/bin/kubectl"
export PATH="$T/bin:$PATH" DRILL_POLL_SECONDS=0 DRILL_MAX_POLLS=4

FAILED=0
CASE=0
check() { local m="$1"; shift; if "$@"; then echo "  ok: $m"; else echo "  FAIL: $m" >&2; sed 's/^/      | /' "$OUT" >&2; FAILED=$((FAILED + 1)); fi; }
new_case() {
    CASE=$((CASE + 1))
    echo "== case $CASE: $1"
    export FAKE_DIR="$T/c$CASE"
    mkdir -p "$FAKE_DIR"
    OUT="$FAKE_DIR/out.txt"
    unset FAKE_DOWN FAKE_MISSING FAKE_ACTIVE FAKE_REJECT FAKE_FINAL FAKE_FAILED
}
run() { RC=0; bash "$SCRIPT" "$@" > "$OUT" 2>&1 || RC=$?; }
is() { [ "$1" = "$2" ]; }
not_sent() { [ ! -e "$FAKE_DIR/body.json" ]; }

new_case "without --send nothing is sent"
run
check "exit 0" is "$RC" 0
check "nothing sent" not_sent
check "metrics were checked" grep -q 'OK      collector_market_session_open (synthetic)' "$OUT"
check "metric of every area is checked" test "$(grep -cE 'OK      (collector_receive_to_commit_seconds_bucket|node_filesystem_size_bytes|hikaricp_connections_max|kube_pod_container_status_restarts_total|collector_daily_close_last_success_timestamp_seconds|collector_ws_reconnects_total|collector_missing_volume_total) ' "$OUT")" = 7

new_case "--send: the 8 rule names, job=drill, [시험] in the summary, an end time; +16 passes"
run --send
check "exit 0" is "$RC" 0
for name in CollectorNoTradeInSession CollectorIngestLatencyP95High CollectorReconnectsFrequent CollectorMissingVolume \
    CollectorDailyCloseStale NodeDiskUsageHigh DbConnectionsHigh PodRestartingRepeatedly; do
    check "$name" grep -qE "alert add alertname=$name job=drill severity=(critical|warning) --start=[0-9T:-]+Z --end=[0-9T:-]+Z --annotation='summary=.\[시험\] $name.'" "$FAKE_DIR/body.json"
done
check "the script that runs in the pod is valid sh" sh -n "$FAKE_DIR/body.json"
check "exactly 8" is "$(grep -o alertname= "$FAKE_DIR/body.json" | wc -l | tr -d ' ')" 8
check "8 end times" is "$(grep -oE -- '--end=[0-9T:-]+Z' "$FAKE_DIR/body.json" | wc -l | tr -d ' ')" 8
check "8 start times (else Alertmanager sets startsAt=endsAt)" is "$(grep -oE -- '--start=[0-9T:-]+Z' "$FAKE_DIR/body.json" | wc -l | tr -d ' ')" 8
check "start is before end" awk '/alert add/ {s = ""; e = ""; for (i = 1; i <= NF; i++) { if ($i ~ /^--start=/) s = substr($i, 9); if ($i ~ /^--end=/) e = substr($i, 7) } if (s == "" || !(s < e)) bad = 1} END {exit bad}' "$FAKE_DIR/body.json"
check "two critical rules" is "$(grep -o 'severity=critical' "$FAKE_DIR/body.json" | wc -l | tr -d ' ')" 2
check "email counter is ignored" grep -q 'sent +16, failed +0' "$OUT"

new_case "only some notifications -> fails"
export FAKE_FINAL=15
run --send
check "exit 1" is "$RC" 1
check "says how many" grep -q 'got +15' "$OUT"

new_case "more than 16 (another alert got in) -> fails"
export FAKE_FINAL=17
run --send
check "exit 1" is "$RC" 1

new_case "a failed delivery -> fails"
export FAKE_FAILED=1
run --send
check "exit 1" is "$RC" 1
check "says so" grep -q 'Slack delivery failed' "$OUT"

new_case "a metric is missing -> fails before sending"
export FAKE_MISSING=hikaricp_connections_max
run --send
check "exit 1" is "$RC" 1
check "named" grep -q 'MISSING hikaricp_connections_max' "$OUT"
check "nothing sent" not_sent

new_case "a real alert is firing -> nothing is sent"
export FAKE_ACTIVE=CollectorMissingVolume
run --send
check "exit 1" is "$RC" 1
check "nothing sent" not_sent

new_case "--only: just that one alert, +2 passes"
export FAKE_FINAL=2
run --send --only DbConnectionsHigh
check "exit 0" is "$RC" 0
check "only that name" is "$(grep -o alertname= "$FAKE_DIR/body.json" | wc -l | tr -d ' ')" 1
check "it is the named one" grep -qE "alert add alertname=DbConnectionsHigh job=drill severity=warning " "$FAKE_DIR/body.json"
check "says +2" grep -q 'OK: +2 sent, 0 failed' "$OUT"

new_case "--only: +16 is too many for one alert -> fails"
export FAKE_FINAL=16
run --send --only PodRestartingRepeatedly
check "exit 1" is "$RC" 1
check "expects +2" grep -q 'expected +2 notifications' "$OUT"

new_case "--only: unknown or odd names are refused before anything is sent"
for bad in Watchdog "Db;rm" ""; do
    run --send --only "$bad"
    check "refused: '$bad'" is "$RC" 1
    check "nothing sent: '$bad'" not_sent
done
run --send --only
check "missing value: exit 1" is "$RC" 1

new_case "--only: another rule is really firing -> nothing is sent"
export FAKE_ACTIVE=CollectorMissingVolume
run --send --only DbConnectionsHigh
check "exit 1" is "$RC" 1
check "nothing sent" not_sent

new_case "cluster down, rejected alerts, unknown option -> fails"
export FAKE_DOWN=1
run --send
check "down: exit 1" is "$RC" 1
unset FAKE_DOWN
export FAKE_REJECT=1
run --send
check "rejected: exit 1" is "$RC" 1
run --bogus
check "unknown option: exit 1" is "$RC" 1

echo
[ "$FAILED" = 0 ] || { echo "FAILED: $FAILED check(s)" >&2; exit 1; }
echo "OK: drill-alerts tests passed ($CASE cases)"
