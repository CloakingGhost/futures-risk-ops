#!/usr/bin/env bash
# F5 웹소켓 반복 끊김 → 기대 알람 ReplayCollectorReconnectsFrequent(③, 10분에 3번)·ReplayCollectorMissingVolume(④).
# Toxiproxy 의 ws 프록시에 reset_peer 독을 잠깐 넣었다 뺀다(끊긴 동안 리플레이어는 계속 체결을 내보내 누적거래량에 빈칸이 생긴다).
#   ./chaos/ws-kill.sh [--times 4] [--gap 90] [--down 5] [--dry-run]      ./chaos/ws-kill.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
times=4 gap=90 down=5
set -- "${ARGS[@]+"${ARGS[@]}"}"
while [ $# -gt 0 ]; do
    case "$1" in
        --times) times=$2; shift 2 ;;
        --gap) gap=$2; shift 2 ;;
        --down) down=$2; shift 2 ;;
        *) die "usage: $0 [--times N] [--gap S] [--down S] [--dry-run|--revert]" ;;
    esac
done
[[ "$times" =~ ^[1-6]$ && "$gap" =~ ^[0-9]+$ && "$down" =~ ^[0-9]+$ ]] && [ "$down" -le 60 ] || die "--times 1-6, --gap seconds, --down 0-60"
require_replay_up
if [ "$REVERT" = 1 ]; then
    MSYS_NO_PATHCONV=1 run rkc exec deploy/toxiproxy -- /toxiproxy-cli toxic remove --toxicName chaos-reset ws || true
    note revert "reset toxic removed from ws"
    exit 0
fi
require_market_closed
for ((i = 1; i <= times; i++)); do
    note inject "ws reset for ${down}s ($i/$times)"
    toxi toxic add -t reset_peer --toxicName chaos-reset -a timeout=0 ws
    pause "$down"
    toxi toxic remove --toxicName chaos-reset ws
    if [ "$i" -lt "$times" ]; then pause "$gap"; fi
done
note done "expect ReplayCollectorReconnectsFrequent and ReplayCollectorMissingVolume"
