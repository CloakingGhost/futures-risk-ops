#!/usr/bin/env bash
# ops-agent 시험. 클러스터·네트워크를 쓰지 않는다(가짜 kubectl, 합성값).
# 처음 한 번은 'uv sync --frozen' 이 ops-agent/.venv 에 패키지를 깐다.
#
#   ./ops-agent/check.sh                 # 전부
#   ./ops-agent/check.sh -k boundary     # pytest 인자를 그대로 넘긴다(예: 응답기 경계 시험만)
set -euo pipefail

cd "$(dirname "$0")"
command -v uv >/dev/null 2>&1 || { echo "FAIL: 'uv' is not in PATH" >&2; exit 1; }
uv run --frozen pytest "$@"
