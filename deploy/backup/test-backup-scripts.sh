#!/usr/bin/env bash
# 백업 스크립트 시험. 단독으로 실행한다(통과하면 0). deploy/helm/check.sh 가 부른다.
#
#   ./deploy/backup/test-backup-scripts.sh
#
# 대상: deploy/helm/pg-backup/files/backup.sh(파드 안), deploy/backup/pull-backups.sh, deploy/backup/restore-rehearsal.sh
# 진짜 kubectl·helm·pg_dump 는 부르지 않는다(PATH 맨 앞의 가짜가 받는다). 파일 내용·행 수는 모두 합성값이다.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
BACKUP="${BACKUP_SH:-$DIR/../helm/pg-backup/files/backup.sh}"
PULL="${PULL_SH:-$DIR/pull-backups.sh}"
RESTORE="${RESTORE_SH:-$DIR/restore-rehearsal.sh}"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin"

# ---- 가짜 명령 ------------------------------------------------------------------------------
cat > "$T/bin/pg_dump" <<'FAKE'
#!/usr/bin/env bash
while [ "$#" -gt 0 ]; do [ "$1" = -f ] && out="$2"; shift; done
echo "synthetic dump" > "$out"
[ -z "${FAKE_DUMP_FAIL:-}" ] || { echo "authentication failed for user \"${PGUSER:-}\" (${PGUSER:-})" >&2; exit 1; }
FAKE
cat > "$T/bin/pg_restore" <<'FAKE'
#!/usr/bin/env bash
[ -z "${FAKE_LIST_FAIL:-}" ] || exit 1
for t in tick_trade tick_quote daily_bar instrument flyway_schema_history; do
    [ "$t" = "${FAKE_MISSING_TABLE:-}" ] || echo "1; 0 1 TABLE DATA public $t synthetic_owner"
done
FAKE
cat > "$T/bin/df" <<'FAKE'
#!/usr/bin/env bash
echo Avail
echo "${FAKE_FREE_KB:-104857600}"
FAKE
cat > "$T/bin/helm" <<'FAKE'
#!/usr/bin/env bash
echo "helm $*" >> "$FAKE_DIR/calls.log"
FAKE
# 가짜 kubectl: FAKE_DIR/pvc 가 클러스터 PVC, FAKE_DIR/ns 가 있으면 restore-check 가 있는 것이다
cat > "$T/bin/kubectl" <<'FAKE'
#!/usr/bin/env bash
d="${FAKE_DIR:?}"
echo "$*" >> "$d/calls.log"
[ -z "${FAKE_DOWN:-}" ] || { echo "fake kubectl: connection refused" >&2; exit 1; }
args=" $* "
case "$args" in
    *" apply -f - "*) cat >> "$d/stdin.log" ;;
    *" get pvc "*) echo persistentvolumeclaim/pg-backups ;;
    *" wait "*) exit 0 ;;
    *" get namespace restore-check "*) if [ -e "$d/ns" ]; then echo namespace/restore-check; fi ;;
    *" create namespace restore-check "*) touch "$d/ns" ;;
    *" delete namespace restore-check "*) [ -n "${FAKE_NS_STUCK:-}" ] || rm -f "$d/ns" ;;
    *" delete namespace "*) echo "fake kubectl: refusing other namespace" >&2; exit 1 ;;
    *" rollout status "*) exit 0 ;;
    *"pg_isready"*) exit 0 ;;
    *"pg_restore"*) cat > "$d/restored.dump"; [ -z "${FAKE_RESTORE_FAIL:-}" ] || exit 1 ;;
    *"delete from public.tick_trade"*) touch "$d/row-deleted" ;;
    *"count(*)"*)
        n=100
        case "$args" in
            *" -n restore-check "*) [ ! -e "$d/row-deleted" ] || n=99 ;;
            *) echo x >> "$d/source-counts"
               if [ -n "${FAKE_SOURCE_MOVES:-}" ] && [ "$(wc -l < "$d/source-counts")" -gt 1 ]; then n=101; fi ;;
        esac
        printf 'tick_trade %s\r\ntick_quote 50\r\ndaily_bar 3\r\ninstrument 2\r\nflyway_schema_history 7\r\n' "$n"
        ;;
    *"sha256sum"*)
        cd "$d/pvc"
        for f in futures_risk_ops-*.dump; do if [ -f "$f" ]; then sha256sum "$f" | sed 's/ \*/  /'; fi; done
        ;;
    *" cat /backups/"*)
        f="$*"; f="${f##*/backups/}"
        cat "$d/pvc/$f"
        [ -z "${FAKE_COPY_CORRUPT:-}" ] || echo extra
        ;;
esac
FAKE
chmod +x "$T/bin/"*
export PATH="$T/bin:$PATH"

FAILED=0
CASE=0
ok() { echo "  ok: $*"; }
fail() { echo "  FAIL: $*" >&2; sed "s/^/      | /" "$OUT" >&2; FAILED=$((FAILED + 1)); }
check() { local m="$1"; shift; if "$@"; then ok "$m"; else fail "$m"; fi; }
check_not() { local m="$1"; shift; if "$@"; then fail "$m"; else ok "$m"; fi; }
new_case() {
    CASE=$((CASE + 1))
    echo "== case $CASE: $1"
    export FAKE_DIR="$T/c$CASE"
    mkdir -p "$FAKE_DIR/pvc" "$FAKE_DIR/pc"
    : > "$FAKE_DIR/calls.log"
    OUT="$FAKE_DIR/out.txt"
    unset FAKE_DUMP_FAIL FAKE_LIST_FAIL FAKE_MISSING_TABLE FAKE_FREE_KB FAKE_DOWN FAKE_NS_STUCK FAKE_RESTORE_FAIL \
        FAKE_SOURCE_MOVES FAKE_COPY_CORRUPT
}
run() { # run 명령... : 종료 코드는 RC
    RC=0
    "$@" > "$OUT" 2>&1 || RC=$?
}
count() { find "$1" -maxdepth 1 -name 'futures_risk_ops-*.dump' | wc -l | tr -d ' '; }
is() { [ "$1" = "$2" ]; }
has() { grep -q -- "$1" "$OUT"; }
called() { grep -q -- "$1" "$FAKE_DIR/calls.log"; }
fill() { # fill 폴더 개수 : 합성 백업(옛 날짜부터)
    local i
    for i in $(seq 1 "$2"); do echo "synthetic $i" > "$1/futures_risk_ops-$(printf '202601%02d' "$i")-063000.dump"; done
}

# ---- backup.sh ------------------------------------------------------------------------------
backup() { run env BACKUP_DIR="$FAKE_DIR/pvc" BACKUP_KEEP="${1:-7}" PGUSER=synthetic_user PGPASSWORD=synthetic-secret sh "$BACKUP"; }

new_case "backup: a new dump is kept and only the oldest ones beyond 7 are removed"
fill "$FAKE_DIR/pvc" 7
echo keep > "$FAKE_DIR/pvc/notes.txt"
echo keep > "$FAKE_DIR/pvc/other-20260101-063000.dump"
backup
check "exit 0" is "$RC" 0
check "7 backups remain" is "$(count "$FAKE_DIR/pvc")" 7
check_not "the oldest is gone" test -e "$FAKE_DIR/pvc/futures_risk_ops-20260101-063000.dump"
check "the second oldest stays" test -e "$FAKE_DIR/pvc/futures_risk_ops-20260102-063000.dump"
check "other files are untouched" test -e "$FAKE_DIR/pvc/notes.txt" -a -e "$FAKE_DIR/pvc/other-20260101-063000.dump"
check_not "no partial file is left" ls "$FAKE_DIR/pvc"/.part-*
check_not "the password is not printed" has synthetic-secret

for mode in FAKE_DUMP_FAIL FAKE_LIST_FAIL FAKE_MISSING_TABLE; do
    new_case "backup: $mode -> fails, deletes nothing"
    fill "$FAKE_DIR/pvc" 9
    export "$mode"=tick_quote
    backup
    check_not "exit is not 0" is "$RC" 0
    check "all 9 old backups remain and no new one appears" is "$(count "$FAKE_DIR/pvc")" 9
    check_not "no partial file is left" ls "$FAKE_DIR/pvc"/.part-*
    check_not "the account name is not printed" has synthetic_user
done

new_case "backup: bad BACKUP_KEEP is refused (0 would delete everything)"
fill "$FAKE_DIR/pvc" 2
backup 0
check_not "0 is refused" is "$RC" 0
backup x
check_not "x is refused" is "$RC" 0
check "nothing deleted" is "$(count "$FAKE_DIR/pvc")" 2

new_case "backup: a second run in the same second does not overwrite"
backup; first="$RC"
backup; second="$RC"
check "first run ok" is "$first" 0
check "either refused or a new name" test "$second" != 0 -o "$(count "$FAKE_DIR/pvc")" = 2

# ---- pull-backups.sh ------------------------------------------------------------------------
pull() { run bash "$PULL" --dest "$FAKE_DIR/pc" "$@"; }
today="$(TZ=KST-9 date +%Y%m%d)"
fresh() { echo "synthetic fresh" > "$FAKE_DIR/pvc/futures_risk_ops-$today-235959.dump"; }

new_case "pull: copies only new files, checksums match, cluster files stay"
fill "$FAKE_DIR/pvc" 3; fresh
cp "$FAKE_DIR/pvc/futures_risk_ops-20260101-063000.dump" "$FAKE_DIR/pc/"
pull
check "exit 0" is "$RC" 0
check "4 on the PC" is "$(count "$FAKE_DIR/pc")" 4
check "4 in the cluster" is "$(count "$FAKE_DIR/pvc")" 4
check "3 copied" has "done: 3 copied"
check "contents are equal" diff -r "$FAKE_DIR/pvc" "$FAKE_DIR/pc"
check "PVC is mounted read-only" grep -q 'mountPath: /backups, readOnly: true' "$FAKE_DIR/stdin.log"
check "the temporary pod is deleted" called "delete pod pg-backup-pull-"
check_not "never uses a tty" called " -t "
check "runs again without copying" eval 'pull; [ "$RC" = 0 ] && has "done: 0 copied"'

new_case "pull: more than 30 on the PC -> the oldest own-format ones go, others stay"
fill "$FAKE_DIR/pc" 31; echo keep > "$FAKE_DIR/pc/backup-2026-11-20-first-night.dump"; fresh
pull
check "exit 0" is "$RC" 0
check "30 remain" is "$(count "$FAKE_DIR/pc")" 30
check_not "oldest removed" test -e "$FAKE_DIR/pc/futures_risk_ops-20260101-063000.dump"
check "other names stay" test -e "$FAKE_DIR/pc/backup-2026-11-20-first-night.dump"

new_case "pull: Docker is off -> fails and deletes nothing"
fill "$FAKE_DIR/pc" 40; export FAKE_DOWN=1
pull
check "exit 1" is "$RC" 1
check "all 40 stay" is "$(count "$FAKE_DIR/pc")" 40

new_case "pull: corrupted copy -> fails, nothing kept, nothing deleted"
fill "$FAKE_DIR/pc" 31; fresh; export FAKE_COPY_CORRUPT=1
pull
check "exit 1" is "$RC" 1
check "31 stay, no new one" is "$(count "$FAKE_DIR/pc")" 31
check_not "no partial file" ls "$FAKE_DIR/pc"/.part-*

new_case "pull: the same name with other content -> fails, not overwritten"
fresh; echo different > "$FAKE_DIR/pc/futures_risk_ops-$today-235959.dump"
pull
check "exit 1" is "$RC" 1
check "PC copy unchanged" grep -q different "$FAKE_DIR/pc/futures_risk_ops-$today-235959.dump"

new_case "pull: low disk space, empty cluster, git folder, bad options -> refused"
fresh; export FAKE_FREE_KB=20000000
pull
check "19GB free is refused" is "$RC" 1
check "nothing copied" is "$(count "$FAKE_DIR/pc")" 0
unset FAKE_FREE_KB
rm "$FAKE_DIR/pvc/"*
pull
check "empty cluster is a failure" is "$RC" 1
run bash "$PULL" --dest "$DIR"
check "a folder inside the repository is refused" is "$RC" 1
check "and says why" has "git work tree"
pull --keep 0
check "--keep 0 is refused" is "$RC" 1
run bash "$PULL"
check "--dest is required" is "$RC" 1

new_case "pull: copies, but the newest backup is older than the last 06:30 -> exit 3"
fill "$FAKE_DIR/pvc" 2
pull
check "exit 3" is "$RC" 3
check "still copied" is "$(count "$FAKE_DIR/pc")" 2

new_case "pull: --log writes to the file"
fresh
run bash "$PULL" --dest "$FAKE_DIR/pc" --log "$FAKE_DIR/pull.log"
check "exit 0" is "$RC" 0
check "log has the result" grep -q "done: 1 copied" "$FAKE_DIR/pull.log"

# ---- restore-rehearsal.sh -------------------------------------------------------------------
restore() { echo "synthetic dump" > "$FAKE_DIR/x.dump"; run bash "$RESTORE" --dump "$FAKE_DIR/x.dump" "$@"; }

new_case "restore: 5 tables match -> 0, time is printed, namespace is gone"
restore
check "exit 0" is "$RC" 0
check "5 OK lines" is "$(grep -c '^OK   ' "$OUT")" 5
check "time is printed" has "restore time:"
check "the PC file is what was restored" cmp -s "$FAKE_DIR/x.dump" "$FAKE_DIR/restored.dump"
check_not "namespace removed" test -e "$FAKE_DIR/ns"
check "counts are read-only" called "default_transaction_read_only=on"
check "no write goes to margin-watch" test -z "$(grep -- '-n margin-watch' "$FAKE_DIR/calls.log" | grep -v 'default_transaction_read_only=on')"
check "waits for the real server over TCP" called "pg_isready -h 127.0.0.1"
check "existing postgres chart is reused in restore-check" called "helm install postgres deploy/helm/postgres --kube-context k3d-margin-watch -n restore-check"
pw="$(sed -n 's/.*POSTGRES_PASSWORD: "\([0-9a-f]*\)".*/\1/p' "$FAKE_DIR/stdin.log")"
check "a random password was made" test "${#pw}" = 32
check_not "it is not printed" has "$pw"
check_not "it is not an argument" called "$pw"

new_case "restore: one missing row -> fails, namespace is still removed"
restore --inject-mismatch
check "exit 1" is "$RC" 1
check "the table is named" has "DIFF tick_trade source=100 restored=99"
check_not "namespace removed" test -e "$FAKE_DIR/ns"

new_case "restore: pg_restore fails -> fails, namespace is removed"
export FAKE_RESTORE_FAIL=1
restore
check "exit 1" is "$RC" 1
check_not "namespace removed" test -e "$FAKE_DIR/ns"

new_case "restore: the source changes meanwhile -> cannot compare"
export FAKE_SOURCE_MOVES=1
restore
check "exit 1" is "$RC" 1
check "says why" has "source database changed"

new_case "restore: any other namespace is refused before touching the cluster"
for ns in margin-watch default restore-check2 ""; do
    restore --namespace "$ns"
    check "'$ns' is refused" is "$RC" 1
done
check "kubectl was not called" test ! -s "$FAKE_DIR/calls.log"

new_case "restore: an existing restore-check is left alone"
touch "$FAKE_DIR/ns"
restore
check "exit 1" is "$RC" 1
check "still there" test -e "$FAKE_DIR/ns"
check_not "not deleted" called "delete namespace"

new_case "restore: the namespace cannot be deleted -> reported as a failure"
export FAKE_NS_STUCK=1
restore
check "exit 1" is "$RC" 1
check "says so" has "still there"

new_case "restore: missing dump or cluster down -> fails"
run bash "$RESTORE" --dump "$FAKE_DIR/none.dump"
check "missing dump" is "$RC" 1
export FAKE_DOWN=1
restore
check "cluster down" is "$RC" 1

echo
[ "$FAILED" = 0 ] || { echo "FAILED: $FAILED check(s)" >&2; exit 1; }
echo "OK: backup script tests passed ($CASE cases)"
