#!/usr/bin/env bash
# 데모 화면 시험(클러스터·Slack·Claude 없이 합성값). CI ops-agent 잡이 부른다(uv 필요).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
CHAOS_BASH=$BASH
command -v cygpath >/dev/null 2>&1 && CHAOS_BASH=$(cygpath -w "$BASH")
export CHAOS_BASH PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
uv run --frozen --quiet --project ops-agent pytest -q -p no:cacheprovider demo/tests
echo "OK: demo"
