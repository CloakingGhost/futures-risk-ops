#!/usr/bin/env bash
# 리플레이 환경을 띄운다(U6 D2·D6). 시험할 때만 띄우고 끝나면 ./deploy/replay/down.sh 로 네임스페이스째 지운다.
#   ./deploy/replay/up.sh --data <파일.csv|.csv.gz> [--speed N] [--build]
#   ./deploy/replay/up.sh --data synthetic [--minutes N]      합성 데이터(시험·데모·공개용은 이것만)
# 하는 일:
#   1. 노드 메모리 여유가 1.5GiB 미만이면 멈춘다.
#   2. 네임스페이스·NetworkPolicy·읽기 Role, 무작위 비밀번호의 DB Secret(값은 화면·파일에 남기지 않는다).
#   3. postgres·collector(profile replay)·risk 를 helm 으로, Toxiproxy·리플레이어를 kubectl 로 올린다. collector·risk 이미지는
#      실데이터와 같은 GHCR 태그(deploy/gitops/values), 리플레이어는 로컬 이미지(--build 면 빌드해 k3d 에 넣는다).
#   4. Replay* 알람 규칙(rules.sh, 디스크 기준 = 지금 노드 사용량 + 1GB)을 넣는다.
#   5. 재생 파일을 리플레이어 /data 에 넣는다(emptyDir. 실제 파일은 클러스터에 남지 않는다).
# 실데이터 네임스페이스(margin-watch)에는 아무것도 쓰지 않는다. helm 도 리플레이 네임스페이스에서만 쓴다.
set -euo pipefail
. "$(dirname "$0")/lib.sh"

data="" speed=1 build=0 minutes=60
while [ $# -gt 0 ]; do
    case "$1" in
        --data) data=${2:-}; shift 2 ;;
        --speed) speed=${2:-}; shift 2 ;;
        --minutes) minutes=${2:-}; shift 2 ;;
        --build) build=1; shift ;;
        *) die "usage: $0 --data <file|synthetic> [--speed N] [--minutes N] [--build]" ;;
    esac
done
[ -n "$data" ] || die "--data is required (a replay file or 'synthetic')"
[[ "$speed" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "--speed must be a number"
[[ "$minutes" =~ ^[0-9]+$ ]] || die "--minutes must be a whole number"

MIN_FREE_BYTES=$((1536 * 1024 * 1024))

work=$(mktemp -d "${TMPDIR:-/tmp}/replay-up.XXXXXX")
trap 'rm -rf "$work"' EXIT

# ---------------------------------------------------------------- 0. 재생 파일
if [ "$data" = synthetic ]; then
    "$(dirname "$0")/export-session.sh" --synthetic --minutes "$minutes" --out "$work/replay.csv.gz"
    file="$work/replay.csv.gz"
else
    [ -f "$data" ] || die "replay file not found: $data"
    case "$data" in
        *.csv.gz) file=$data ;;
        *.csv) gzip -c "$data" > "$work/replay.csv.gz"; file="$work/replay.csv.gz" ;;
        *) die "replay file must be .csv or .csv.gz" ;;
    esac
fi

# ---------------------------------------------------------------- 1. 메모리
mem_bytes() { # 1234Ki / 1234Mi / 1234Gi / 1234 → 바이트
    local v=$1
    case "$v" in
        *Ki) echo $(( ${v%Ki} * 1024 )) ;;
        *Mi) echo $(( ${v%Mi} * 1024 * 1024 )) ;;
        *Gi) echo $(( ${v%Gi} * 1024 * 1024 * 1024 )) ;;
        *) echo "$v" ;;
    esac
}
node=$(ckc get nodes -o jsonpath='{.items[0].metadata.name}')
alloc=$(mem_bytes "$(ckc get node "$node" -o jsonpath='{.status.allocatable.memory}')")
used=$(mem_bytes "$(ckc top node "$node" --no-headers | awk '{print $4}')")
free=$((alloc - used))
echo "node memory: $((used / 1048576))Mi used of $((alloc / 1048576))Mi, free $((free / 1048576))Mi"
[ "$free" -ge "$MIN_FREE_BYTES" ] || die "less than 1.5GiB free on the node; not starting the replay environment"

# ---------------------------------------------------------------- 2. 네임스페이스·네트워크·권한·Secret
ckc apply -f "$ROOT/deploy/replay/manifests/namespace.yaml"
rkc apply -f "$ROOT/deploy/replay/manifests/networkpolicy.yaml"
rkc apply -f "$ROOT/deploy/replay/manifests/reader-rbac.yaml"
if ! rkc get secret postgres-credentials >/dev/null 2>&1; then
    # 비밀번호는 표준 입력으로만 넘긴다(인자·파일에 남기지 않음). 리플레이 DB 전용이고 네임스페이스와 함께 지워진다
    pw=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
    printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: postgres-credentials\n  namespace: %s\ntype: Opaque\nstringData:\n  POSTGRES_USER: replay\n  POSTGRES_PASSWORD: "%s"\n' \
        "$REPLAY_NS" "$pw" | rkc apply -f - >/dev/null
    unset pw
    echo "secret/postgres-credentials created (random password, not shown)"
fi

# ---------------------------------------------------------------- 3. 앱
if [ "$build" = 1 ]; then
    docker build -q -f "$ROOT/replayer/Dockerfile" -t futures-risk-ops-replayer:local "$ROOT"
    k3d image import futures-risk-ops-replayer:local --cluster "${CONTEXT#k3d-}"
fi
"$(dirname "$0")/calendar.sh" > "$work/calendar.yaml"
rhelm upgrade --install postgres "$ROOT/deploy/helm/postgres" -f "$ROOT/deploy/replay/values/postgres.yaml" --wait --timeout 3m
rkc apply -f "$ROOT/deploy/replay/manifests/toxiproxy.yaml"
rkc apply -f "$ROOT/deploy/replay/manifests/replayer.yaml"
rkc set env deployment/replayer "REPLAY_SPEED=$speed" >/dev/null
rhelm upgrade --install collector "$ROOT/deploy/helm/collector" \
    -f "$ROOT/deploy/gitops/values/collector.yaml" -f "$ROOT/deploy/replay/values/collector.yaml" \
    --set-file sessionCalendar="$work/calendar.yaml"
rhelm upgrade --install risk "$ROOT/deploy/helm/risk" \
    -f "$ROOT/deploy/gitops/values/risk.yaml" -f "$ROOT/deploy/replay/values/risk.yaml"

# ---------------------------------------------------------------- 4. 알람 규칙(Replay*)
q=$(printf '%s' 'max(node_filesystem_size_bytes{mountpoint="/"} - node_filesystem_free_bytes{mountpoint="/"})' | sed 's/ /%20/g; s/{/%7B/g; s/}/%7D/g; s/"/%22/g; s/=/%3D/g')
disk_used=$(ckc get --raw "$PROM/api/v1/query?query=$q" | sed -n 's/.*"value":\[[^,]*,"\([0-9.e+]*\)"\].*/\1/p')
[ -n "$disk_used" ] || die "could not read node disk usage from Prometheus"
threshold=$(awk -v u="$disk_used" 'BEGIN { printf "%.0f", u + 1e9 }')
"$(dirname "$0")/rules.sh" --disk-threshold-bytes "$threshold" | rkc apply -f -
echo "replay disk alarm threshold: $((threshold / 1000000)) MB used (now + 1 GB)"

# ---------------------------------------------------------------- 5. 재생 파일 넣기
rkc rollout status deployment/replayer --timeout=3m
# 다 쓴 뒤 이름을 바꿔서, 리플레이어가 쓰는 중인 파일을 읽지 않게 한다
rkc exec -i deployment/replayer -- sh -c 'cat > /data/.upload && mv /data/.upload /data/replay.csv.gz' < "$file"
echo "replay file uploaded ($(wc -c < "$file") bytes)"
rkc rollout status deployment/collector --timeout=4m
rkc rollout status deployment/risk --timeout=4m
echo "replay environment is up in namespace $REPLAY_NS. Next: ./deploy/replay/check-isolation.sh"
