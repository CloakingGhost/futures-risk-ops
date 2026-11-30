#!/usr/bin/env bash
# 클러스터 안 백업(PVC pg-backups)을 PC 폴더로 복사한다. 예약 작업(register-pull-task.ps1)이 매일 부르고, 손으로 불러도 된다.
#
#   ./deploy/backup/pull-backups.sh --dest <저장소 밖 폴더> [--keep 30] [--min-free-gb 20] [--context k3d-margin-watch] [--log 파일]
#
# 하는 일: PVC 를 읽기 전용으로 붙인 임시 파드를 띄운다 -> PC 에 없는 백업만 복사 -> SHA-256 대조 -> PC 의 오래된 백업을 지운다.
# 지키는 것
#   - 중간에 하나라도 실패하면(Docker 꺼짐, 해시 다름, 공간 부족) 0 이 아닌 값으로 끝나고 PC 파일을 하나도 지우지 않는다.
#   - 클러스터 쪽 파일은 지우지 않는다(읽기 전용 마운트). 지울 때도 자기 이름 형식(futures_risk_ops-날짜-시각.dump)만 본다.
#   - 덤프에는 실제 시세가 들어 있다. 대상 폴더가 git 작업 폴더 안이면 거절한다(절대 규칙 3).
# 종료 코드: 0 정상 / 1 실패 / 3 복사는 됐지만 가장 최근 06:30(KST) 이후의 백업이 없다(백업 CronJob 을 봐야 한다)
set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash 가 파드 안 경로(/backups)를 Windows 경로로 바꾸지 못하게 한다

CONTEXT=k3d-margin-watch
NAMESPACE=margin-watch
PVC=pg-backups
DEST=""
KEEP=30
MIN_FREE_GB=20
LOG=""
NAME_RE='^futures_risk_ops-[0-9]{8}-[0-9]{6}\.dump$'

die() {
    echo "ERROR: $*" >&2
    exit 1
}
need() { [ "$#" -ge 2 ] || die "option $1 needs a value"; }

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dest) need "$@"; DEST="$2"; shift 2 ;;
        --keep) need "$@"; KEEP="$2"; shift 2 ;;
        --min-free-gb) need "$@"; MIN_FREE_GB="$2"; shift 2 ;;
        --context) need "$@"; CONTEXT="$2"; shift 2 ;;
        --log) need "$@"; LOG="$2"; shift 2 ;;
        *) die "unknown option: $1" ;;
    esac
done
to_unix() { if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s\n' "$1"; fi; }
if [ -n "$LOG" ]; then
    LOG="$(to_unix "$LOG")"
    exec >> "$LOG" 2>&1
fi
echo "== pull-backups $(TZ=KST-9 date '+%Y-%m-%d %H:%M:%S') KST"

[ -n "$DEST" ] || die "--dest is required (a folder outside the repository)"
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || die "--keep must be a positive whole number"
[[ "$MIN_FREE_GB" =~ ^[0-9]+$ ]] || die "--min-free-gb must be a whole number"
DEST="$(to_unix "$DEST")"
[ -d "$DEST" ] || die "destination folder does not exist: create it first"
DEST="$(cd "$DEST" && pwd)"
command -v git >/dev/null 2>&1 || die "'git' is not in PATH"
# git -C 로 경로를 넘기지 않는다: 위의 MSYS_NO_PATHCONV 때문에 git.exe 가 /c/... 를 못 읽고 검사가 조용히 빠진다
if (cd "$DEST" && git rev-parse --git-dir) >/dev/null 2>&1; then
    die "destination is inside a git work tree: dumps contain real market data and must stay outside the repository"
fi
command -v kubectl >/dev/null 2>&1 || die "'kubectl' is not in PATH"

free_gb="$(df --output=avail -k "$DEST" | tail -1 | tr -d ' ')"
free_gb=$((free_gb / 1024 / 1024))
[ "$free_gb" -ge "$MIN_FREE_GB" ] || die "only ${free_gb}GB free on the destination disk (need ${MIN_FREE_GB}GB)"

kc() { kubectl --context "$CONTEXT" --request-timeout=120s -n "$NAMESPACE" "$@"; }
kc get pvc "$PVC" -o name >/dev/null || die "cannot reach PVC $PVC (is Docker and the cluster running?)"

POD="pg-backup-pull-$$-$RANDOM"
tmp="$(mktemp -d)"
part=""
cleanup() {
    [ -z "$part" ] || rm -f "$part"
    rm -rf "$tmp"
    kc delete pod "$POD" --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

kc apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: $POD
  labels:
    app.kubernetes.io/name: pg-backup-pull
    app.kubernetes.io/part-of: margin-watch
spec:
  restartPolicy: Never
  activeDeadlineSeconds: 1800
  terminationGracePeriodSeconds: 1
  automountServiceAccountToken: false
  securityContext: { runAsNonRoot: true, runAsUser: 999, runAsGroup: 999 }
  containers:
    - name: pull
      image: postgres:16
      imagePullPolicy: IfNotPresent
      command: ["sleep", "1700"]
      securityContext:
        allowPrivilegeEscalation: false
        capabilities: { drop: ["ALL"] }
      volumeMounts:
        - { name: backups, mountPath: /backups, readOnly: true }
  volumes:
    - name: backups
      persistentVolumeClaim: { claimName: $PVC, readOnly: true }
YAML
kc wait --for=condition=Ready "pod/$POD" --timeout=90s >/dev/null || die "pull pod did not become ready"

# 'sha256sum' 출력: 해시 두 칸 이름. 임시 파일(.part-*)은 이름 형식이 달라 들어오지 않는다
kc exec "$POD" -- sh -c 'cd /backups && for f in futures_risk_ops-*.dump; do [ -f "$f" ] && sha256sum "$f"; done; true' > "$tmp/remote.txt" \
    || die "cannot list backups in the cluster"
sed -i 's/\r$//; s/ \*/  /' "$tmp/remote.txt"
[ -s "$tmp/remote.txt" ] || die "no backups in the cluster"

copied=0
while read -r sum name; do
    [[ "$name" =~ $NAME_RE ]] || die "unexpected file name in the cluster"
    [[ "$sum" =~ ^[0-9a-f]{64}$ ]] || die "unexpected checksum line for $name"
    if [ -e "$DEST/$name" ]; then
        have="$(sha256sum < "$DEST/$name" | cut -d' ' -f1)"
        [ "$have" = "$sum" ] || die "$name on this PC differs from the cluster copy; nothing was overwritten or deleted"
        continue
    fi
    part="$DEST/.part-$name"
    # -t 를 쓰지 않는다: tty 가 켜지면 줄바꿈이 바뀌어 파일이 깨진다. stdin 을 닫아 while 의 입력을 먹지 않게 한다
    kc exec "$POD" -- cat "/backups/$name" > "$part" < /dev/null || die "copy of $name failed"
    have="$(sha256sum < "$part" | cut -d' ' -f1)"
    [ "$have" = "$sum" ] || die "checksum of $name does not match after copy"
    mv "$part" "$DEST/$name"
    part=""
    copied=$((copied + 1))
    echo "copied: $name ($(wc -c < "$DEST/$name" | tr -d ' ') bytes, sha256 ok)"
done < "$tmp/remote.txt"

# 여기까지 왔으면 클러스터의 백업이 모두 PC 에 있고 해시가 같다. 이제 PC 의 오래된 것을 지운다
ls -1 "$DEST" | { grep -E "$NAME_RE" || true; } | sort -r > "$tmp/local.txt"
tail -n "+$((KEEP + 1))" "$tmp/local.txt" > "$tmp/old.txt"
while IFS= read -r old; do
    rm -f "$DEST/$old"
    echo "removed old copy: $old"
done < "$tmp/old.txt"

newest="$(head -1 "$tmp/local.txt")"
echo "done: $copied copied, newest $newest"

# 가장 최근 06:30(KST) 이후의 백업이 있어야 한다. 이름의 시각이 한국 시각이라 글자 비교로 충분하다
now_hm="$(TZ=KST-9 date +%H%M)"
if [ "$((10#$now_hm))" -ge 630 ]; then due="$(TZ=KST-9 date +%Y%m%d)"; else due="$(TZ=KST-9 date -d '-1 day' +%Y%m%d)"; fi
stamp="${newest#futures_risk_ops-}"
stamp="${stamp%.dump}"
if [[ "$stamp" < "$due-063000" ]]; then
    echo "WARN: no backup since $due 06:30 KST; check 'kubectl --context $CONTEXT -n $NAMESPACE get cronjob,job'" >&2
    exit 3
fi
