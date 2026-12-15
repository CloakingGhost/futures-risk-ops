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
