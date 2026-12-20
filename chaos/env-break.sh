#!/usr/bin/env bash
# D2 잘못된 환경변수 배포 → 기대 알람 ReplayCollectorNoTradeInSession(① 의 '시작하지 못하고 되풀이해 죽는다' 규칙).
# 사람이 자주 하는 환경변수 실수 네 가지(2026-12-19 사용자 결정). 기본은 value 이고 데모 화면의 D2 다.
#   missing  변수가 없음        POSTGRES_USER 를 뺀다
#   type     형식이 틀림        COLLECTOR_DAILYCLOSE_LOOKBACKDAYS 에 숫자 대신 글자
#   value    값이 틀림          SPRING_DATASOURCE_URL 의 DB 호스트 이름 오타
#   name     변수 이름이 틀림   SPRING_DATASOURCE_URL 을 SPRING_DATASOURCE_URLL 로
# 넷 다 collector 가 시작하다 끝나 되풀이해서 죽는다. 재시작으로는 낫지 않고 사람이 고쳐야 한다.
# --revert 는 연습을 접을 때 쓴다(넷 모두 되돌린다). 데모에서는 사람이 AI 보고를 보고 직접 고친다(demo/README.md).
#   ./chaos/env-break.sh [missing|type|value|name] [--dry-run]      ./chaos/env-break.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
kind=${ARGS[0]:-value}
[ ${#ARGS[@]} -le 1 ] && [[ "$kind" =~ ^(missing|type|value|name)$ ]] || die "usage: $0 [missing|type|value|name] [--dry-run|--revert]"
require_replay_up
good=$(tr -d '\r' < "$ROOT/deploy/replay/values/collector.yaml" | awk '$1 == "url:" {print $2}')
[[ "$good" == jdbc:postgresql://* ]] || die "could not read the drill datasource url"
set_env() { MSYS_NO_PATHCONV=1 run rkc set env deployment/collector "$@"; }
if [ "$REVERT" = 1 ]; then
    set_env "SPRING_DATASOURCE_URL=$good" SPRING_DATASOURCE_URLL- COLLECTOR_DAILYCLOSE_LOOKBACKDAYS-
    # 값을 꺼내지 않고 Secret 참조로 되돌린다
    set_env --from=secret/postgres-credentials --keys=POSTGRES_USER
    note revert "environment variables restored"
    exit 0
fi
require_market_closed
note inject "collector deployed with a bad environment variable ($kind)"
case "$kind" in
    missing) set_env POSTGRES_USER- ;;
    type) set_env COLLECTOR_DAILYCLOSE_LOOKBACKDAYS=five ;;
    value) set_env "SPRING_DATASOURCE_URL=jdbc:postgresql://postgress:5432/${good##*/}" ;;
    name) set_env SPRING_DATASOURCE_URL- "SPRING_DATASOURCE_URLL=$good" ;;
esac
note done "expect ReplayCollectorNoTradeInSession (crash loop) within about a minute; fix it by hand or with --revert"
