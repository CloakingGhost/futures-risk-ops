#!/usr/bin/env bash
# F1 collector 반복 재시작 → 기대 알람 ReplayPodRestartingRepeatedly(⑦, 30분에 3번).
# collector 컨테이너의 PID 1(java)에 SIGTERM 을 보낸다. 파드를 지우지 않는다(지우면 재시작 수가 0 으로 돌아간다).
#   ./chaos/pod-kill.sh [--times 3] [--gap 120] [--dry-run]      되돌릴 것 없음(--revert 는 재시작 수만 보여 준다)
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
times=3 gap=120
set -- "${ARGS[@]+"${ARGS[@]}"}"
while [ $# -gt 0 ]; do
    case "$1" in
        --times) times=$2; shift 2 ;;
        --gap) gap=$2; shift 2 ;;
        *) die "usage: $0 [--times N] [--gap SECONDS] [--dry-run|--revert]" ;;
    esac
done
[[ "$times" =~ ^[1-5]$ && "$gap" =~ ^[0-9]+$ ]] || die "--times 1-5, --gap seconds"
require_replay_up
if [ "$REVERT" = 1 ]; then
    rkc get pods -l app.kubernetes.io/name=collector -o jsonpath='{range .items[*]}{.metadata.name} restarts={.status.containerStatuses[0].restartCount}{"\n"}{end}'
    exit 0
fi
require_market_closed
for ((i = 1; i <= times; i++)); do
    note inject "SIGTERM to collector PID 1 ($i/$times)"
    run rkc exec deploy/collector -- sh -c 'kill 1'
    if [ "$i" -lt "$times" ]; then pause "$gap"; fi
done
note done "expect ReplayPodRestartingRepeatedly"
