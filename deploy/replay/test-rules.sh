#!/usr/bin/env bash
# rules.sh 시험(U6). 클러스터를 건드리지 않는다. promtool 은 Docker 로 돈다(deploy/monitoring/check.sh 와 같은 이미지).
#   1) 사본에서 리플레이 표시(이름·네임스페이스·그룹·env·[리플레이]·디스크 기준)만 되돌리면 실데이터 규칙(주석·빈 줄 뺌)과 같다
#   2) promtool check rules, promtool test rules(tests/replay.rules.test.yaml)
#   3) PrometheusRule 출력의 이름이 모두 Replay 로 시작하고 Slack 경로의 이름과 겹치지 않는다
#   4) 잘못된 인자는 거절한다
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$(pwd -W 2>/dev/null || pwd)"
RULES=deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml
PROMTOOL_IMAGE=prom/prometheus:v3.0.1

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

tmp="$(mktemp -d -p deploy/replay .test-rules.XXXXXX)"
trap 'rm -rf "$tmp"' EXIT

echo "== rules.sh: reverse the replay marks and compare with the real rules"
bash deploy/replay/rules.sh --disk-threshold-bytes 3000000000 --groups > "$tmp/replay.rules.yaml"
sed -e 's/namespace="margin-watch-replay"/namespace="margin-watch"/g' \
    -e 's/- name: replay\.margin-watch\./- name: margin-watch./' \
    -e 's/- alert: Replay/- alert: /' \
    -e 's/) > 3000000000$/) > 48e9/' \
    -e 's/summary: "\[리플레이\] /summary: "/' \
    -e '/^[[:space:]]*env: replay$/d' "$tmp/replay.rules.yaml" > "$tmp/back.yaml"
grep -v -E '^[[:space:]]*(#|$)' "$RULES" > "$tmp/real.yaml"
diff -u "$tmp/real.yaml" "$tmp/back.yaml" || fail "replay rules differ from the real rules beyond the replay marks"
n_real="$(grep -c -- '- alert: ' "$tmp/real.yaml")"
n_env="$(grep -c 'env: replay' "$tmp/replay.rules.yaml")"
[ "$n_real" = "$n_env" ] || fail "every replay alert needs env: replay ($n_env of $n_real)"
if grep -q 'namespace="margin-watch"' "$tmp/replay.rules.yaml"; then fail "replay rules still select namespace=\"margin-watch\""; fi

echo "== promtool check/test (replay copy)"
cp deploy/replay/tests/replay.rules.test.yaml "$tmp/"
# promtool 컨테이너는 nobody 로 돈다. 리눅스의 mktemp -d 는 0700 이라 읽지 못하므로 읽기 권한을 준다(CI, 2026-12-15)
chmod a+rx "$tmp" && chmod a+r "$tmp"/*
MSYS_NO_PATHCONV=1 docker run --rm -v "$ROOT:/work" -w "/work/$tmp" --entrypoint promtool "$PROMTOOL_IMAGE" check rules replay.rules.yaml
MSYS_NO_PATHCONV=1 docker run --rm -v "$ROOT:/work" -w "/work/$tmp" --entrypoint promtool "$PROMTOOL_IMAGE" test rules replay.rules.test.yaml

echo "== PrometheusRule: names, namespace, no overlap with the Slack route"
bash deploy/replay/rules.sh --disk-threshold-bytes 3000000000 > "$tmp/rule.yaml"
grep -q '^kind: PrometheusRule$' "$tmp/rule.yaml" || fail "no PrometheusRule"
grep -q '^  namespace: margin-watch-replay$' "$tmp/rule.yaml" || fail "PrometheusRule is not in margin-watch-replay"
route="$(grep -o 'alertname =~ "[^"]*"' deploy/monitoring/kube-prometheus-stack-values.yaml | cut -d'"' -f2)"
[ -n "$route" ] || fail "cannot read the Slack route matcher"
while read -r name; do
    case "$name" in Replay*) ;; *) fail "replay alert '$name' does not start with Replay" ;; esac
    if printf '%s' "$name" | grep -qxE "$route"; then fail "replay alert '$name' matches the Slack route"; fi
done < <(grep -o -- '- alert: [A-Za-z]*' "$tmp/rule.yaml" | awk '{print $3}')

echo "== rules.sh: bad arguments are refused"
if bash deploy/replay/rules.sh > /dev/null 2>&1; then fail "missing threshold was accepted"; fi
if bash deploy/replay/rules.sh --disk-threshold-bytes 4e9 > /dev/null 2>&1; then fail "non-integer threshold was accepted"; fi
if bash deploy/replay/rules.sh --disk-threshold-bytes 1 --bogus > /dev/null 2>&1; then fail "unknown option was accepted"; fi

echo "OK: replay rules"
