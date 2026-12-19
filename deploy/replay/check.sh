#!/usr/bin/env bash
# deploy/replay 검사(U6 S3). 클러스터 없이 돈다. CI charts 잡이 부른다.
#   1. 리플레이 값으로 렌더한 collector 에 KIS Secret·키 이름이 없고 source=REPLAY 다
#   2. 실데이터 값으로 렌더한 collector 는 이 PR 전과 같다(origin/main 의 차트와 비교, 없으면 구조만 확인)
#   3. 스크립트는 kubectl·helm 을 직접 부르지 않고 lib.sh 의 rkc/ckc/rokc_real/rhelm 으로만 부른다. ckc 는 읽기와 네임스페이스 자체만
#   4. 실제 시세 파일이 저장소에 없다(*.csv.gz, local-data/)
#   5. test-replay.sh(가짜 kubectl·helm), test-stitch.sh(합성 파일 잇기)
set -euo pipefail
cd "$(dirname "$0")/../.."
D=deploy/replay
fail() { echo "FAIL: $*" >&2; exit 1; }
tmp=$(mktemp -d "$D/.check.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
CAL=config/session-calendar.yaml

echo "== replay collector render has no KIS secret"
bash $D/calendar.sh > "$tmp/cal.yaml"
helm template collector deploy/helm/collector -n margin-watch-replay \
    -f deploy/gitops/values/collector.yaml -f $D/values/collector.yaml --set-file sessionCalendar="$tmp/cal.yaml" > "$tmp/replay.yaml"
grep -qE 'KIS_(PAPER_)?APP_(KEY|SECRET)|kis-credentials' "$tmp/replay.yaml" && fail "replay collector references KIS keys"
grep -A1 'name: COLLECTOR_SOURCE' "$tmp/replay.yaml" | grep -q 'value: REPLAY' || fail "replay collector source is not REPLAY"
grep -A2 'name: SPRING_PROFILES_ACTIVE' "$tmp/replay.yaml" | grep -q 'value: "default"' || fail "replay collector profile is not default"
grep -q 'ws://toxiproxy:18080/tryitout' "$tmp/replay.yaml" || fail "replay collector does not go through toxiproxy"
grep -q 'jdbc:postgresql://toxiproxy:5432/' "$tmp/replay.yaml" || fail "replay collector DB does not go through toxiproxy"
grep -q 'replicas: 1' "$tmp/replay.yaml" || fail "replay collector replicas"
helm template risk deploy/helm/risk -n margin-watch-replay -f deploy/gitops/values/risk.yaml -f $D/values/risk.yaml > "$tmp/risk.yaml"
grep -A1 'name: RISK_SOURCE\|risk.source\|RISK_SOURCE' "$tmp/risk.yaml" | grep -q REPLAY || fail "replay risk does not read REPLAY"
helm template collector deploy/helm/collector --set profile=replay --set-file sessionCalendar=$CAL >/dev/null 2>&1 \
    && fail "profile replay rendered without replay.wsUrl"

echo "== real collector render is unchanged"
real_args=(-f deploy/argocd/values/collector.yaml -f deploy/gitops/values/collector.yaml --set-file sessionCalendar=$CAL)
helm template collector deploy/helm/collector "${real_args[@]}" > "$tmp/real-now.yaml"
grep -qiE 'replay|toxiproxy' "$tmp/real-now.yaml" && fail "real collector render mentions replay"
grep -q 'key: KIS_APP_KEY' "$tmp/real-now.yaml" || fail "real collector lost its KIS key reference"
if base=$(git merge-base HEAD origin/main 2>/dev/null) && [ "$base" != "$(git rev-parse HEAD)" ]; then
    mkdir -p "$tmp/base"
    git archive "$base" deploy/helm/collector | tar -x -C "$tmp/base"
    # 비교 기준: 실데이터 값(Argo CD + gitops)만. values.yaml 의 주석·새 키(replay)는 렌더 결과에 나오지 않아야 한다
    helm template collector "$tmp/base/deploy/helm/collector" "${real_args[@]}" > "$tmp/real-base.yaml"
    diff -u "$tmp/real-base.yaml" "$tmp/real-now.yaml" || fail "real collector render changed against $base"
else
    echo "   (no origin/main base; checked structure only)"
fi

echo "== scripts call kubectl and helm only through lib.sh"
for f in $D/*.sh; do
    case "$f" in */lib.sh|*/check.sh|*/test-*.sh) continue ;; esac
    if grep -nE '(^|[;&|(]|\s)(kubectl|helm|"\$KUBECTL"|"\$HELM")\s' "$f" | grep -vE '^\s*[0-9]+:\s*#' | grep -v 'k3d image import'; then
        fail "$f calls kubectl/helm directly"
    fi
    # ckc(네임스페이스 없는 kubectl)는 읽기, 네임스페이스 만들기·지우기만
    while IFS= read -r line; do
        case "$line" in
            *"ckc get "*|*"ckc top "*|*'ckc apply -f "$ROOT/deploy/replay/manifests/namespace.yaml"'*|*'ckc delete namespace "$REPLAY_NS"'*) ;;
            *) fail "$f: ckc used for something other than reads or the namespace: $line" ;;
        esac
    done < <(grep -E '\bckc\s' "$f" | grep -vE '^\s*#|^\s*ckc\(\)')
done

echo "== no real market data files in the repository"
if git ls-files | grep -E '\.csv\.gz$|^local-data/'; then fail "replay data files are tracked"; fi

echo "== scripts tests (test-rules.sh 는 deploy/monitoring/check.sh 가 부른다)"
bash $D/test-replay.sh </dev/null
bash $D/test-stitch.sh </dev/null

echo "OK: deploy/replay"
