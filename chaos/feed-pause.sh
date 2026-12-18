#!/usr/bin/env bash
# E1·E3 체결 송출 멈춤 → 기대 알람 ReplayCollectorNoTradeInSession(①, 멈춘 뒤 약 4분).
# 리플레이어(실제 세계의 KIS 서버 역할)를 일시정지한다. 웹소켓 연결·PINGPONG 은 살아 있고 체결만 오지 않는다.
# E1(KIS 송출 중단)과 E3(시장 매매 중단)은 주입이 같고 정답만 다르다(정답은 chaos/eval/answers.yaml 에만).
# 셸을 붙잡지 않는다: 멈추고 끝난다. 되돌리기(--revert) = 다시 재생. 평가 하네스가 정한 시간 뒤에 부른다.
#   ./chaos/feed-pause.sh [--dry-run]      ./chaos/feed-pause.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
[ ${#ARGS[@]} -eq 0 ] || die "usage: $0 [--dry-run|--revert]"
require_replay_up
if [ "$REVERT" = 1 ]; then
    pod_http deploy/replayer 18090 POST /replay/resume
    echo
    note revert "replay resumed"
    exit 0
fi
require_market_closed
note inject "replay paused (connection kept)"
pod_http deploy/replayer 18090 POST /replay/pause
echo
note done "expect ReplayCollectorNoTradeInSession after ~4 min; revert with --revert"
