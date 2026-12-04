#!/usr/bin/env bash
# AppProject 와 Application 7개를 클러스터에 적용한다(U3 PR-C). 클러스터 변경이므로 창 안(평일 16:05~17:45)에서 승인 뒤에 돌린다.
# App-of-apps 를 쓰지 않는다: 이 폴더의 파일이 바뀌면 사람이 이 스크립트를 다시 돌린다.
#
#   ./deploy/argocd/apply-apps.sh --manual   # 처음 넘겨받을 때: 자동 동기화를 뺀 채 적용(diff 를 본 뒤 사람이 하나씩 동기화)
#   ./deploy/argocd/apply-apps.sh            # 파일 그대로(risk 등 6개는 자동 반영, collector 는 수동)
set -euo pipefail

cd "$(dirname "$0")/../.."
CONTEXT=k3d-margin-watch

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

manual=0
case "${1:-}" in
    "") ;;
    --manual) manual=1 ;;
    *) fail "usage: apply-apps.sh [--manual]" ;;
esac

ctx="$(kubectl config current-context)"
[ "$ctx" = "$CONTEXT" ] || fail "kubectl context is '$ctx', expected '$CONTEXT'"
bash deploy/argocd/check.sh >/dev/null || fail "deploy/argocd/check.sh failed; fix the files first"

kubectl apply -f deploy/argocd/project.yaml
for f in deploy/argocd/apps/*.yaml; do
    if [ "$manual" = 1 ]; then
        # automated 블록(3줄)을 지우면 syncPolicy 가 비어 수동 동기화만 된다
        sed -E '/^    automated:$/,/^      selfHeal: false$/d; s/^  syncPolicy:$/  syncPolicy: {}/' "$f" | kubectl apply -f -
    else
        kubectl apply -f "$f"
    fi
done
kubectl -n argocd get applications
[ "$manual" = 1 ] && echo "note: applied without automated sync; run deploy/argocd/diff.sh <app> then deploy/argocd/sync.sh <app>"
echo "OK: applied"
