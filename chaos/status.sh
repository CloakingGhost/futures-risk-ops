#!/usr/bin/env bash
# 지금 주입된 장애와 Replay* 알람을 한 번 보여 준다(읽기만, 반복하지 않는다. 감시 루프를 두지 않는다).
#   ./chaos/status.sh
set -euo pipefail
. "$(dirname "$0")/lib.sh"
ckc get namespace "$REPLAY_NS" >/dev/null 2>&1 || { echo "namespace $REPLAY_NS is not up"; exit 0; }
echo "== chaos pods"
rkc get pods -l margin-watch/chaos --no-headers 2>/dev/null || true
echo "== toxics"
for p in ws pg; do
    printf '%s: ' "$p"
    MSYS_NO_PATHCONV=1 rkc exec deploy/toxiproxy -- /toxiproxy-cli inspect "$p" 2>/dev/null | tr -d '\r' | grep -E 'chaos-|None' | tr '\n' ' ' || true
    echo
done
echo "== replayer"
rkc exec deploy/replayer -- bash -c "exec 3<>/dev/tcp/127.0.0.1/18090; printf 'GET /replay HTTP/1.0\r\n\r\n' >&3; tail -n 1 <&3" 2>/dev/null || echo "(no control)"
echo
echo "== collector restarts"
rkc get pods -l app.kubernetes.io/name=collector -o jsonpath='{range .items[*]}{.metadata.name} restarts={.status.containerStatuses[0].restartCount}{"\n"}{end}'
echo "== firing Replay* alerts"
q='ALERTS%7Balertstate%3D%22firing%22%2Calertname%3D~%22Replay.%2A%22%7D'
ckc get --raw "$PROM/api/v1/query?query=$q" | grep -o '"alertname":"[^"]*"' | sort -u || echo "(none)"
echo "== chaos log (last 8)"
tail -n 8 "$STATE_DIR/chaos-log.tsv" 2>/dev/null || echo "(empty)"
