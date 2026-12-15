#!/usr/bin/env bash
# F4 노드 디스크 채우기 → 기대 알람 ReplayNodeDiskUsageHigh(⑤ 사본, 기준 = up.sh 때 사용량 + 1GB, 10분).
# 파드 chaos-disk-fill 이 emptyDir 에 0 으로 채운 파일을 쓴다(최대 2GB). 노드 디스크는 실데이터와 같아서,
# 지금 사용량 + 채울 양이 실 알람 기준(48GB)에 0.5GB 안으로 다가가면 거절한다(실 ⑤ 가 Slack 으로 가지 않게).
# WSL 가상 디스크는 커진 뒤 줄지 않는다(그래서 2GB 로 제한). 되돌리기 = 파드 삭제(emptyDir 가 지워진다).
#   ./chaos/disk-fill.sh [--gb 2] [--dry-run]      ./chaos/disk-fill.sh --revert
set -euo pipefail
. "$(dirname "$0")/lib.sh"
chaos_args "$@"
gb=2
set -- "${ARGS[@]+"${ARGS[@]}"}"
while [ $# -gt 0 ]; do
    case "$1" in
        --gb) gb=$2; shift 2 ;;
        *) die "usage: $0 [--gb 1|2] [--dry-run|--revert]" ;;
    esac
done
[[ "$gb" =~ ^[12]$ ]] || die "--gb 1 or 2"
require_replay_up
if [ "$REVERT" = 1 ]; then
    run rkc delete pod chaos-disk-fill --ignore-not-found --wait=false
    note revert "disk fill pod deleted"
    exit 0
fi
require_market_closed
REAL_DISK_THRESHOLD=48000000000
q='max(node_filesystem_size_bytes%7Bmountpoint%3D%22%2F%22%7D%20-%20node_filesystem_free_bytes%7Bmountpoint%3D%22%2F%22%7D)'
used=$(ckc get --raw "$PROM/api/v1/query?query=$q" | sed -n 's/.*"value":\[[^,]*,"\([0-9.e+]*\)"\].*/\1/p')
[ -n "$used" ] || die "could not read node disk usage; not filling"
awk -v u="$used" -v g="$gb" -v t="$REAL_DISK_THRESHOLD" 'BEGIN { exit !(u + g * 1e9 + 0.5e9 < t) }' \
    || { echo "error: filling ${gb}GB would bring the node near the real disk alarm (48GB); not filling" >&2; exit 5; }
note inject "fill ${gb}GB on the node (emptyDir)"
if [ "$DRY" = 1 ]; then
    echo "+ rkc apply -f - <<(pod chaos-disk-fill, ${gb}GB)"
else
    cat <<YAML | rkc apply -f -
apiVersion: v1
kind: Pod
metadata:
  name: chaos-disk-fill
  labels: { app.kubernetes.io/part-of: margin-watch-replay, margin-watch/chaos: disk-fill }
spec:
  restartPolicy: Never
  activeDeadlineSeconds: 3600
  containers:
    - name: fill
      image: futures-risk-ops-replayer:local
      imagePullPolicy: Never
      command: ["bash", "-c", "dd if=/dev/zero of=/fill/zero bs=1M count=$((gb * 1024)) status=none && sleep 3600"]
      volumeMounts: [{ name: fill, mountPath: /fill }]
      resources: { requests: { memory: 16Mi }, limits: { memory: 64Mi } }
  volumes:
    - name: fill
      emptyDir: { sizeLimit: $((gb + 1))Gi }
YAML
fi
note done "expect ReplayNodeDiskUsageHigh after ~10-12 min; revert with --revert (deleted within an hour anyway)"
