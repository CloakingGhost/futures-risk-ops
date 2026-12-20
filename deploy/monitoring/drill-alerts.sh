#!/usr/bin/env bash
# 알람 비상벨 시험: 마진워치 알람 8개의 이름으로 짧은 시험 알람을 Alertmanager 에 넣어 Slack 까지 가는지 본다. 실제 장애는 내지 않는다.
#
#   ./deploy/monitoring/drill-alerts.sh            # 확인만(아무것도 보내지 않는다): 규칙이 보는 지표가 실제로 있는지
#   ./deploy/monitoring/drill-alerts.sh --send     # 확인한 뒤 시험 알람 8개를 보낸다(Slack 에 발생 8 + 해소 8)
#   ./deploy/monitoring/drill-alerts.sh --send --only DbConnectionsHigh   # 하나만(발생 1 + 해소 1). 응답기 시험(U4)용
#
# 보내는 알람: alertname 은 규칙 파일에서 읽고, job=drill, 요약에 [시험]. 2분 뒤 끝난다.
# 해소 알림은 Alertmanager 의 group_interval(5분) 때문에 첫 알림에서 최대 5분쯤 뒤에 나간다. 그래서 전체 약 6~7분 걸린다.
# 판정: Alertmanager 의 Slack 전송 카운터가 정확히 +16(발생 8, 해소 8, --only 면 +2), 실패 +0. 채널에 보이는지는 사람이 확인한다.
# --only 의 이름은 규칙 파일의 8개 중 하나여야 한다. 진짜 알람 확인은 --only 여도 8개 모두 본다(카운터가 섞이지 않게).
# 시작 전에 같은 이름의 진짜 알람이 울리고 있으면 카운터가 섞이므로 보내지 않는다.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/../.."

CONTEXT=k3d-margin-watch
RULES="${DRILL_RULES:-deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml}"
POLL_SECONDS="${DRILL_POLL_SECONDS:-15}"
MAX_POLLS="${DRILL_MAX_POLLS:-40}"     # 15초 x 40 = 10분
SEND=0
ONLY=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --send) SEND=1; shift ;;
        --only) [ "$#" -ge 2 ] && [ -n "$2" ] || { echo "ERROR: --only needs an alert name" >&2; exit 1; }; ONLY="$2"; shift 2 ;;
        --context) [ "$#" -ge 2 ] || { echo "ERROR: --context needs a value" >&2; exit 1; }; CONTEXT="$2"; shift 2 ;;
        *) echo "ERROR: unknown option: $1" >&2; exit 1 ;;
    esac
done
die() {
    echo "ERROR: $*" >&2
    exit 1
}
command -v kubectl >/dev/null 2>&1 || die "'kubectl' is not in PATH"
[ -f "$RULES" ] || die "$RULES not found"

PROM=/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy
AM=/api/v1/namespaces/monitoring/services/kube-prometheus-stack-alertmanager:9093/proxy
AM_POD=alertmanager-kube-prometheus-stack-alertmanager-0
kc() { kubectl --context "$CONTEXT" --request-timeout=30s "$@"; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# 규칙 파일에서 '이름 심각도' 8줄
tr -d '\r' < "$RULES" | awk '$1 == "-" && $2 == "alert:" {name = $3} $1 == "severity:" && name != "" {print name, $2; name = ""}' | awk '!seen[$0]++' > "$tmp/alerts.txt"  # ① 은 규칙이 둘이라 한 번만
[ "$(wc -l < "$tmp/alerts.txt" | tr -d ' ')" = 8 ] || die "expected 8 alerts with a severity in $RULES"
# 보낼 목록: 전부, 또는 --only 하나
if [ -n "$ONLY" ]; then
    [[ "$ONLY" =~ ^[A-Za-z0-9]+$ ]] || die "--only takes an alert name such as DbConnectionsHigh"
    awk -v n="$ONLY" '$1 == n' "$tmp/alerts.txt" > "$tmp/send-list.txt"
    [ -s "$tmp/send-list.txt" ] || die "--only $ONLY is not one of the alerts in $RULES"
else
    cp "$tmp/alerts.txt" "$tmp/send-list.txt"
fi
COUNT="$(wc -l < "$tmp/send-list.txt" | tr -d ' ')"
EXPECT=$((COUNT * 2))   # 발생 + 해소

# 규칙이 보는 지표: 주석과 annotations 를 뺀 expr 안의 지표 이름
tr -d '\r' < "$RULES" | awk '
    /^ *#/ {next}
    $1 == "expr:" {on = 1}
    $1 == "for:" || $1 == "labels:" || $1 == "annotations:" {on = 0}
    on' | grep -oE '\b(collector|node|hikaricp|kube)_[a-z_]+' | sort -u > "$tmp/metrics.txt"
[ -s "$tmp/metrics.txt" ] || die "no metric names found in $RULES"

echo "== metrics used by the rules exist in Prometheus"
missing=0
while read -r m; do
    kc get --raw "$PROM/api/v1/query?query=count%20by%20(job)%20($m)" < /dev/null > "$tmp/q.json" || die "cannot query Prometheus (is Docker running?)"
    grep -q '"status":"success"' "$tmp/q.json" || die "Prometheus rejected the query for $m"
    if grep -q '"result":\[\]' "$tmp/q.json"; then
        echo "MISSING $m"
        missing=$((missing + 1))
    else
        echo "OK      $m ($({ grep -oE '"job":"[^"]*"' "$tmp/q.json" || true; } | cut -d'"' -f4 | sort -u | paste -sd, -))"
    fi
done < "$tmp/metrics.txt"
[ "$missing" = 0 ] || die "$missing metric(s) missing: the rules that use them can never fire"

counters() { # 출력: '보낸 수 실패 수' (Slack)
    kc get --raw "$AM/metrics" < /dev/null | tr -d '\r' | awk '
        /^alertmanager_notifications_total\{[^}]*integration="slack"/ {s += $NF; seen = 1}
        /^alertmanager_notifications_failed_total\{[^}]*integration="slack"/ {f += $NF}
        END {if (!seen) exit 1; print s + 0, f + 0}'
}
read -r sent0 failed0 <<< "$(counters)" || true
[ -n "${sent0:-}" ] || die "cannot read the Slack counters of Alertmanager"
echo "== slack counters before: sent $sent0, failed $failed0"

kc get --raw "$AM/api/v2/alerts?active=true" < /dev/null > "$tmp/active.json" || die "cannot read active alerts"
while read -r name _; do
    if grep -q "\"alertname\":\"$name\"" "$tmp/active.json"; then die "$name is already firing: look at it first, then run the drill"; fi
done < "$tmp/alerts.txt"

if [ "$SEND" != 1 ]; then
    echo "check only: nothing was sent (use --send after telling whoever reads the Slack channel)"
    exit 0
fi

starts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
ends="$(date -u -d '+2 minutes' +%Y-%m-%dT%H:%M:%SZ)"
# 시작 시각도 넣는다. 끝 시각만 주면 Alertmanager 가 startsAt 을 endsAt 으로 채워(시작이 2분 뒤로 기록된다)
# 응답기의 게시 지연·첫 보고 시간 계산이 틀어진다(2026-12-12 U4 S8 첫 시험에서 확인)
# 파드 안 amtool 로 넣는다. `kubectl create --raw` 는 Content-Type 을 붙이지 않아 Alertmanager 가 415 로 거절했다(2026-12-01 확인).
# 이름과 심각도는 영문·숫자뿐이어야 한다(스크립트에 그대로 들어간다)
{
    echo 'set -e'
    while read -r name severity; do
        [[ "$name $severity" =~ ^[A-Za-z0-9]+\ [a-z]+$ ]] || die "unexpected alert name or severity in $RULES"
        printf "amtool --alertmanager.url=http://127.0.0.1:9093 --no-version-check alert add alertname=%s job=drill severity=%s --start=%s --end=%s --annotation='summary=\"[시험] %s\"' --annotation='description=\"알람 전달 시험이다. 실제 장애가 아니며 몇 분 뒤 해소 알림이 온다.\"'\n" \
            "$name" "$severity" "$starts" "$ends" "$name"
    done < "$tmp/send-list.txt"
} > "$tmp/send.sh"
echo "== sending $COUNT drill alert(s) at $(TZ=KST-9 date '+%Y-%m-%d %H:%M:%S') KST"
kc -n monitoring exec -i "$AM_POD" -c alertmanager -- sh -s < "$tmp/send.sh" || die "Alertmanager rejected the drill alerts"

for _ in $(seq 1 "$MAX_POLLS"); do
    sleep "$POLL_SECONDS"
    read -r sent failed <<< "$(counters)" || true
    echo "$(TZ=KST-9 date '+%H:%M:%S') sent +$((sent - sent0)), failed +$((failed - failed0))"
    [ "$failed" = "$failed0" ] || die "Slack delivery failed: see 'kubectl -n monitoring logs alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager'"
    [ $((sent - sent0)) -lt "$EXPECT" ] || break
done
[ $((sent - sent0)) -eq "$EXPECT" ] || die "expected +$EXPECT notifications ($COUNT firing, $COUNT resolved), got +$((sent - sent0))"
echo "OK: +$EXPECT sent, 0 failed. Now check that the channel shows these names, each with its resolved message:"
cut -d' ' -f1 "$tmp/send-list.txt" | sed 's/^/  /'
