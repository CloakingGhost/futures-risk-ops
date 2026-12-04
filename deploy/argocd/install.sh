#!/usr/bin/env bash
# Argo CD v3.4.16 core 설치(U3 PR-C). 화면(UI)·API 서버·Dex 없이 컨트롤러·repo-server·redis 만 띄운다.
# 클러스터를 바꾸므로 평일 16:05~17:45(16:00 일봉 성공 뒤)에만, 사용자 승인 뒤에 돌린다. 순서는 docs/deploy-argocd.md.
#
#   ./deploy/argocd/install.sh              # 설치(같은 판으로 다시 돌려도 된다)
#   ./deploy/argocd/install.sh --uninstall  # Argo CD 만 지운다. 앱 자원(collector 등)은 남는다(Application 에 finalizer 없음)
#
# 고정: 설치 파일은 태그가 아니라 v3.4.16 태그의 커밋 SHA 로 받고 sha256 을 대조한다(태그는 옮길 수 있다, docs/ci.md).
# 판 선택: k3s v1.32 를 시험한 줄은 3.4 뿐이다(3.4 = 쿠버네티스 1.32~1.35, 계획서 3절).
# 메모리: 컨트롤러·repo-server·redis 에 한도를 두고, 쓰지 않는 ApplicationSet 컨트롤러는 0 개로 둔다(PC 메모리, 계획서 S7 800MiB).
set -euo pipefail

VERSION=v3.4.16
COMMIT=49548d939f9b29e28c1be433c2e9505e42c56364
SHA256=685c8e995ea136cad347862e6d968672f1e1fe6c1797ae7c139ac9c67b90339d
URL="https://raw.githubusercontent.com/argoproj/argo-cd/${COMMIT}/manifests/core-install.yaml"
CONTEXT=k3d-margin-watch
NS=argocd

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

mode=install
case "${1:-}" in
    "") ;;
    --uninstall) mode=uninstall ;;
    *) fail "usage: install.sh [--uninstall]" ;;
esac

for cmd in kubectl curl sha256sum; do
    command -v "$cmd" >/dev/null 2>&1 || fail "'$cmd' is not in PATH"
done
ctx="$(kubectl config current-context)"
[ "$ctx" = "$CONTEXT" ] || fail "kubectl context is '$ctx', expected '$CONTEXT'"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
manifest="$tmp/core-install.yaml"
echo "== download Argo CD $VERSION core-install ($COMMIT)"
curl -fsSL --retry 3 -o "$manifest" "$URL"
got="$(sha256sum "$manifest" | cut -d' ' -f1)"
[ "$got" = "$SHA256" ] || fail "sha256 mismatch: got $got, want $SHA256"
echo "sha256 ok"

if [ "$mode" = uninstall ]; then
    echo "== uninstall Argo CD (application resources stay; Applications have no finalizer)"
    kubectl delete -n "$NS" -f "$manifest" --ignore-not-found
    kubectl delete namespace "$NS" --ignore-not-found
    echo "OK: Argo CD removed. Apps keep running as before; manage them with helm again only after reading docs/deploy-argocd.md"
    exit 0
fi

echo "== namespace $NS"
kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f -
echo "== apply (server-side: the CRDs are too large for client-side apply)"
kubectl apply --server-side --force-conflicts -n "$NS" -f "$manifest"

echo "== memory limits"
kubectl -n "$NS" set resources statefulset/argocd-application-controller --requests=cpu=50m,memory=128Mi --limits=memory=512Mi
kubectl -n "$NS" set resources deployment/argocd-repo-server --requests=cpu=20m,memory=64Mi --limits=memory=384Mi
kubectl -n "$NS" set resources deployment/argocd-redis --requests=cpu=10m,memory=32Mi --limits=memory=128Mi
# ApplicationSet 은 쓰지 않는다(Application 7개를 파일로 둔다)
kubectl -n "$NS" scale deployment/argocd-applicationset-controller --replicas=0

echo "== wait"
kubectl -n "$NS" rollout status statefulset/argocd-application-controller --timeout=300s
kubectl -n "$NS" rollout status deployment/argocd-repo-server --timeout=300s
kubectl -n "$NS" rollout status deployment/argocd-redis --timeout=300s
kubectl -n "$NS" get pods -o wide
kubectl top pod -n "$NS" 2>/dev/null || echo "note: 'kubectl top' not ready yet; check again in a minute"

echo "OK: Argo CD $VERSION core is running in namespace $NS"
echo "next: kubectl apply -f deploy/argocd/project.yaml, then deploy/argocd/apply-apps.sh --manual (docs/deploy-argocd.md)"
