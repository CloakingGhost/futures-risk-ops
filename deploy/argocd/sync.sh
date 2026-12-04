#!/usr/bin/env bash
# Application 하나를 수동 동기화한다(U3 PR-C). collector 는 이 방법으로만 바뀐다. argocd CLI 없이 Application 에 operation 을 적는다.
#
#   ./deploy/argocd/sync.sh <앱>                   # 창 안(평일 06:15~08:30, 16:05~17:45, 주말)에서만. 밖이면 여기서 거절
#   ./deploy/argocd/sync.sh <앱> --try-in-window   # 시험용(S10): 여기서 거절하지 않고 Argo CD 가 창 때문에 막는지 본다
#
# 가정(S10 에서 확인): Argo CD 컨트롤러는 창에 막힌 operation 을 지우지 않고 창이 열릴 때 실행한다(argocd CLI 는 API 서버에서
# 먼저 거절하지만 여기서는 Application 에 직접 적는다). 그래서 막혔다는 메시지를 보면 operation 을 지운다
# (지우지 않으면 collector 가 06:15 이나 16:05 에 사람 없이 다시 뜬다). 시간 안에 결과가 없어도 지운다.
set -euo pipefail

CONTEXT=k3d-margin-watch
NS=argocd
TIMEOUT=300

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

app="${1:?usage: sync.sh <app> [--try-in-window]}"
local_check=1
[ "${2:-}" = "--try-in-window" ] && local_check=0
ctx="$(kubectl config current-context)"
[ "$ctx" = "$CONTEXT" ] || fail "kubectl context is '$ctx', expected '$CONTEXT'"
kubectl -n "$NS" get application "$app" >/dev/null

. "$(dirname "$0")/window.sh"
if [ "$local_check" = 1 ] && ! in_window "$(TZ=Asia/Seoul date +%u)" "$(TZ=Asia/Seoul date +%H%M)"; then
    fail "outside the sync window (KST $(TZ=Asia/Seoul date '+%a %H:%M')). Open: weekdays 06:15-08:30, 16:05-17:45, Sat 06:15 - Mon 08:30"
fi

clear_op() {
    kubectl -n "$NS" patch application "$app" --type json -p '[{"op":"remove","path":"/operation"}]' >/dev/null 2>&1 || true
}

echo "== sync $app (requested $(TZ=Asia/Seoul date '+%Y-%m-%d %H:%M:%S') KST)"
kubectl -n "$NS" patch application "$app" --type merge \
    -p '{"operation":{"initiatedBy":{"username":"deploy/argocd/sync.sh"},"sync":{"revision":"main"}}}' >/dev/null

end=$((SECONDS + TIMEOUT))
while [ "$SECONDS" -lt "$end" ]; do
    phase="$(kubectl -n "$NS" get application "$app" -o jsonpath='{.status.operationState.phase}' 2>/dev/null || true)"
    msg="$(kubectl -n "$NS" get application "$app" -o jsonpath='{.status.operationState.message}' 2>/dev/null || true)"
    op="$(kubectl -n "$NS" get application "$app" -o jsonpath='{.operation}' 2>/dev/null || true)"
    if printf '%s' "$msg" | grep -qi 'sync window'; then
        clear_op
        fail "$app: blocked by the sync window: $msg (operation removed)"
    fi
    if [ -z "$op" ]; then
        case "$phase" in
            Succeeded) echo "OK: $app synced: $msg"; kubectl -n "$NS" get application "$app"; exit 0 ;;
            Failed|Error) fail "$app: sync $phase: $msg" ;;
        esac
    fi
    sleep 3
done
clear_op
fail "$app: no result in ${TIMEOUT}s (last phase '$phase', message '$msg'); operation removed"
