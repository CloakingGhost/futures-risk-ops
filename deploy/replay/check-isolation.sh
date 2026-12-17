#!/usr/bin/env bash
# 리플레이가 실데이터와 섞이지 않았는지 읽기만 해서 확인한다(U6 S6·S9). 하나라도 실패하면 종료 코드 1.
#   ./deploy/replay/check-isolation.sh            리플레이를 띄운 뒤(S6). 실패하면 장애 주입을 시작하지 않는다
#   ./deploy/replay/check-isolation.sh --after    장애 연습 뒤(S9). 위에 더해 PC 쪽 응답기·실행기 기록도 본다
# 값(가격·비밀번호)은 출력하지 않는다. 건수·이름만.
set -euo pipefail
. "$(dirname "$0")/lib.sh"

after=0
case "${1:-}" in
    "") ;;
    --after) after=1 ;;
    *) die "usage: $0 [--after]" ;;
esac

failed=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; failed=1; }
warned=0
warn() { echo "WARN $*"; warned=1; }

count_sql() { # $1: 네임스페이스 함수(rkc|rokc_real), $2: SQL → 숫자 하나
    "$1" exec -i postgres-0 -- sh -c 'psql -X -q -t -A -U "$POSTGRES_USER" -d futures_risk_ops -f -' <<<"$2" | tr -d '\r '
}

PY=$(pick_python)

prom() { # PromQL → 결과 JSON
    local q
    q=$("$PY" -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$1")
    ckc get --raw "$PROM/api/v1/query?query=$q"
}

# 1. 실 DB 에 리플레이 행이 없다
n=$(count_sql rokc_real "SELECT count(*) FROM tick_trade WHERE source = 'REPLAY';")
[ "$n" = 0 ] && ok "real DB has no REPLAY rows" || bad "real DB has $n REPLAY rows"

# 2. 리플레이 DB 에는 리플레이 행만 있다
n=$(count_sql rkc "SELECT count(*) FROM tick_trade WHERE source <> 'REPLAY';")
[ "$n" = 0 ] && ok "replay DB has only REPLAY rows" || bad "replay DB has $n non-REPLAY rows"
n=$(count_sql rkc "SELECT count(*) FROM tick_trade WHERE source = 'REPLAY';")
[ "${n:-0}" -gt 0 ] && ok "replay DB is receiving ($n rows)" || bad "replay DB has no REPLAY rows yet"

# 3. 리플레이 네임스페이스에 KIS Secret 이 없다
if rkc get secret kis-credentials >/dev/null 2>&1; then bad "kis-credentials exists in $REPLAY_NS"; else ok "no KIS secret in $REPLAY_NS"; fi

# 4. 네트워크: 리플레이 파드에서 실데이터 DB·밖으로 못 나가고, 같은 네임스페이스는 된다(bash /dev/tcp, 3초)
probe() {
    rkc exec deployment/replayer -- bash -c "timeout 3 bash -c 'exec 3<>/dev/tcp/$1/$2' 2>/dev/null && echo open || echo closed" | tr -d '\r'
}
[ "$(probe toxiproxy 5432)" = open ] && ok "same namespace reachable (toxiproxy:5432)" || bad "same namespace not reachable; network check is not meaningful"
# [계획 V2] 2026-12-16 S6: 이 클러스터는 NetworkPolicy 를 시행하지 않는다(k3s 컨트롤러는 떠 있으나 파드 방화벽 체인이 없다).
#   사용자 결정(A)으로 망이 열려 있는 것은 '알려진 예외'(WARN)로 두고, 대신 아래 4-1 의 비밀값 조건을 실패 조건으로 본다.
#   시행되게 고치면 REPLAY_REQUIRE_NETPOL=1 로 다시 실패 조건으로 돌린다(docs/history/open-items.md).
net_gap() { if [ "${REPLAY_REQUIRE_NETPOL:-0}" = 1 ]; then bad "$*"; else warn "$* (known gap: NetworkPolicy not enforced on this cluster, see open-items)"; fi; }
[ "$(probe postgres.margin-watch.svc.cluster.local 5432)" = closed ] && ok "real postgres blocked" || net_gap "real postgres is reachable from $REPLAY_NS"
[ "$(probe 1.1.1.1 443)" = closed ] && ok "internet blocked" || net_gap "internet is reachable from $REPLAY_NS"

# 4-1. 망이 열려 있어도 실데이터에 닿을 열쇠가 없다: 리플레이 네임스페이스의 Secret 은 자체 DB 비밀번호와 helm 기록뿐
others=$(rkc get secret -o name | sed 's#^secret/##' | grep -vE '^(postgres-credentials|sh\.helm\.release\.v1\..*)$' | tr '\n' ' ' || true)
[ -z "${others// /}" ] && ok "replay namespace holds only its own DB secret and release records" || bad "unexpected secrets in $REPLAY_NS: $others"

# 5. 지표는 리플레이 네임스페이스 라벨로 들어온다
r=$(prom 'count(collector_ws_state{namespace="margin-watch-replay"})')
grep -q '"value"' <<<"$r" && ok "replay metrics carry namespace=$REPLAY_NS" || bad "no replay collector metrics in Prometheus"

# 6. 리플레이 알람은 Replay* 이름뿐이고 Slack 으로 가지 않는다(Alertmanager 수신자가 null)
r=$(prom 'count by (alertname) (ALERTS{alertstate="firing", namespace="margin-watch-replay", alertname!~"Replay.*"})')
grep -q '"value"' <<<"$r" && bad "a non-Replay alert fires on replay metrics: $(grep -o '"alertname":"[^"]*"' <<<"$r" | sort -u | tr '\n' ' ')" \
    || ok "no real alert fires on replay metrics"
am=$(ckc get --raw "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-alertmanager:9093/proxy/api/v2/alerts?active=true")
bad_recv=$("$PY" -c '
import json, sys
alerts = json.loads(sys.argv[1])
print(sum(1 for a in alerts if a["labels"].get("alertname", "").startswith("Replay")
          and any(r.get("name") != "null" for r in a.get("receivers", []))))
' "$am" | tr -d '\r')
[ "$bad_recv" = 0 ] && ok "Replay* alerts go to the null receiver only" || bad "$bad_recv Replay* alerts have a non-null receiver"

# 7. 실 규칙은 그대로(리플레이 규칙은 리플레이 네임스페이스에만)
if ckc get prometheusrule -n "$REAL_NS" -o name 2>/dev/null | grep -q replay; then bad "replay rules found in $REAL_NS"; else ok "no replay rules in $REAL_NS"; fi

# 8. (--after) PC 쪽: 실 응답기는 Replay* 를 조사하지 않았고, 실행기에는 리플레이 요청이 없다
if [ "$after" = 1 ]; then
    base="${LOCALAPPDATA:-$HOME/AppData/Local}/margin-watch"
    command -v cygpath >/dev/null 2>&1 && base=$(cygpath -u "$base")
    # 기록 파일(.log·.jsonl·.json·.md)만 본다. 파이썬 가상환경(venv, 파일 수천 개)은 기록이 아니라 뺀다
    # (2026-12-16 사용자 요청: 전체 검색이 2분 넘게 걸렸다). 찾은 것이 없을 때 grep 의 종료 코드 1 로 멈추지 않게 || true.
    hits=$({ grep -rl --exclude-dir=venv --exclude-dir=.venv --exclude-dir=__pycache__ \
        --include='*.log' --include='*.jsonl' --include='*.json' --include='*.md' \
        'Replay' "$base/responder" "$base/actions" 2>/dev/null || true; } | { grep -v '/replay/' || true; } | wc -l | tr -d ' ')
    [ "$hits" = 0 ] && ok "real responder/executor files mention no Replay* alert" || bad "$hits real responder/executor files mention Replay"
fi

[ "$failed" = 0 ] && { [ "$warned" = 0 ] && echo "isolation OK" || echo "isolation OK with known gaps (WARN above)"; } || { echo "isolation FAILED: stop here, run ./deploy/replay/down.sh"; exit 1; }
