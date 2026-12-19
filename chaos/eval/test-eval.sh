#!/usr/bin/env bash
# 평가 하네스 시험(클러스터 없이 합성값). CI ops-agent 잡이 부른다(uv 필요).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
PYTHONDONTWRITEBYTECODE=1 uv run --frozen --quiet --project ops-agent pytest -q -p no:cacheprovider chaos/eval/tests
echo "OK: chaos/eval"
