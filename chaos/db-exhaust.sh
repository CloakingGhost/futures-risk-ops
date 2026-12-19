#!/usr/bin/env bash
# F2 DB 연결 풀 고갈 → 기대 알람 ReplayDbConnectionsHigh(⑥, job=risk. collector 쓰기도 막혀 job=collector 와 ReplayCollectorIngestLatencyP95High(②)도 울 수 있다).
# 잠금 파드(이름 report-batch-xxxx)가 tick_trade 를 ACCESS EXCLUSIVE 로 잠그고, 부하 파드(api-client-xxxx)가 risk /api/risk/basis 를 동시에 20개씩 계속 부른다.
# 이름은 실제 있을 법한 것으로 한다(U7 M2: AI 가 이름만 보고 원인을 맞히지 않게). 되돌리기는 라벨 margin-watch/chaos=db-exhaust 로 찾는다.
# PC 에 셸을 남기지 않으려고 둘 다 파드로 띄우고 activeDeadlineSeconds 로 스스로 끝난다. 되돌리기 = 두 파드 삭제(잠금이 풀린다).
#   ./chaos/db-exhaust.sh [--minutes 10] [--dry-run]     ./chaos/db-exhaust.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
minutes=10
set -- "${ARGS[@]+"${ARGS[@]}"}"
while [ $# -gt 0 ]; do
    case "$1" in
        --minutes) minutes=$2; shift 2 ;;
        *) die "usage: $0 [--minutes N] [--dry-run|--revert]" ;;
    esac
done
[[ "$minutes" =~ ^[0-9]+$ ]] && [ "$minutes" -ge 1 ] && [ "$minutes" -le 30 ] || die "--minutes 1-30"
require_replay_up
if [ "$REVERT" = 1 ]; then
    run rkc delete pod -l margin-watch/chaos=db-exhaust --ignore-not-found --wait=false
    note revert "lock and load pods deleted"
    exit 0
fi
require_market_closed
secs=$((minutes * 60))
suffix=$(printf '%04x' $((RANDOM)))
manifest() {
cat <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: report-batch-$suffix
  labels: { app.kubernetes.io/part-of: margin-watch-replay, margin-watch/chaos: db-exhaust }
spec:
  restartPolicy: Never
  activeDeadlineSeconds: $((secs + 60))
  containers:
    - name: main
      image: postgres:16
      imagePullPolicy: IfNotPresent
      env:
        - { name: PGUSER, valueFrom: { secretKeyRef: { name: postgres-credentials, key: POSTGRES_USER } } }
        - { name: PGPASSWORD, valueFrom: { secretKeyRef: { name: postgres-credentials, key: POSTGRES_PASSWORD } } }
      command: ["psql", "-h", "postgres", "-d", "futures_risk_ops", "-c",
                "BEGIN; LOCK TABLE tick_trade IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep($secs); COMMIT;"]
      resources: { requests: { memory: 32Mi }, limits: { memory: 64Mi } }
---
apiVersion: v1
kind: Pod
metadata:
  name: api-client-$suffix
  labels: { app.kubernetes.io/part-of: margin-watch-replay, margin-watch/chaos: db-exhaust }
spec:
  restartPolicy: Never
  activeDeadlineSeconds: $((secs + 60))
  containers:
    - name: main
      image: futures-risk-ops-replayer:local
      imagePullPolicy: Never
      command: ["bash", "-c"]
      args:
        - |
          for i in \$(seq 20); do
            ( while true; do
                exec 3<>/dev/tcp/risk/8082 || { sleep 1; continue; }
                printf 'GET /api/risk/basis HTTP/1.0\r\n\r\n' >&3
                timeout 60 cat <&3 >/dev/null
                exec 3<&-
                sleep 1
              done ) &
          done
          wait
      resources: { requests: { memory: 32Mi }, limits: { memory: 64Mi } }
YAML
}
note inject "tick_trade locked for ${minutes}m, 20 concurrent risk requests"
if [ "$DRY" = 1 ]; then
    echo "+ rkc apply -f - <<(pods report-batch-$suffix, api-client-$suffix; ${secs}s)"
else
    manifest | rkc apply -f -
fi
note done "expect ReplayDbConnectionsHigh (job=risk) within ~5-6 min; revert with --revert"
