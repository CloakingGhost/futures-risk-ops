"""시험용 가짜 kubectl. 여기의 값은 모두 손으로 만든 합성값이다(실제 지표·로그가 아니다)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest

from ops_agent import common

# 합성 시각
NOW = datetime(2026, 12, 2, 10, 0, 0, tzinfo=common.KST)
END = int(NOW.timestamp())

ValueAt = Callable[[int], float | None]


class FakePrometheus:
    """kubectl 대신 불린다. PromQL 에 들어 있는 글자로 응답할 시리즈를 고른다."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.exprs: list[str] = []
        # (PromQL 에 들어 있는 글자, 라벨, 시각 -> 값). 먼저 맞는 글자 하나의 시리즈를 모두 돌려준다
        self.series: list[tuple[str, dict[str, str], ValueAt]] = []

    def add(self, needle: str, value_at: ValueAt, **labels: str) -> None:
        self.series.append((needle, labels, value_at))

    def __call__(self, argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
        self.calls.append(argv)
        params = parse_qs(urlsplit(argv[-1]).query)
        expr = params["query"][0]
        self.exprs.append(expr)
        start, end, step = (int(params[name][0]) for name in ("start", "end", "step"))
        needle = next((needle for needle, _, _ in self.series if needle in expr), None)
        result = []
        for found, labels, value_at in self.series:
            if found != needle:
                continue
            values = [[ts, str(value_at(ts))] for ts in range(start, end + 1, step) if value_at(ts) is not None]
            if values:
                result.append({"metric": labels, "values": values})
        body = {"status": "success", "data": {"resultType": "matrix", "result": result}}
        return 0, json.dumps(body).encode(), b""


def always(value: float) -> ValueAt:
    return lambda ts: value


@pytest.fixture
def prom() -> FakePrometheus:
    fake = FakePrometheus()
    fake.add("count_over_time(up", always(3))  # Prometheus 가 계속 기록 중
    return fake


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
