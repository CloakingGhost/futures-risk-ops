#!/usr/bin/env bash
# 리플레이 DB 의 체결·호가를 비운다(다음 리플레이를 처음부터 세려고). 리플레이 네임스페이스의 postgres 만 쓴다.
#   ./deploy/replay/reset-db.sh
set -euo pipefail
. "$(dirname "$0")/lib.sh"
[ $# -eq 0 ] || die "usage: $0"
rkc exec postgres-0 -- sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d futures_risk_ops -c "TRUNCATE tick_trade, tick_quote"'
echo "replay tick tables emptied"
