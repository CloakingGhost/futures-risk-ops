#!/usr/bin/env bash
# E2 KIS 서버 접속 불가(오래) → 기대 알람 ReplayCollectorNoTradeInSession(①, 약 4분). 다시 붙은 뒤 ④ 가 올 수 있다.
# Toxiproxy ws 프록시(리플레이어→collector, 실제 세계의 회선·KIS 접속 역할)에 reset_peer 독을 넣고 둔다:
# 새 연결도 곧바로 끊겨 collector 는 재접속(지수 백오프)을 되풀이한다. F5(ws-kill, 5초씩 끊기)와 달리 되돌릴 때까지 계속이다.
# 셸을 붙잡지 않는다: 독을 넣고 끝난다. 되돌리기(--revert) = 독 제거.
#   ./chaos/ws-down.sh [--dry-run]      ./chaos/ws-down.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
[ ${#ARGS[@]} -eq 0 ] || die "usage: $0 [--dry-run|--revert]"
require_replay_up
if [ "$REVERT" = 1 ]; then
    toxi toxic remove --toxicName chaos-down ws || true
    note revert "reset toxic removed from ws"
    exit 0
fi
require_market_closed
note inject "ws reset until reverted"
toxi toxic add -t reset_peer --toxicName chaos-down -a timeout=0 ws
note done "expect ReplayCollectorNoTradeInSession after ~4 min; revert with --revert"
