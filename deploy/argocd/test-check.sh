#!/usr/bin/env bash
# deploy/argocd 시험. check.sh 가 틀린 사본을 거절하는지, 창 판단(window.sh)이 project.yaml 과 같은지 본다.
# 클러스터·네트워크를 쓰지 않는다(helm 필요). CI 의 charts 잡이 부른다.
#
#   bash deploy/argocd/test-check.sh
set -euo pipefail

cd "$(dirname "$0")/../.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

# ---- check.sh: 원본은 통과, 한 군데씩 틀린 사본은 실패
ARGOCD_DIR=deploy/argocd bash deploy/argocd/check.sh >/dev/null || fail "check.sh should pass on the real files"
echo "ok: real files pass"

mutate() {   # mutate <이름> <파일(폴더 기준)> <sed 식>
    local d="$tmp/$1"
    rm -rf "$d"
    mkdir -p "$d"
    cp -r deploy/argocd/. "$d/"
    sed -i -E "$3" "$d/$2"
    if ARGOCD_SKIP_RENDER=1 ARGOCD_DIR="$d" bash deploy/argocd/check.sh >/dev/null 2>&1; then
        fail "check.sh accepted: $1"
    fi
    echo "ok: rejects $1"
}
mutate "collector automated"        apps/collector.yaml  's/^  syncPolicy: \{\}$/  syncPolicy:\n    automated:\n      prune: false\n      selfHeal: false/'
mutate "prune true"                 apps/risk.yaml       's/prune: false/prune: true/'
mutate "selfHeal true"              apps/postgres.yaml   's/selfHeal: false/selfHeal: true/'
mutate "finalizer"                  apps/pg-backup.yaml  's/^  namespace: argocd$/  namespace: argocd\n  finalizers:\n    - resources-finalizer.argocd.argoproj.io/'
mutate "other branch"               apps/risk.yaml       's/targetRevision: main/targetRevision: dev/'
mutate "renamed release"            apps/postgres.yaml   's/releaseName: postgres/releaseName: pg/'
mutate "wrong namespace"            apps/margin-watch-rules.yaml 's/^    namespace: monitoring$/    namespace: margin-watch/'
mutate "missing value file"         apps/risk.yaml       's#gitops/values/risk.yaml#gitops/values/nope.yaml#'
mutate "image in argocd values"     values/risk.yaml     '$a image:\n  tag: latest'
mutate "other repo"                 project.yaml         's#CloakingGhost/futures-risk-ops.git#someone/else.git#'
mutate "third destination"          project.yaml         's/^  clusterResourceWhitelist: \[\]$/    - server: https:\/\/kubernetes.default.svc\n      namespace: kube-system\n  clusterResourceWhitelist: []/'
mutate "cluster resources allowed"  project.yaml         's/^  clusterResourceWhitelist: \[\]$/  clusterResourceWhitelist:\n    - group: "*"\n      kind: "*"/'
mutate "manual sync in market"      project.yaml         's/^      timeZone: Asia\/Seoul$/      timeZone: Asia\/Seoul\n      manualSync: true/'
mutate "night window removed"       project.yaml         's/"45 17 \* \* 1-5"/"45 17 * * 1-4"/'
mutate "UTC window"                 project.yaml         '0,/timeZone: Asia\/Seoul/s//timeZone: UTC/'
mutate "unpinned install"           install.sh           's/^COMMIT=.*/COMMIT=v3.4.16/'
rm -f "$tmp/extra" && mkdir -p "$tmp/extra" && cp -r deploy/argocd/. "$tmp/extra/" && cp "$tmp/extra/apps/risk.yaml" "$tmp/extra/apps/extra.yaml"
if ARGOCD_SKIP_RENDER=1 ARGOCD_DIR="$tmp/extra" bash deploy/argocd/check.sh >/dev/null 2>&1; then fail "check.sh accepted an Application without a chart"; fi
echo "ok: rejects an Application without a chart"

# ---- window.sh: project.yaml 의 deny 창과 같은 판단
. deploy/argocd/window.sh
expect() {   # expect <open|closed> <요일> <HHMM>
    if in_window "$2" "$3"; then got=open; else got=closed; fi
    [ "$got" = "$1" ] || fail "window: day $2 $3 should be $1, got $got"
}
for d in 1 2 3 4 5; do
    expect closed $d 0830; expect closed $d 1200; expect closed $d 1604
    expect open   $d 1605; expect open   $d 1744; expect closed $d 1745; expect closed $d 2300
done
for d in 2 3 4 5; do expect closed $d 0614; expect open $d 0615; expect open $d 0829; done
expect open 1 0000; expect open 1 0614; expect open 1 0829      # 월요일 새벽은 주말에서 이어진다
expect closed 6 0000; expect closed 6 0614; expect open 6 0615; expect open 6 2359   # 금 17:45 ~ 토 06:15 막힘
expect open 7 0000; expect open 7 1200; expect open 7 2359
echo "ok: window.sh matches the deny windows"
# sync.sh 는 한국 시간을 TZ=KST-9 로 얻는다(TZ=Asia/Seoul 은 시간대 데이터가 없는 Git Bash 에서 UTC 가 된다)
grep -q 'TZ=Asia/Seoul' deploy/argocd/sync.sh && fail "sync.sh must use TZ=KST-9 (TZ=Asia/Seoul falls back to UTC without tzdata)"
[ "$(TZ=KST-9 date -d '2026-12-04T09:37:00Z' +%H%M)" = 1837 ] || fail "TZ=KST-9 is not UTC+9 here"
echo "ok: sync.sh uses KST"

echo "OK: argocd tests passed"
