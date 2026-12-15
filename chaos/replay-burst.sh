#!/usr/bin/env bash
# F6 체결 폭주 → 기대 알람 ReplayCollectorIngestLatencyP95High(②). 리플레이어 배속을 올린다(사다리: 10 → 50 → 1000=최대).
# 안 울리면 그 배속과 지표를 기록하고 다음 단으로 올린다(chaos/README.md).
#   ./chaos/replay-burst.sh --speed 10|50|1000 [--dry-run]     ./chaos/replay-burst.sh --revert (배속 1)     ./chaos/replay-burst.sh --status
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
speed="" status=0
set -- "${ARGS[@]+"${ARGS[@]}"}"
while [ $# -gt 0 ]; do
    case "$1" in
        --speed) speed=${2:-}; shift 2 ;;
        --status) status=1; shift ;;
        *) die "usage: $0 --speed X | --status | --revert [--dry-run]" ;;
    esac
done
require_replay_up
if [ "$status" = 1 ]; then
    rkc exec deploy/replayer -- bash -c "exec 3<>/dev/tcp/127.0.0.1/18090; printf 'GET /replay HTTP/1.0\r\n\r\n' >&3; tail -n 1 <&3"
    echo
    exit 0
fi
if [ "$REVERT" = 1 ]; then
    pod_http deploy/replayer 18090 POST "/replay/speed?x=1"
    echo
    note revert "speed x1"
    exit 0
fi
[[ "$speed" =~ ^[0-9]{1,4}(\.[0-9]{1,3})?$ ]] || die "--speed must be a number (0.1-1000)"
require_market_closed
note inject "replay speed x$speed"
pod_http deploy/replayer 18090 POST "/replay/speed?x=$speed"
echo
note done "expect ReplayCollectorIngestLatencyP95High after ~5 min if the collector falls behind"
