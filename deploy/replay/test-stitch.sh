#!/usr/bin/env bash
# stitch.py 시험(합성 파일만, 클러스터 없음). deploy/replay/check.sh 가 부른다.
set -euo pipefail
cd "$(dirname "$0")/../.."
. deploy/replay/lib.sh
py=$(pick_python)
fail() { echo "FAIL: $*" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
H=received_ms,bsop_hour,price,qty,acc_volume,open_interest,theoretical_price,market_basis,disparity_rate
printf '# synthetic\n# symbol=A01612\n%s\n1000,090000,400.05,2,2,100,,,\n1100,090001,400.10,1,3,100,,,\n1500,153500,400.10,4,7,100,,,\n' "$H" | gzip -c > "$tmp/a.csv.gz"
printf '# synthetic\n# symbol=A01703\n%s\n9000000,084500,401.00,5,5,90,,,\n9000300,084501,401.05,2,7,90,,,\n' "$H" | gzip -c > "$tmp/b.csv.gz"
out="$tmp/out/joined.csv.gz"; mkdir -p "$tmp/out"
"$py" deploy/replay/stitch.py --out "$out" --until 153400 "$tmp/a.csv.gz" "$tmp/b.csv.gz" >/dev/null
body=$(gzip -dc "$out" | grep -v '^#' | tail -n +2)
expected='1000,090000,400.05,2,2,100,,,
1100,090001,400.10,1,3,100,,,
2100,084500,401.00,5,8,90,,,
2400,084501,401.05,2,10,90,,,'
[ "$(printf '%s' "$body" | tr -d '\r')" = "$expected" ] || { echo "$body"; fail "stitch output"; }
# 위 기대값: --until 로 15:35 행을 뺐고, 두 번째 파일은 앞 끝(1100) + 1초에 붙고 누적거래량은 앞 끝 3 에 이번 수량 5 를 더한 8 부터 이어진다
gzip -dc "$out" | head -1 | grep -q '^# symbol=A01612$' || fail "symbol header"
rc=0; "$py" deploy/replay/stitch.py --out "$PWD/deploy/replay/x.csv.gz" "$tmp/a.csv.gz" >/dev/null 2>&1 || rc=$?
[ "$rc" = 3 ] || fail "must refuse to write inside the repository (got $rc)"
[ ! -e deploy/replay/x.csv.gz ] || fail "wrote inside the repository"
echo "OK: stitch"
