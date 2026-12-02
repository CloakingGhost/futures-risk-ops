""".mcp.json 의 서버 실행 방식. Windows 에서 콘솔 스크립트(.exe)로 띄우면 서버가 떠 있는 동안 uv 가 패키지를 다시 설치하지 못해
./ops-agent/check.sh 가 실패한다(2026-12-02 확인). python -m 으로 띄운다.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / ".mcp.json"


def test_servers_start_with_python_dash_m_not_the_console_script():
    servers = json.loads(CONFIG.read_text(encoding="utf-8"))["mcpServers"]
    assert servers
    for name, server in servers.items():
        args = server["args"]
        assert server["command"] == "uv" and args[:2] == ["run", "--frozen"], name
        assert args[-3:-1] == ["python", "-m"], name
        assert callable(importlib.import_module(args[-1]).main), name
        assert args[-1] == f"ops_agent.{name.removeprefix('mw-')}_server", name
