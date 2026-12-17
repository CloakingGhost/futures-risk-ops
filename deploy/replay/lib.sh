# deploy/replay 스크립트 공통(source 로 읽는다). 대상은 리플레이 네임스페이스 하나로 고정한다(U6 D2).
# 리플레이 네임스페이스에 쓰는 kubectl 은 모두 rkc() 로 간다. 실데이터 네임스페이스는 읽기(rokc_real)만 한다.

REPLAY_NS=margin-watch-replay
REAL_NS=margin-watch
CONTEXT=${REPLAY_CONTEXT:-k3d-margin-watch}
KUBECTL=${KUBECTL:-kubectl}
HELM=${HELM:-helm}
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PROM=/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy

die() { echo "error: $*" >&2; exit 1; }

# 실제로 도는 python 이름. Windows 의 python3 는 스토어 안내용 껍데기일 수 있다(2026-12-16 S6 에서 발견).
pick_python() {
    local py
    for py in python3 python; do "$py" -c '' >/dev/null 2>&1 && { echo "$py"; return; }; done
    die "python is required"
}

# 노드 디스크 사용량(바이트, 소수 그대로). 실 알람 NodeDiskUsageHigh 의 식을 규칙 파일에서 읽어 max 만 전체로 바꿔 쓴다.
# 식을 따로 두지 않는 이유: k3d 노드에는 mountpoint="/" 가 없어 그런 식은 빈 결과를 준다(2026-12-16 S6 에서 발견).
# 실 알람과 같은 파일 시스템을 보아야 '실 기준 48GB 까지 남은 양'을 바르게 잰다.
node_disk_used() {
    local rules="$ROOT/deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml" expr q py
    expr=$(awk '/- alert: NodeDiskUsageHigh/ { f = 1; next }
                f && /expr:/ { e = 1; next }
                e && /^[[:space:]]*\) > / { print ")"; exit }
                e { print }' "$rules" | tr -s ' \n' ' ' | sed 's/^ *max by (instance, device) (/max(/')
    case "$expr" in "max( node_filesystem_size_bytes{"*") ") ;; *) die "could not read the NodeDiskUsageHigh expression from $rules" ;; esac
    py=$(pick_python)
    q=$("$py" -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$expr")
    ckc get --raw "$PROM/api/v1/query?query=$q" | sed -n 's/.*"value":\[[^,]*,"\([0-9.e+]*\)"\].*/\1/p'
}

# 리플레이 네임스페이스 kubectl. -n 이나 --namespace 를 따로 넘기면 거절한다(다른 네임스페이스에 쓰지 않는다).
rkc() {
    local a
    for a in "$@"; do
        case "$a" in
            -n|--namespace|--namespace=*|-n=*|-A|--all-namespaces) die "rkc: namespace is fixed to $REPLAY_NS" ;;
        esac
    done
    "$KUBECTL" --context "$CONTEXT" -n "$REPLAY_NS" "$@"
}

# 네임스페이스가 없는 리소스(네임스페이스 자체, 노드)와 --raw 조회용. 쓰기 동사는 namespace 만 허용한다.
ckc() {
    "$KUBECTL" --context "$CONTEXT" "$@"
}

# 실데이터 네임스페이스는 읽기만: get, exec(psql 읽기 질의) 외에는 거절한다.
rokc_real() {
    case "${1:-}" in
        get|exec|top) ;;
        *) die "rokc_real: only get/exec/top on $REAL_NS" ;;
    esac
    "$KUBECTL" --context "$CONTEXT" -n "$REAL_NS" "$@"
}

rhelm() {
    "$HELM" --kube-context "$CONTEXT" -n "$REPLAY_NS" "$@"
}

# 저장소 안 경로인가(실제 체결 파일을 저장소에 두지 않는다, 절대 규칙 3). 인자는 이미 있는 폴더의 경로.
inside_repo() {
    local dir abs common
    dir=$(cd "$(dirname "$1")" 2>/dev/null && pwd -P) || return 1
    abs="$dir/$(basename "$1")"
    common=$(cd "$ROOT" && cd "$(git rev-parse --git-common-dir)/.." && pwd -P)
    case "$abs/" in
        "$ROOT"/*|"$common"/*) return 0 ;;
    esac
    return 1
}

# KST 오늘(yyyy-mm-dd). 시험은 REPLAY_TODAY 로 고정한다.
kst_date() {
    if [ -n "${REPLAY_TODAY:-}" ]; then
        date -u -d "$REPLAY_TODAY +${1:-0} day" +%F
    else
        date -u -d "+9 hours +${1:-0} day" +%F
    fi
}
