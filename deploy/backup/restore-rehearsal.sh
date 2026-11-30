#!/usr/bin/env bash
# 복원 연습: PC 에 있는 덤프를 별도 네임스페이스(restore-check)의 새 postgres 에 복원하고 테이블 5개의 행 수를 실서버와 비교한다.
#
#   ./deploy/backup/restore-rehearsal.sh --dump <PC 의 덤프 파일>
#   ./deploy/backup/restore-rehearsal.sh --dump <파일> --inject-mismatch   # 복원본에서 한 행을 지워 실패하는지 본다
#
# 지키는 것
#   - 만들고 지우는 네임스페이스는 restore-check 하나다. 다른 이름을 주면 거절하고, 이미 있으면(다른 실행이 남긴 것) 건드리지 않고 끝낸다.
#   - 실서버(margin-watch)에는 읽기 전용 세션으로 행 수만 묻는다. 실서버의 Secret 도 쓰지 않는다(연습용 계정은 그때 만든 무작위 합성값).
#   - 끝나면(성공·실패 모두) restore-check 를 지우고, 지워졌는지 확인한다.
#   - 원본이 움직이지 않는 장 닫힌 시간에, 그때 새로 만든 백업으로 한다. 시작과 끝의 원본 행 수가 다르면 비교할 수 없으므로 실패다.
# 종료 코드: 0 행 수가 모두 같음 / 1 그 밖(행 수가 다름 포함)
set -euo pipefail
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/../.."
CONTEXT=k3d-margin-watch
SOURCE_NS=margin-watch
RESTORE_NS=restore-check
DB=futures_risk_ops
TABLES="tick_trade tick_quote daily_bar instrument flyway_schema_history"
DUMP=""
NS_ARG="$RESTORE_NS"
INJECT=0

die() {
    echo "ERROR: $*" >&2
    exit 1
}
need() { [ "$#" -ge 2 ] || die "option $1 needs a value"; }
while [ "$#" -gt 0 ]; do
    case "$1" in
        --dump) need "$@"; DUMP="$2"; shift 2 ;;
        --namespace) need "$@"; NS_ARG="$2"; shift 2 ;;
        --context) need "$@"; CONTEXT="$2"; shift 2 ;;
        --inject-mismatch) INJECT=1; shift ;;
        *) die "unknown option: $1" ;;
    esac
done
[ "$NS_ARG" = "$RESTORE_NS" ] || die "refusing namespace '$NS_ARG': rehearsals run only in '$RESTORE_NS'"
[ -n "$DUMP" ] || die "--dump is required"
if command -v cygpath >/dev/null 2>&1; then DUMP="$(cygpath -u "$DUMP")"; fi
[ -s "$DUMP" ] || die "dump file is missing or empty"
command -v kubectl >/dev/null 2>&1 || die "'kubectl' is not in PATH"
command -v helm >/dev/null 2>&1 || die "'helm' is not in PATH"

kc() { kubectl --context "$CONTEXT" "$@"; }
rk() { kubectl --context "$CONTEXT" -n restore-check "$@"; }   # 쓰기는 모두 이 함수로만 한다(이름을 변수로 두지 않는다)

# 행 수 질의. 값(가격 등)은 읽지 않는다. 출력: '테이블 행수' 5줄
SQL=""
for t in $TABLES; do
    SQL="$SQL${SQL:+ union all }select '$t', count(*) from public.$t"
done
counts() { # counts 네임스페이스 : 읽기 전용 세션으로 센다
    kc -n "$1" exec postgres-0 -- sh -c \
        "PGOPTIONS='-c default_transaction_read_only=on' psql -X -v ON_ERROR_STOP=1 -At -F ' ' -U \"\$POSTGRES_USER\" -d $DB -c \"$SQL\"" \
        < /dev/null | tr -d '\r' | sort
}

existing="$(kc get namespace "$RESTORE_NS" --ignore-not-found -o name)" || die "cannot reach the cluster (is Docker running?)"
[ -z "$existing" ] || die "namespace $RESTORE_NS already exists; check what is in it and delete it yourself before a rehearsal"

tmp="$(mktemp -d)"
created=0
cleanup() {
    rc=$?
    trap - EXIT
    rm -rf "$tmp"
    if [ "$created" = 1 ]; then
        echo "deleting namespace $RESTORE_NS"
        kc delete namespace restore-check --wait=true --timeout=180s >/dev/null || true
        left="$(kc get namespace restore-check --ignore-not-found -o name)" || left=unknown
        if [ -n "$left" ]; then
            echo "ERROR: namespace $RESTORE_NS is still there; delete it by hand" >&2
            [ "$rc" != 0 ] || rc=1
        else
            echo "namespace $RESTORE_NS is gone"
        fi
    fi
    exit "$rc"
}
trap cleanup EXIT

counts "$SOURCE_NS" > "$tmp/before.txt" || die "cannot count rows in the source database"
[ "$(wc -l < "$tmp/before.txt" | tr -d ' ')" = 5 ] || die "expected 5 tables in the source database"

started="$(date +%s)"
kc create namespace restore-check >/dev/null
created=1
# 연습용 계정: 실서버와 다른 무작위 합성값. 화면·인자에 나오지 않고 파이프로만 흐른다
rand() { od -An -N16 -tx1 /dev/urandom | tr -d ' \n'; }
printf 'apiVersion: v1\nkind: Secret\nmetadata: {name: postgres-credentials}\nstringData:\n  POSTGRES_USER: "r%s"\n  POSTGRES_PASSWORD: "%s"\n' \
    "$(rand)" "$(rand)" | rk apply -f - >/dev/null
helm install postgres deploy/helm/postgres --kube-context "$CONTEXT" -n restore-check >/dev/null
rk rollout status statefulset/postgres --timeout=180s >/dev/null || die "rehearsal postgres did not become ready"
# 데이터 폴더를 처음 만드는 동안 뜨는 임시 서버도 파드 안 소켓의 pg_isready 에는 응답한다. 임시 서버는 TCP 를 열지 않으므로 TCP 로 기다린다
for _ in $(seq 1 60); do
    if rk exec postgres-0 -- pg_isready -h 127.0.0.1 -q < /dev/null; then up=1; break; fi
    sleep 1
done
[ "${up:-0}" = 1 ] || die "rehearsal postgres does not accept TCP connections"
ready="$(date +%s)"
rk exec -i postgres-0 -- sh -c "pg_restore --no-owner --exit-on-error -U \"\$POSTGRES_USER\" -d $DB" < "$DUMP" || die "pg_restore failed"
restored="$(date +%s)"
echo "restore time: postgres ready $((ready - started))s, pg_restore $((restored - ready))s, total $((restored - started))s"

if [ "$INJECT" = 1 ]; then
    echo "injecting a mismatch: deleting one row from the restored tick_trade"
    rk exec postgres-0 -- sh -c \
        "psql -X -v ON_ERROR_STOP=1 -q -U \"\$POSTGRES_USER\" -d $DB -c 'delete from public.tick_trade where ctid = (select ctid from public.tick_trade limit 1)'" < /dev/null
fi

counts restore-check > "$tmp/restored.txt" || die "cannot count rows in the restored database"
counts "$SOURCE_NS" > "$tmp/after.txt" || die "cannot count rows in the source database"
[ "$(wc -l < "$tmp/restored.txt" | tr -d ' ')" = 5 ] || die "expected 5 tables in the restored database"
cmp -s "$tmp/before.txt" "$tmp/after.txt" || die "the source database changed during the rehearsal; run it while the market is closed"

bad=0
while read -r table n; do
    m="$(awk -v t="$table" '$1 == t {print $2}' "$tmp/restored.txt")"
    if [ "$n" = "$m" ]; then echo "OK   $table $n"; else echo "DIFF $table source=$n restored=${m:-none}"; bad=1; fi
done < "$tmp/after.txt"
[ "$bad" = 0 ] || die "row counts differ"
echo "OK: all 5 tables match"
