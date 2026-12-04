#!/usr/bin/env bash
# Argo CD 파일 검사(U3 PR-C). CI 의 charts 잡이 부른다. 클러스터·네트워크를 쓰지 않는다(helm 필요).
#
#   ./deploy/argocd/check.sh
#
# 시험용 환경변수: ARGOCD_DIR(검사할 폴더, 기본 deploy/argocd). deploy/argocd/test-check.sh 가 틀린 사본으로 실패하는지 본다.
#                  ARGOCD_SKIP_RENDER=1(렌더링 검사를 건너뛴다. 사본 시험을 빠르게 하려고. 원본 검사에서는 쓰지 않는다)
#
# 확인하는 것:
#   install.sh: 커밋 SHA 40자 URL + sha256 64자, 판 v3.4.16
#   project.yaml: 저장소 하나, 목적지 margin-watch·monitoring 둘, 클러스터 자원 금지, Secret 금지, deny 창 두 개(한국 시간), manualSync 없음
#   apps/: deploy/helm 의 차트마다 Application 하나(7개), 이름 = 차트 = releaseName, project margin-watch, main, finalizer 없음
#          collector 는 자동 동기화 없음, 나머지는 automated(prune false, selfHeal false). prune·selfHeal true 없음
#          valueFiles·fileParameters 가 가리키는 파일이 있고, 이미지 태그 파일은 deploy/gitops/values/ 만
#   렌더링: 앱마다 Argo CD 와 같은 값으로 helm template 이 되고, Secret·클러스터 범위 자원이 없고, 네임스페이스를 벗어나지 않는다
set -euo pipefail

cd "$(dirname "$0")/../.."
root="$(pwd)"
DIR="${ARGOCD_DIR:-deploy/argocd}"
. deploy/argocd/lib.sh

fail() {
    echo "FAIL: $*" >&2
    exit 1
}
command -v helm >/dev/null 2>&1 || fail "'helm' is not in PATH"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

REPO=https://github.com/CloakingGhost/futures-risk-ops.git
CLUSTER_KINDS='ClusterRole|ClusterRoleBinding|Namespace|CustomResourceDefinition|PersistentVolume|StorageClass|PriorityClass|ValidatingWebhookConfiguration|MutatingWebhookConfiguration|APIService'

echo "== install.sh pins"
grep -qE '^VERSION=v3\.4\.16$' "$DIR/install.sh" || fail "install.sh: VERSION is not v3.4.16"
grep -qE '^COMMIT=[0-9a-f]{40}$' "$DIR/install.sh" || fail "install.sh: COMMIT is not a 40-char SHA"
grep -qE '^SHA256=[0-9a-f]{64}$' "$DIR/install.sh" || fail "install.sh: SHA256 is not 64 hex chars"
grep -qF 'argo-cd/${COMMIT}/manifests/core-install.yaml' "$DIR/install.sh" || fail "install.sh: URL must use the pinned COMMIT"

echo "== project.yaml"
p="$DIR/project.yaml"
grep -qx '  name: margin-watch' "$p" || fail "project name is not margin-watch"
[ "$(grep -cE '^    - https://' "$p")" = 1 ] && grep -qx "    - $REPO" "$p" || fail "project: sourceRepos must be exactly $REPO"
[ "$(grep -cx '    - server: https://kubernetes.default.svc' "$p")" = 2 ] || fail "project: expected exactly 2 destinations"
grep -qx '      namespace: margin-watch' "$p" && grep -qx '      namespace: monitoring' "$p" || fail "project: destinations must be margin-watch and monitoring"
grep -qx '  clusterResourceWhitelist: \[\]' "$p" || fail "project: cluster-scoped resources must be denied (clusterResourceWhitelist: [])"
grep -A2 -x '  namespaceResourceBlacklist:' "$p" | grep -qx '      kind: Secret' || fail "project: Secret must be blacklisted"
[ "$(grep -cx '    - kind: deny' "$p")" = 2 ] || fail "project: expected exactly 2 deny windows"
grep -qx '    - kind: allow' "$p" && fail "project: allow windows are not used"
grep -A2 -x '    - kind: deny' "$p" | grep -qx '      schedule: "30 8 \* \* 1-5"' || fail "project: missing weekday day window 08:30"
grep -A2 -x '    - kind: deny' "$p" | grep -qx '      schedule: "45 17 \* \* 1-5"' || fail "project: missing weekday night window 17:45"
grep -qx '      duration: 7h35m' "$p" && grep -qx '      duration: 12h30m' "$p" || fail "project: window durations must be 7h35m and 12h30m"
[ "$(grep -cx '      timeZone: Asia/Seoul' "$p")" = 2 ] || fail "project: both windows need timeZone: Asia/Seoul"
grep -q 'manualSync: true' "$p" && fail "project: manualSync must not be enabled (manual sync is blocked during market hours too)"

echo "== values"
for v in "$DIR"/values/*.yaml; do
    grep -qE '^image:' "$v" && fail "$v: image values belong in deploy/gitops/values only (the tag PR changes them)"
done

echo "== apps"
charts="$(cd deploy/helm && for d in */; do [ -f "$d/Chart.yaml" ] && echo "${d%/}"; done | sort)"
apps="$(cd "$DIR/apps" && ls *.yaml 2>/dev/null | sed 's/\.yaml$//' | sort)"
[ "$charts" = "$apps" ] || fail "apps must match charts one-to-one: charts=[$(echo $charts)] apps=[$(echo $apps)]"
[ "$(echo "$apps" | wc -l)" = 7 ] || fail "expected 7 Applications"

for f in "$DIR"/apps/*.yaml; do
    name="$(basename "$f" .yaml)"
    grep -qx '^kind: Application' "$f" || fail "$f: not an Application"
    grep -qx "  name: $name" "$f" || fail "$f: metadata.name is not $name"
    grep -qx '  namespace: argocd' "$f" || fail "$f: Application must live in namespace argocd"
    grep -qx '  project: margin-watch' "$f" || fail "$f: project is not margin-watch"
    grep -qx "    repoURL: $REPO" "$f" || fail "$f: repoURL is not $REPO"
    [ "$(app_field "$f" targetRevision)" = main ] || fail "$f: targetRevision is not main"
    [ "$(app_field "$f" path)" = "deploy/helm/$name" ] || fail "$f: path is not deploy/helm/$name"
    [ "$(app_field "$f" releaseName)" = "$name" ] || fail "$f: releaseName must equal the current helm release name '$name'"
    grep -q 'finalizers' "$f" && fail "$f: no finalizers (deleting an Application must keep the resources)"
    grep -qE '(prune|selfHeal): true' "$f" && fail "$f: prune/selfHeal must stay false"
    grep -qE '^ *(allowEmpty|ServerSideApply|Replace=true)' "$f" && fail "$f: unexpected sync option"
    case "$name" in
        margin-watch-rules|margin-watch-dashboards) want=monitoring ;;
        *) want=margin-watch ;;
    esac
    [ "$(app_field "$f" namespace)" = "$want" ] || fail "$f: destination namespace is not $want"
    if [ "$name" = collector ]; then
        grep -q 'automated' "$f" && fail "$f: collector must not sync automatically"
        grep -qx '  syncPolicy: {}' "$f" || fail "$f: collector needs 'syncPolicy: {}'"
    else
        [ "$(sed -n '/^  syncPolicy:$/,$p' "$f")" = $'  syncPolicy:\n    automated:\n      prune: false\n      selfHeal: false' ] \
            || fail "$f: syncPolicy must end the file as automated with prune false, selfHeal false"
    fi
    chart="deploy/helm/$name"
    while IFS= read -r vf; do
        [ -n "$vf" ] || continue
        [ -f "$chart/$vf" ] || fail "$f: valueFile $vf not found"
        case "$(cd "$chart" && realpath --relative-to="$root" "$vf")" in
            deploy/gitops/values/*|deploy/argocd/values/*) ;;
            *) fail "$f: valueFile $vf must be under deploy/gitops/values or deploy/argocd/values" ;;
        esac
        if [ "${vf#../../argocd/values/}" != "$vf" ] && grep -qE '^image:' "$chart/$vf"; then
            fail "$chart/$vf: image values belong in deploy/gitops/values only (the tag PR changes them)"
        fi
    done < <(app_value_files "$f")
    while IFS= read -r fp; do
        [ -n "$fp" ] || continue
        [ -f "$chart/${fp#*=}" ] || fail "$f: fileParameter ${fp#*=} not found"
    done < <(app_file_params "$f")

    if [ "${ARGOCD_SKIP_RENDER:-0}" = 1 ]; then
        echo "OK: $name (render skipped)"
        continue
    fi
    mapfile -t args < <(app_helm_args "$root" "$f")
    helm template "${args[@]}" > "$tmp/$name.yaml" 2> "$tmp/$name.err" || { cat "$tmp/$name.err" >&2; fail "$name: helm template failed"; }
    grep -qE "^kind: ($CLUSTER_KINDS)$" "$tmp/$name.yaml" && fail "$name: renders a cluster-scoped resource"
    grep -qx 'kind: Secret' "$tmp/$name.yaml" && fail "$name: renders a Secret (Secrets are created on the PC, not by Argo CD)"
    bad_ns="$(grep -E '^  namespace: ' "$tmp/$name.yaml" | sed 's/^  namespace: //' | grep -vxE 'margin-watch|monitoring|"margin-watch"|"monitoring"' || true)"
    [ -z "$bad_ns" ] || fail "$name: renders into a namespace outside the project: $bad_ns"
    echo "OK: $name"
done

if [ "${ARGOCD_SKIP_RENDER:-0}" = 1 ]; then
    echo "OK: argocd checks passed (render skipped)"
    exit 0
fi
grep -q '^  sessionCalendar\|session-calendar' "$tmp/collector.yaml" || grep -q 'timezone: Asia/Seoul' "$tmp/collector.yaml" \
    || fail "collector: session calendar did not reach the rendered ConfigMap"
grep -qF 'image: "ghcr.io/cloakingghost/futures-risk-ops-collector:' "$tmp/collector.yaml" || fail "collector: image is not from GHCR"
grep -qF 'image: "ghcr.io/cloakingghost/futures-risk-ops-risk:' "$tmp/risk.yaml" || fail "risk: image is not from GHCR"
grep -q 'kind: ServiceMonitor' "$tmp/collector.yaml" && grep -q 'kind: ServiceMonitor' "$tmp/risk.yaml" \
    || fail "collector/risk: ServiceMonitor must stay enabled (helm release values 2026-12-04)"

echo "OK: argocd checks passed"
