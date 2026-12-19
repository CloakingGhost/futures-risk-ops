#!/usr/bin/env bash
# deploy/replay 스크립트 시험(가짜 kubectl·helm, 합성 파일). 클러스터 없이 돈다. check.sh 가 부른다.
set -euo pipefail
cd "$(dirname "$0")/../.."
D=deploy/replay
tmp=$(mktemp -d "$D/.test-replay.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
export FAKE_LOG="$tmp/log" KUBECTL="$PWD/$D/tests/fake-kubectl.sh" HELM="$PWD/$D/tests/fake-helm.sh"
chmod +x "$KUBECTL" "$HELM"
fail() { echo "FAIL: $*" >&2; exit 1; }
DATA=replayer/src/test/resources/synthetic-small.csv

echo "== up.sh refuses when the node is short of memory"
: > "$FAKE_LOG"
if FAKE_ALLOC=3000Mi FAKE_USED=2000Mi bash $D/up.sh --data "$DATA" >"$tmp/out" 2>&1; then fail "up.sh ran with 1000Mi free"; fi
grep -q "less than 1.5GiB" "$tmp/out" || fail "no memory message"
if grep -qE ' (apply|create|exec|set|delete) ' "$FAKE_LOG"; then fail "up.sh wrote before the memory check"; fi
grep -q '^helm' "$FAKE_LOG" && fail "helm ran before the memory check"

echo "== up.sh writes only to margin-watch-replay"
: > "$FAKE_LOG"
bash $D/up.sh --data "$DATA" --speed 10 >"$tmp/out" 2>&1 || { cat "$tmp/out"; fail "up.sh failed"; }
grep -qE '^kubectl .* apply -f .*/namespace.yaml' "$FAKE_LOG" || fail "namespace not applied"
while IFS= read -r line; do
    case "$line" in
        "kubectl --context k3d-margin-watch apply -f "*/namespace.yaml) ;;  # 네임스페이스 자체
        "kubectl --context k3d-margin-watch get "*|"kubectl --context k3d-margin-watch top "*) ;;  # 읽기
        "kubectl --context k3d-margin-watch -n margin-watch-replay "*) ;;
        "helm --kube-context k3d-margin-watch -n margin-watch-replay "*) ;;
        *) fail "call outside the replay namespace: $line" ;;
    esac
done < "$FAKE_LOG"
grep -q -- '-n margin-watch ' "$FAKE_LOG" && fail "touched the real namespace"
grep -qi 'password' "$FAKE_LOG" && fail "a password appears in command arguments"
grep -q 'set env deployment/replayer REPLAY_SPEED=10' "$FAKE_LOG" || fail "speed not set"
grep -q 'exec -i deployment/replayer' "$FAKE_LOG" || fail "replay file not uploaded"
grep -q 'collector .*deploy/gitops/values/collector.yaml .*deploy/replay/values/collector.yaml' "$FAKE_LOG" || fail "collector values order"
grep -q 'threshold: 21000 MB' "$tmp/out" || fail "disk threshold is not usage + 1GB: $(grep threshold "$tmp/out")"
# 디스크 사용량은 실 알람 NodeDiskUsageHigh 와 같은 식으로 묻는다(k3d 에는 mountpoint="/" 가 없다, 2026-12-16)
grep -q 'get --raw .*query=max%28%20node_filesystem_size_bytes%7Bfstype%21~' "$FAKE_LOG" || fail "disk query is not the real alarm's expression"
grep -q 'mountpoint%3D%22%2F%22' "$FAKE_LOG" && fail "disk query still uses mountpoint=\"/\""

echo "== the drill write account has no right outside the drill namespace"
M=$D/manifests/operator-rbac.yaml
grep -q "apply -f .*/operator-rbac.yaml" "$FAKE_LOG" || fail "operator role not applied"
[ "$(grep -c "^ *namespace: margin-watch-replay$" $M)" = 4 ] && [ "$(grep -c "^ *namespace:" $M)" = 4 ] || fail "operator-rbac must name only the replay namespace"
grep -qE "kind: Cluster|secrets|pods" $M && fail "operator-rbac is wider than two deployments"
diff <(sed -n "/^rules:/,/^---/p" $M) <(sed -n "/^rules:/,/^---/p" deploy/helm/ops-agent-rbac/templates/operator.yaml) \
    || fail "drill write rules differ from the real ones"

echo "== bad arguments"
for args in "" "--data" "--data $DATA --speed fast" "--data $tmp/none.csv" "--data README.md"; do
    : > "$FAKE_LOG"
    if bash $D/up.sh $args >/dev/null 2>&1; then fail "up.sh accepted: $args"; fi
    [ ! -s "$FAKE_LOG" ] || fail "up.sh called kubectl for bad arguments: $args"
done

echo "== the namespace helpers refuse other namespaces"
(. $D/lib.sh; rkc -n margin-watch get pods) >/dev/null 2>&1 && fail "rkc accepted -n"
(. $D/lib.sh; rkc get pods --namespace=margin-watch) >/dev/null 2>&1 && fail "rkc accepted --namespace="
(. $D/lib.sh; rkc get pods -A) >/dev/null 2>&1 && fail "rkc accepted -A"
(. $D/lib.sh; rokc_real delete pod x) >/dev/null 2>&1 && fail "rokc_real accepted delete"
(. $D/lib.sh; rokc_real apply -f x) >/dev/null 2>&1 && fail "rokc_real accepted apply"

echo "== export-session.sh refuses paths inside the repository and writes nothing"
: > "$FAKE_LOG"
for out in "$tmp/x.csv.gz" "deploy/replay/x.csv.gz" "local-data/x.csv.gz"; do
    mkdir -p "$(dirname "$out")"
    if bash $D/export-session.sh --date 2026-12-14 --symbol A01703 --out "$out" >/dev/null 2>&1; then fail "export accepted $out"; fi
done
rmdir local-data 2>/dev/null || true
[ ! -s "$FAKE_LOG" ] || fail "export called kubectl before refusing the path"
bash $D/export-session.sh --date 14-12-2026 >/dev/null 2>&1 && fail "bad date accepted"
bash $D/export-session.sh --date 2026-12-14 --symbol "A1;rm" >/dev/null 2>&1 && fail "bad symbol accepted"

echo "== down.sh deletes only the replay namespace"
: > "$FAKE_LOG"
bash $D/down.sh >/dev/null
grep -q 'delete namespace margin-watch-replay' "$FAKE_LOG" || fail "namespace not deleted"
[ "$(grep -c ' delete ' "$FAKE_LOG")" = 1 ] || fail "down.sh deleted something else"
: > "$FAKE_LOG"
FAKE_NS_MISSING=1 bash $D/down.sh >/dev/null
grep -q ' delete ' "$FAKE_LOG" && fail "down.sh deleted with no namespace"

echo "== calendar.sh opens today (weekend too) all day and closes nights"
REPLAY_TODAY=2026-12-19 bash $D/calendar.sh > "$tmp/cal.yaml"
grep -q 'date: 2026-12-19' "$tmp/cal.yaml" || fail "today missing"
grep -q 'date: 2026-12-21' "$tmp/cal.yaml" || fail "3 days expected"
[ "$(grep -c 'night: closed' "$tmp/cal.yaml")" = 3 ] || fail "nights must be closed"
grep -q 'holidays: \[\]' "$tmp/cal.yaml" || fail "holidays must be empty"
grep -q 'clock' "$tmp/cal.yaml" && fail "calendar must not move the clock"
bash $D/calendar.sh --days 0 >/dev/null 2>&1 && fail "--days 0 accepted"

echo "OK: replay scripts"
