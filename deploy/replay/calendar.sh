#!/usr/bin/env bash
# 리플레이 collector 의 장 시간 캘린더를 표준 출력으로 낸다(D6). 오늘부터 3일(KST)을 00:05~23:55 주간장으로 열고 야간장은 닫는다.
# 주말도 연다(덮어쓰기가 세션을 열면 특수 개장, collector SessionCalendar). 실데이터 캘린더(config/session-calendar.yaml)는 건드리지 않는다.
# clock-start(시계 옮기기)는 쓰지 않는다: 수신 시각까지 옮겨져 지연 지표가 틀어진다. 체결은 파일의 영업시간(bsop_hour)으로 오늘 주간장에 분류된다.
#   ./deploy/replay/calendar.sh [--days N]
set -euo pipefail
. "$(dirname "$0")/lib.sh"

days=3
case "${1:-}" in
    "") ;;
    --days) [[ "${2:-}" =~ ^[1-9]$ ]] || die "--days takes 1-9"; days=$2 ;;
    *) die "usage: $0 [--days N]" ;;
esac

cat <<YAML
# 리플레이 전용(U6, deploy/replay/calendar.sh 가 만듦). 실데이터 캘린더가 아니다.
timezone: Asia/Seoul
regular:
  day:   { open: "08:45", close: "15:45" }
  night: { open: "18:00", close: "06:00" }
closing_auction_minutes: 10
night_trade_date: next_trading_day
holidays: []
overrides:
YAML
for ((i = 0; i < days; i++)); do
    d=$(kst_date "$i")
    printf '  - date: %s\n    reason: replay drill\n    day: { open: "00:05", close: "23:55" }\n    night: closed\n' "$d"
done
