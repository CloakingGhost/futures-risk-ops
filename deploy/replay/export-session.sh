#!/usr/bin/env bash
# 리플레이 파일 만들기(U6 D1).
#   ./deploy/replay/export-session.sh --list                         실 DB 최근 5거래일 주간장: 종목별 행 수·시각·누적거래량 점프 수(가격 없음)
#   ./deploy/replay/export-session.sh --date 2026-12-14 [--symbol A01703] [--out 경로]
#        실 DB 의 그 거래일 주간장 체결을 CSV.gz 로(기본 ../local-data/replay/<날짜>-day.csv.gz). 저장소 안 경로는 거절한다.
#   ./deploy/replay/export-session.sh --synthetic [--minutes 60] [--seed 42] --out 경로   합성 파일(첫 줄 # synthetic)
# 실 DB 는 읽기만 한다(margin-watch 의 postgres-0 에서 SELECT). 화면에는 건수·시각만 찍고 가격·수량은 찍지 않는다.
# 실제 체결 파일은 저장소·이슈·공개 게시물에 올리지 않는다(절대 규칙 3). 시험·데모는 --synthetic 만 쓴다.
set -euo pipefail
. "$(dirname "$0")/lib.sh"

mode="" date="" symbol="" out="" minutes=60 seed=42
while [ $# -gt 0 ]; do
    case "$1" in
        --list) mode=list; shift ;;
        --date) mode=export; date=${2:-}; shift 2 ;;
        --synthetic) mode=synthetic; shift ;;
        --symbol) symbol=${2:-}; shift 2 ;;
        --out) out=${2:-}; shift 2 ;;
        --minutes) minutes=${2:-}; shift 2 ;;
        --seed) seed=${2:-}; shift 2 ;;
        *) die "usage: $0 --list | --date yyyy-mm-dd [--symbol S] [--out FILE] | --synthetic [--minutes N] [--seed N] --out FILE" ;;
    esac
done
[ -n "$mode" ] || die "choose --list, --date or --synthetic"

psql_real() { # 실 DB 읽기 질의 하나. 결과는 표준 출력(CSV)
    rokc_real exec -i postgres-0 -- sh -c 'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d futures_risk_ops --csv -f -'
}

case "$mode" in
list)
    psql_real <<'SQL'
-- 최근 5거래일 주간장, 종목별: 행 수, 첫·끝 수신 시각(KST), 누적거래량 점프(앞 행 누적 + 이번 수량 ≠ 이번 누적) 수
WITH d AS (
    SELECT DISTINCT trade_date FROM tick_trade WHERE session = 'DAY' AND source IN ('KIS', 'KIS_PAPER')
    ORDER BY trade_date DESC LIMIT 5
), t AS (
    SELECT t.trade_date, i.symbol, t.received_at, t.acc_volume, t.qty,
           lag(t.acc_volume) OVER (PARTITION BY t.trade_date, i.symbol ORDER BY t.acc_volume) AS prev
    FROM tick_trade t JOIN instrument i ON i.id = t.instrument_id
    WHERE t.session = 'DAY' AND t.source IN ('KIS', 'KIS_PAPER') AND t.trade_date IN (SELECT trade_date FROM d)
)
SELECT trade_date, symbol, count(*) AS rows,
       to_char(min(received_at) AT TIME ZONE 'Asia/Seoul', 'HH24:MI:SS') AS first_kst,
       to_char(max(received_at) AT TIME ZONE 'Asia/Seoul', 'HH24:MI:SS') AS last_kst,
       count(*) FILTER (WHERE prev IS NOT NULL AND prev + qty <> acc_volume) AS volume_jumps
FROM t GROUP BY trade_date, symbol ORDER BY trade_date DESC, rows DESC;
SQL
    ;;
export)
    [[ "$date" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || die "--date must be yyyy-mm-dd"
    [ -z "$symbol" ] || [[ "$symbol" =~ ^[A-Z0-9]{1,12}$ ]] || die "--symbol must be A-Z0-9"
    if [ -z "$out" ]; then
        common=$(cd "$ROOT" && cd "$(git rev-parse --git-common-dir)/.." && pwd -P)
        out="$(dirname "$common")/local-data/replay/$date-day.csv.gz"
        mkdir -p "$(dirname "$out")"
    fi
    case "$out" in *.csv.gz) ;; *) die "--out must end with .csv.gz" ;; esac
    [ -d "$(dirname "$out")" ] || die "folder does not exist: $(dirname "$out")"
    if inside_repo "$out"; then die "refusing to write real trades inside the repository (rule 3): $out"; fi
    if [ -z "$symbol" ]; then # 그날 행이 가장 많은 종목
        symbol=$(printf "SELECT i.symbol FROM tick_trade t JOIN instrument i ON i.id = t.instrument_id WHERE t.trade_date = '%s' AND t.session = 'DAY' AND t.source IN ('KIS', 'KIS_PAPER') GROUP BY i.symbol ORDER BY count(*) DESC LIMIT 1;\n" "$date" \
            | psql_real | sed -n 2p | tr -d '\r')
        [ -n "$symbol" ] || die "no day-session trades on $date"
    fi
    tmp="$out.part"
    trap 'rm -f "$tmp"' EXIT
    {
        printf '# symbol=%s\n# exported from the real DB: trade_date=%s session=DAY. Real market data: keep outside the repository.\n' "$symbol" "$date"
        printf "SELECT (extract(epoch FROM t.received_at) * 1000)::bigint AS received_ms,
       to_char(t.traded_at AT TIME ZONE 'Asia/Seoul', 'HH24MISS') AS bsop_hour,
       t.price, t.qty, t.acc_volume, t.open_interest, t.theoretical_price, t.market_basis, t.disparity_rate
FROM tick_trade t JOIN instrument i ON i.id = t.instrument_id
WHERE t.trade_date = '%s' AND t.session = 'DAY' AND t.source IN ('KIS', 'KIS_PAPER') AND i.symbol = '%s'
ORDER BY t.received_at, t.acc_volume;\n" "$date" "$symbol" | psql_real | tr -d '\r'
    } | gzip -c > "$tmp"
    rows=$(gzip -dc "$tmp" | grep -vc '^#')
    [ "$rows" -gt 1 ] || die "no rows for $symbol on $date"
    mv "$tmp" "$out"
    trap - EXIT
    echo "exported $((rows - 1)) rows ($symbol, $date day session) to $out"
    ;;
synthetic)
    [ -n "$out" ] || die "--synthetic needs --out"
    [[ "$minutes" =~ ^[0-9]+$ && "$seed" =~ ^[0-9]+$ ]] || die "--minutes and --seed must be whole numbers"
    [ -d "$(dirname "$out")" ] || die "folder does not exist: $(dirname "$out")"
    abs="$(cd "$(dirname "$out")" && pwd)/$(basename "$out")"
    command -v cygpath >/dev/null 2>&1 && abs=$(cygpath -m "$abs")
    "$ROOT/gradlew" -q -p "$ROOT" :replayer:synthesize --args="--out=$abs --minutes=$minutes --seed=$seed"
    ;;
esac
