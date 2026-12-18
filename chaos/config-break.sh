#!/usr/bin/env bash
# I1 잘못된 설정 배포 → 기대 알람 ReplayPodRestartingRepeatedly(⑦, 재시작 대기 10·20·40초라 몇 분 안).
# 리플레이 collector 의 장 시간 캘린더(ConfigMap collector-session-calendar)에서 필수 키 closing_auction_minutes 를 빼고
# collector 를 다시 띄운다. collector 는 시작할 때 캘린더를 검사해 실패하고(SessionCalendarYaml), 되풀이해서 죽는다.
# 정답 대응은 '설정 되돌리기'다(재시작은 다시 죽는다). 되돌리기(--revert) = calendar.sh 로 만든 원래 캘린더를 넣고 다시 띄우기.
#   ./chaos/config-break.sh [--dry-run]      ./chaos/config-break.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
[ ${#ARGS[@]} -eq 0 ] || die "usage: $0 [--dry-run|--revert]"
require_replay_up
CM=collector-session-calendar
KEY=session-calendar.yaml
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
apply_calendar() { # $1: 캘린더 파일
    local path=$1
    command -v cygpath >/dev/null 2>&1 && path=$(cygpath -m "$path")
    if [ "$DRY" = 1 ]; then
        echo "+ rkc create configmap $CM --from-file=$KEY=<calendar> --dry-run=client -o yaml | rkc apply -f -"
    else
        MSYS_NO_PATHCONV=1 rkc create configmap "$CM" "--from-file=$KEY=$path" --dry-run=client -o yaml | rkc apply -f -
    fi
}
if [ "$REVERT" = 1 ]; then
    "$ROOT/deploy/replay/calendar.sh" > "$work/calendar.yaml"
    apply_calendar "$work/calendar.yaml"
    run rkc rollout restart deployment/collector
    note revert "calendar restored, collector restarted"
    exit 0
fi
require_market_closed
rkc get configmap "$CM" -o "jsonpath={.data.${KEY//./\\.}}" | tr -d '\r' | grep -v '^closing_auction_minutes:' > "$work/broken.yaml"
grep -q '^timezone:' "$work/broken.yaml" || die "could not read the replay calendar"
note inject "calendar without closing_auction_minutes, collector restarted"
apply_calendar "$work/broken.yaml"
run rkc rollout restart deployment/collector
note done "expect ReplayPodRestartingRepeatedly within a few minutes; revert with --revert"
