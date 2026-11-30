#!/bin/sh
# 파드 안에서 도는 백업 스크립트(CronJob pg-backup). 시험: deploy/backup/test-backup-scripts.sh
# 순서: 임시 이름으로 pg_dump -> pg_restore --list 로 읽히는지, 테이블 5개가 들었는지 확인 -> 제 이름으로 바꾸기 -> 오래된 것 지우기.
# 앞 단계가 하나라도 실패하면 0 이 아닌 값으로 끝나고 기존 백업은 하나도 지우지 않는다.
# 접속 정보는 libpq 환경변수(PGHOST, PGDATABASE, PGUSER, PGPASSWORD)로만 받는다. 값을 출력하지 않는다(set -x 금지).
set -eu
umask 077

DIR="${BACKUP_DIR:?BACKUP_DIR is not set}"
KEEP="${BACKUP_KEEP:?BACKUP_KEEP is not set}"
TABLES="tick_trade tick_quote daily_bar instrument flyway_schema_history"

case "$KEEP" in
    '' | *[!0-9]* | 0) echo "ERROR: BACKUP_KEEP must be a positive whole number" >&2; exit 1 ;;
esac
[ -d "$DIR" ] || { echo "ERROR: backup directory does not exist" >&2; exit 1; }

# 파일 이름의 시각은 한국 시각이다. POSIX TZ 표기라서 이미지에 시간대 파일이 없어도 된다
stamp="$(TZ=KST-9 date +%Y%m%d-%H%M%S)"
final="$DIR/futures_risk_ops-$stamp.dump"
part="$DIR/.part-$stamp-$$"
list="$(mktemp)"
err="$(mktemp)"
trap 'rm -f "$part" "$list" "$err"' EXIT

# 접속 실패 메시지에는 계정 이름이 들어 있다. 파드 로그는 Loki 에 모이므로 계정 이름을 가리고 찍는다
fail_with_errors() {
    awk 'BEGIN { u = ENVIRON["PGUSER"] }
         { while (length(u) > 0 && (i = index($0, u)) > 0) $0 = substr($0, 1, i - 1) "***" substr($0, i + length(u)); print }' "$err" >&2
    echo "ERROR: $1 failed" >&2
    exit 1
}

# 전에 강제로 죽은 실행이 남긴 임시 파일(1시간 넘은 것만)
find "$DIR" -maxdepth 1 -name '.part-*' -mmin +60 -exec rm -f {} +

[ ! -e "$final" ] || { echo "ERROR: $final already exists" >&2; exit 1; }
echo "backup started: $(basename "$final")"
start="$(date +%s)"
pg_dump -Fc -f "$part" 2> "$err" || fail_with_errors pg_dump
pg_restore --list "$part" > "$list" 2> "$err" || fail_with_errors "pg_restore --list"
for t in $TABLES; do
    grep -q " TABLE DATA public $t " "$list" || { echo "ERROR: table $t is missing from the dump" >&2; exit 1; }
done
mv "$part" "$final"
echo "backup done: $(basename "$final"), $(wc -c < "$final" | tr -d ' ') bytes, $(($(date +%s) - start))s"

# 새 백업이 성공한 뒤에만 지운다. 자기 이름 형식만 보고, 이름의 시각 순서로 최근 KEEP 개를 남긴다
ls -1 "$DIR" | grep -E '^futures_risk_ops-[0-9]{8}-[0-9]{6}\.dump$' | sort -r | tail -n "+$((KEEP + 1))" > "$list" || true
while IFS= read -r old; do
    rm -f "$DIR/$old"
    echo "removed old backup: $old"
done < "$list"
