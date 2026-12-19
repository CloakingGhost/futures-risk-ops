#!/usr/bin/env bash
# D1 수집기(collector)가 꺼짐 → 기대 알람 ReplayCollectorNoTradeInSession(① 의 '떠 있지 않다' 조건, 약 5분).
# 누군가 점검하며 레플리카를 0 으로 내리고 되살리는 것을 잊은 사고를 흉내낸다(데모의 주 장면, 2026-12-19 사용자 결정).
# 되돌리는 길은 둘이다: 사람이 승인한 '되살림' 조치(실행기, 연습 구역)와 --revert.
#   ./chaos/collector-stop.sh [--dry-run]      ./chaos/collector-stop.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
[ ${#ARGS[@]} -eq 0 ] || die "usage: $0 [--dry-run|--revert]"
require_replay_up
if [ "$REVERT" = 1 ]; then
    run rkc scale deployment/collector --replicas=1
    note revert "collector scaled to 1"
    exit 0
fi
require_market_closed
note inject "collector scaled to 0"
run rkc scale deployment/collector --replicas=0
note done "expect ReplayCollectorNoTradeInSession after ~5 min; recover by approving 'start collector' or with --revert"
