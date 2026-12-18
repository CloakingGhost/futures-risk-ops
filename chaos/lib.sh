# chaos/ 공통(source 로 읽는다). 장애 주입은 리플레이 네임스페이스에만, 장이 닫혔을 때만 한다(U6 D4·D6).
#   종료 코드 2: 대상이 리플레이 네임스페이스가 아님   3: 장이 열렸거나 20분 안에 열림   4: 장 시간을 판단하지 못함
# 우회 옵션은 없다. 단 실 collector 가 0 대(레플리카 0, 파드 0)면 장중에도 주입한다(2026-12-18 사용자 결정, U7). 쓰기 kubectl 은 deploy/replay/lib.sh 의 rkc(네임스페이스 고정)로만 간다.
# 각 스크립트 공통 옵션: --dry-run(실행할 명령만 출력, kubectl 쓰기 0), --revert(되돌리기).

. "$(dirname "${BASH_SOURCE[0]}")/../deploy/replay/lib.sh"

CHAOS_NAME=$(basename "$0" .sh)
DRY=0
REVERT=0
ARGS=()

chaos_args() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --dry-run) DRY=1 ;;
            --revert) REVERT=1 ;;
            --namespace|-n)
                [ "${2:-}" = "$REPLAY_NS" ] || { echo "error: chaos targets only $REPLAY_NS (got '${2:-}')" >&2; exit 2; }
                shift ;;
            --namespace=*)
                [ "${1#--namespace=}" = "$REPLAY_NS" ] || { echo "error: chaos targets only $REPLAY_NS" >&2; exit 2; }
                ;;
            *) ARGS+=("$1") ;;
        esac
        shift
    done
    # 환경변수로 대상을 바꾸려 해도 거절한다
    if [ -n "${CHAOS_NAMESPACE:-}" ] && [ "$CHAOS_NAMESPACE" != "$REPLAY_NS" ]; then
        echo "error: chaos targets only $REPLAY_NS (CHAOS_NAMESPACE=$CHAOS_NAMESPACE)" >&2
        exit 2
    fi
}

# 장 열림이면 3, 판단 못 하면 4 로 끝낸다. 되돌리기(--revert)는 언제든 된다(장애를 거두는 쪽이라서).
require_market_closed() {
    [ "$REVERT" = 1 ] && return 0
    local out rc=0
    out=$(${CHAOS_PYTHON:-uv run --frozen --quiet --project "$ROOT/ops-agent" python} "$ROOT/chaos/session_open.py" \
        ${CHAOS_NOW:+--now "$CHAOS_NOW"} 2>&1) || rc=$?
    echo "$out" | tr -d '\r'
    case "$rc" in
        0) ;;
        3)
            # 2026-12-18 사용자 결정(U7): 실 collector 를 0 대로 내렸을 때만 장중 주입을 허용한다(실 수집이 없으니 방해할 것이 없다).
            # 레플리카 수와 남은 파드 수를 읽기로만 확인하고, 하나라도 0 이 아니면 지금처럼 거절한다.
            if [ "$(real_collector_replicas)" = "0 0" ]; then
                echo "note: market is open but the real collector is stopped (replicas 0); injecting (user decision 2026-12-18)"
                return 0
            fi
            echo "error: refusing to inject while the market is open (real collection must not be disturbed)" >&2; exit 3 ;;
        *) echo "error: could not decide market hours; not injecting" >&2; exit 4 ;;
    esac
}

# 실 collector 의 '원하는 레플리카 수 + 떠 있는 파드 수'(예: "0 0"). 읽기만 한다. 읽지 못하면 빈 값(= 거절 쪽)
real_collector_replicas() {
    local spec pods
    spec=$(rokc_real get deployment collector -o 'jsonpath={.spec.replicas}' 2>/dev/null | tr -d '\r') || spec=""
    pods=$(rokc_real get pods -l app.kubernetes.io/name=collector -o name 2>/dev/null | grep -c . || true)
    [ -n "$spec" ] && echo "$spec $pods"
}

# 리플레이 네임스페이스가 떠 있어야 한다
require_replay_up() {
    ckc get namespace "$REPLAY_NS" >/dev/null 2>&1 || die "namespace $REPLAY_NS is not up (./deploy/replay/up.sh)"
}

# 쓰기 명령. --dry-run 이면 출력만 한다
run() {
    if [ "$DRY" = 1 ]; then
        echo "+ $*"
    else
        "$@"
    fi
}

# 기록: %LOCALAPPDATA%\margin-watch\replay\chaos-log.tsv (KST 시각, 이름, 동작, 설명). 값은 넣지 않는다
STATE_DIR=${CHAOS_STATE_DIR:-${LOCALAPPDATA:-$HOME/.local/state}/margin-watch/replay}
note() {
    local action=$1; shift
    local now
    now=$(date -u -d '+9 hours' '+%Y-%m-%d %H:%M:%S')
    echo "$now KST $CHAOS_NAME $action: $*"
    [ "$DRY" = 1 ] && return 0
    mkdir -p "$STATE_DIR"
    printf '%s\t%s\t%s\t%s\n' "$now" "$CHAOS_NAME" "$action" "$*" >> "$STATE_DIR/chaos-log.tsv"
}

# 파드 안 127.0.0.1 의 HTTP 를 bash /dev/tcp 로 부른다(리플레이어 제어). $1 파드(deploy/..), $2 포트, $3 METHOD, $4 경로
pod_http() {
    run rkc exec "$1" -- bash -c "exec 3<>/dev/tcp/127.0.0.1/$2; printf '$3 $4 HTTP/1.0\r\n\r\n' >&3; tail -n 1 <&3"
}

toxi() { # Toxiproxy CLI(파드 안 localhost:8474). Git Bash 가 /toxiproxy-cli 를 Windows 경로로 바꾸지 않게 이 호출만 변환을 끈다(2026-12-16 S8)
    MSYS_NO_PATHCONV=1 run rkc exec deploy/toxiproxy -- /toxiproxy-cli "$@"
}

pause() { # 시험은 CHAOS_SLEEP=0 으로 기다리지 않는다
    if [ "$DRY" = 1 ]; then echo "+ sleep $1"; else sleep "${CHAOS_SLEEP:-$1}"; fi
}
