#!/usr/bin/env bash
# F3 collector ↔ postgres 지연 → 기대 알람 ReplayCollectorIngestLatencyP95High(②, p95 1초 초과 5분).
# Toxiproxy 의 pg 프록시에 latency 독(toxic)을 넣는다(응답마다 지연). 되돌리기 = 독 제거.
#   ./chaos/net-latency.sh [--ms 800] [--dry-run]      ./chaos/net-latency.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
ms=800
set -- "${ARGS[@]+"${ARGS[@]}"}"
while [ $# -gt 0 ]; do
    case "$1" in
        --ms) ms=$2; shift 2 ;;
        *) die "usage: $0 [--ms N] [--dry-run|--revert]" ;;
    esac
done
[[ "$ms" =~ ^[0-9]+$ ]] && [ "$ms" -ge 50 ] && [ "$ms" -le 5000 ] || die "--ms 50-5000"
require_replay_up
if [ "$REVERT" = 1 ]; then
    MSYS_NO_PATHCONV=1 run rkc exec deploy/toxiproxy -- /toxiproxy-cli toxic remove --toxicName chaos-latency pg || true
    note revert "latency toxic removed from pg"
    exit 0
fi
require_market_closed
note inject "pg proxy latency ${ms}ms"
toxi toxic add -t latency --toxicName chaos-latency -a "latency=$ms" pg
note done "expect ReplayCollectorIngestLatencyP95High after ~5-7 min; revert with --revert"
