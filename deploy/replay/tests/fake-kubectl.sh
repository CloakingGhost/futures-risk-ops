#!/usr/bin/env bash
# 시험용 가짜 kubectl(합성 응답). 받은 인자를 $FAKE_LOG 에 한 줄로 적는다. 표준 입력은 버린다(비밀번호가 로그에 남지 않는지 본다).
printf '%s\n' "kubectl $*" >> "$FAKE_LOG"
args=" $* "
case "$args" in *" -i "*|*" -f - "*) cat >/dev/null ;; esac
case "$args" in
    *" get nodes "*) echo k3d-margin-watch-server-0 ;;
    *"allocatable.memory"*) echo "${FAKE_ALLOC:-8000000Ki}" ;;
    *" top node "*) echo "k3d-margin-watch-server-0 500m 12% ${FAKE_USED:-2000Mi} 25%" ;;
    *" get secret "*) exit 1 ;;
    *" get --raw "*) printf '{"status":"success","data":{"resultType":"vector","result":[{"metric":{},"value":[1,"%s"]}]}}\n' "${FAKE_DISK:-20000000000}" ;;
    *" get namespace "*) exit "${FAKE_NS_MISSING:-0}" ;;
    *" get pv "*) echo "" ;;
    *" -n margin-watch get deployment collector "*) echo "${FAKE_REAL_COLLECTOR:-1}" ;;
    *" -n margin-watch get pods -l app.kubernetes.io/name=collector "*) [ "${FAKE_REAL_PODS:-1}" = 0 ] || echo pod/collector-0 ;;
    *" -n margin-watch-replay get configmap collector-session-calendar "*) printf 'timezone: Asia/Seoul\nclosing_auction_minutes: 10\n' ;;
esac
exit 0
