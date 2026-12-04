#!/usr/bin/env bash
# 앱 하나를 Argo CD 와 같은 값으로 렌더링해 지금 클러스터와 비교한다(U3 PR-C, 읽기만). argocd CLI 없이 helm·kubectl 로 한다.
# 처음 넘겨받기 전에 postgres StatefulSet·PVC 의 spec 이 바뀌지 않는지 본다(계획서 S8). 차이가 있으면 그 앱은 넘기지 않는다.
#
#   ./deploy/argocd/diff.sh <앱>      # 예: postgres, collector. 종료 코드 0 = 차이 없음, 1 = 차이 있음(내용 출력), 2 이상 = 오류
#
# 가정: Argo CD 는 helm template 결과에 추적 주석(argocd.argoproj.io/tracking-id)만 더한다. 그 주석은 여기서 보이지 않는다.
# 브랜치가 아니라 이 체크아웃의 파일로 렌더링한다. main 과 같은지 먼저 확인한다(git status, git log origin/main).
set -euo pipefail

cd "$(dirname "$0")/../.."
root="$(pwd)"
. deploy/argocd/lib.sh
CONTEXT=k3d-margin-watch

app="${1:?usage: diff.sh <app>}"
f="deploy/argocd/apps/$app.yaml"
[ -f "$f" ] || { echo "FAIL: $f not found" >&2; exit 2; }
ctx="$(kubectl config current-context)"
[ "$ctx" = "$CONTEXT" ] || { echo "FAIL: kubectl context is '$ctx', expected '$CONTEXT'" >&2; exit 2; }

mapfile -t args < <(app_helm_args "$root" "$f")
ns="$(app_field "$f" namespace)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
helm template "${args[@]}" > "$tmp/rendered.yaml" || { echo "FAIL: helm template failed for $app" >&2; exit 2; }
# 모든 객체에 namespace 가 적혀 있으면(ops-agent-rbac 처럼 두 네임스페이스에 걸친 차트) -n 을 주지 않는다. kubectl 이 거절한다
ns_args=(-n "$ns")
[ "$(grep -c '^kind:' "$tmp/rendered.yaml")" = "$(grep -c '^  namespace:' "$tmp/rendered.yaml")" ] && ns_args=()
set +e
kubectl diff "${ns_args[@]}" -f "$tmp/rendered.yaml"
rc=$?
set -e
case "$rc" in
    0) echo "OK: $app has no differences" ;;
    1) echo "note: $app differs (see above)" ;;
    *) echo "FAIL: diff failed for $app (exit $rc)" >&2 ;;
esac
exit "$rc"
