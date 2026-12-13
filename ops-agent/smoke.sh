#!/usr/bin/env bash
# 실서버 확인(손으로만. check.sh 에 넣지 않는다). deploy/helm/ops-agent-rbac 를 설치한 뒤에 돌린다.
#   1) 권한 표: 전용 계정이 할 수 있어야 하는 것은 yes, 없어야 하는 것은 no (kubectl auth can-i, 읽기만)
#      읽기 계정(ops-agent-reader)과 조치 실행기의 쓰기 계정(ops-agent-operator, U5) 둘 다 본다
#   2) 질문 6개, 로그 검색, 쿠버네티스 읽기: 값·본문 없이 개수·기록 비율·상태만
#
#   ./ops-agent/smoke.sh                 # 최근 60분
#   ./ops-agent/smoke.sh --minutes 360 --end 2026-12-02T00:00:00+09:00
#   ./ops-agent/smoke.sh --rbac-only
set -uo pipefail
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")" || exit 2
CONTEXT=k3d-margin-watch
SA=system:serviceaccount:margin-watch:ops-agent-reader
OPERATOR=system:serviceaccount:margin-watch:ops-agent-operator
AS="$SA"
PROM=services/kube-prometheus-stack-prometheus:9090
failed=0

# expect <yes|no> <namespace> <can-i 인자...>
expect() {
    local want="$1" namespace="$2" got
    shift 2
    got="$(kubectl --context "$CONTEXT" --request-timeout=20s --as="$AS" -n "$namespace" auth can-i "$@" 2>/dev/null)"
    got="${got%%[[:space:]]*}"
    if [ "$got" = "$want" ]; then
        printf 'OK    %-3s %-13s %s\n' "$got" "$namespace" "$*"
    else
        printf 'FAIL  want=%s got=%s %-13s %s\n' "$want" "${got:-error}" "$namespace" "$*"
        failed=1
    fi
}

echo "== allowed"
expect yes margin-watch get pods
expect yes margin-watch get pods --subresource=log
expect yes margin-watch list events
expect yes margin-watch list deployments.apps
expect yes margin-watch list cronjobs.batch
expect yes monitoring get "$PROM" --subresource=proxy
expect yes monitoring get services/loki:3100 --subresource=proxy
expect yes monitoring get services/kube-prometheus-stack-alertmanager:9093 --subresource=proxy   # 응답기의 알람 목록 읽기

echo "== refused"
expect no margin-watch get secrets
expect no margin-watch list secrets
expect no margin-watch watch secrets
expect no margin-watch get configmaps
expect no margin-watch create pods
expect no margin-watch delete pods
expect no margin-watch patch pods
expect no margin-watch patch deployments.apps
expect no margin-watch create pods --subresource=exec
expect no margin-watch create pods --subresource=portforward
expect no margin-watch watch pods
expect no monitoring get pods
expect no monitoring get secrets
expect no monitoring get services/kube-prometheus-stack-grafana:80 --subresource=proxy
expect no monitoring create services/kube-prometheus-stack-alertmanager:9093 --subresource=proxy  # 침묵·알람 넣기
expect no monitoring delete services/kube-prometheus-stack-alertmanager:9093 --subresource=proxy
expect no monitoring create "$PROM" --subresource=proxy
expect no monitoring delete services/loki:3100 --subresource=proxy
expect no monitoring create services/loki:3100 --subresource=proxy
expect no kube-system list pods

# 조치 실행기의 쓰기 계정(U5, templates/operator.yaml). 두 규칙 밖은 모두 no 여야 한다
AS="$OPERATOR"
echo "== operator allowed (U5 write account)"
expect yes margin-watch get deployments.apps/risk
expect yes margin-watch patch deployments.apps/risk
expect yes margin-watch get deployments.apps/collector
expect yes margin-watch patch deployments.apps/collector
expect yes margin-watch patch deployments.apps/collector --subresource=scale

echo "== operator refused"
expect no margin-watch patch deployments.apps/postgres
expect no margin-watch patch deployments.apps/risk --subresource=scale
expect no margin-watch update deployments.apps/collector --subresource=scale
expect no margin-watch update deployments.apps/risk
expect no margin-watch delete deployments.apps/collector
expect no margin-watch create deployments.apps
expect no margin-watch list deployments.apps
expect no margin-watch patch statefulsets.apps/postgres
expect no margin-watch delete pods
expect no margin-watch get secrets
expect no margin-watch create pods --subresource=exec
expect no monitoring patch deployments.apps/collector
expect no kube-system list pods
AS="$SA"

if [ "${1:-}" != "--rbac-only" ]; then
    echo "== metrics, logs, kubernetes"
    uv run --frozen python -m ops_agent.smoke "$@" || failed=1
fi

[ "$failed" = 0 ] && echo "OK: smoke passed" || echo "FAIL: smoke"
exit "$failed"
