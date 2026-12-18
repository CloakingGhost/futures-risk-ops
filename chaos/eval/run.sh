#!/usr/bin/env bash
# U7 평가 하네스 실행(ops-agent 의 uv 환경을 빌려 쓴다). 사용법은 chaos/eval/README.md
#   ./chaos/eval/run.sh run --round 1 [--only E1] [--seed N] [--no-ask]
#   ./chaos/eval/run.sh summary [--round 1]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
# Windows 에서 Python 이 'bash' 를 찾으면 WSL 의 bash 가 잡힐 수 있어, 지금 도는 bash(Git Bash)의 경로를 넘긴다
CHAOS_BASH=$BASH
command -v cygpath >/dev/null 2>&1 && CHAOS_BASH=$(cygpath -w "$BASH")
export CHAOS_BASH
exec uv run --frozen --quiet --project "$ROOT/ops-agent" python "$ROOT/chaos/eval/eval.py" "$@"
