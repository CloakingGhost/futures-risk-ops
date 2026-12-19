#!/usr/bin/env bash
# 데모 화면(연습 구역 전용, 127.0.0.1). 설명은 demo/README.md
#   ./demo/run.sh [--port 18095]      연습 구역(합성 데이터)에 붙는다
#   ./demo/run.sh --fake              클러스터 없이 화면 흐름만 본다(지어낸 값)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
# Windows 에서 Python 이 'bash' 를 찾으면 WSL 의 bash 가 잡힐 수 있어 지금 도는 bash 경로를 넘긴다(chaos/eval/run.sh 와 같다)
CHAOS_BASH=$BASH
command -v cygpath >/dev/null 2>&1 && CHAOS_BASH=$(cygpath -w "$BASH")
export CHAOS_BASH PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
exec uv run --frozen --quiet --project "$ROOT/ops-agent" python "$ROOT/demo/server.py" "$@"
