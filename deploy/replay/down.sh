#!/usr/bin/env bash
# 리플레이 환경을 통째로 지운다(U6 D6). 네임스페이스를 지우면 helm 릴리스·PVC·Secret·PrometheusRule·Role 이 같이 사라진다.
#   ./deploy/replay/down.sh
set -euo pipefail
. "$(dirname "$0")/lib.sh"
[ $# -eq 0 ] || die "usage: $0"
if ! ckc get namespace "$REPLAY_NS" >/dev/null 2>&1; then
    echo "namespace $REPLAY_NS does not exist; nothing to do"
    exit 0
fi
ckc delete namespace "$REPLAY_NS" --wait=true --timeout=5m
# local-path PV 는 PVC 가 지워지면 Delete 정책으로 지워진다. 남은 것이 있으면 알린다
left=$(ckc get pv -o jsonpath='{range .items[?(@.spec.claimRef.namespace=="margin-watch-replay")]}{.metadata.name}{"\n"}{end}')
[ -z "$left" ] || echo "warning: persistent volumes left over: $left" >&2
echo "replay environment removed"
