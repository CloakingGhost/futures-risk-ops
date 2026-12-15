#!/usr/bin/env bash
# 리플레이 알람 규칙 사본 만들기(U6). 실데이터 규칙 파일에서 만들어 둘이 어긋나지 않게 한다.
#
#   ./deploy/replay/rules.sh --disk-threshold-bytes <N>             # PrometheusRule(YAML)를 stdout 으로
#   ./deploy/replay/rules.sh --disk-threshold-bytes <N> --groups    # promtool 형식(groups:)만(시험용)
#
# 바꾸는 것(이것 말고는 실데이터 규칙과 같다. test-rules.sh 가 되돌려 대조한다):
#   - 알람 이름 앞에 Replay        → Alertmanager 의 Slack 경로(이름 8개 정확히 일치)에 걸리지 않아 #alerts 로 안 간다.
#                                     실 응답기(responder.yaml 의 alerts 8개)도 보지 않는다
#   - namespace="margin-watch"    → namespace="margin-watch-replay"
#   - 그룹 이름 앞에 replay.
#   - labels 에 env: replay
#   - summary 앞에 [리플레이]
#   - ⑤ 디스크 기준 48e9          → --disk-threshold-bytes(up.sh 가 '지금 노드 사용량 + 1GB' 로 준다). 노드 지표라 실데이터와 같은
#                                     디스크를 본다. 기준을 낮춘 사본은 리플레이 이름으로만 울린다
# 실데이터 규칙의 for·식은 그대로 둔다(평가 때 for 를 줄일지는 U7 에서 정한다).
set -euo pipefail

cd "$(dirname "$0")/../.."
RULES="${RULES:-deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml}"
REPLAY_NS=margin-watch-replay

fail() {
    echo "FAIL: $*" >&2
    exit 2
}

threshold=""
groups_only=0
while [ $# -gt 0 ]; do
    case "$1" in
        --disk-threshold-bytes) threshold="${2:-}"; shift 2 ;;
        --groups) groups_only=1; shift ;;
        -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
        *) fail "unknown option: $1" ;;
    esac
done
[[ "$threshold" =~ ^[0-9]+$ ]] || fail "--disk-threshold-bytes must be a whole number of bytes"
[ -f "$RULES" ] || fail "$RULES not found"
grep -q ') > 48e9$' "$RULES" || fail "disk rule threshold '> 48e9' not found in $RULES (rule changed? update rules.sh)"

transform() {
    # 주석 줄은 버린다. labels: 다음 줄과 같은 들여쓰기로 env: replay 를 넣는다
    awk -v ns="$REPLAY_NS" -v thr="$threshold" '
        /^[[:space:]]*#/ { next }
        /^[[:space:]]*$/ { next }
        {
            line = $0
            gsub(/namespace="margin-watch"/, "namespace=\"" ns "\"", line)
            sub(/- name: margin-watch\./, "- name: replay.margin-watch.", line)
            sub(/- alert: /, "- alert: Replay", line)
            sub(/\) > 48e9$/, ") > " thr, line)
            sub(/summary: "/, "summary: \"[리플레이] ", line)
            print line
            if (line ~ /^[[:space:]]+labels:$/) { pending = 1; next }
            if (pending) {
                match(line, /^[[:space:]]+/)
                printf "%senv: replay\n", substr(line, 1, RLENGTH)
                pending = 0
            }
        }
    ' "$RULES"
}

if [ "$groups_only" = 1 ]; then
    transform
    exit 0
fi

cat <<EOF
# deploy/replay/rules.sh 가 만든 리플레이 규칙 사본. 손으로 고치지 않는다. 리플레이 네임스페이스와 함께 지워진다.
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: margin-watch-replay-rules
  namespace: $REPLAY_NS
  labels:
    app.kubernetes.io/part-of: margin-watch-replay
spec:
EOF
transform | sed 's/^/  /'
