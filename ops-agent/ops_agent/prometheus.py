"""Prometheus 조회: 허용 질문 6개를 /api/v1/query_range 로만 읽는다.

MCP 와 무관한 로직이다. kubectl 호출 함수(runner)와 현재 시각을 받아 시험할 수 있다.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from string import Template
from typing import Any
from urllib.parse import urlencode

import yaml

from ops_agent import common, kube

RETENTION = timedelta(days=7)
MAX_POINTS = 60
MIN_STEP = 60
FINE_STEP = 30  # ServiceMonitor 의 스크레이프 간격
BASELINE = 300  # 카운터의 첫 차이를 구하려고 앞에 더 받는 시간
MAX_COLUMNS = 16
COVERAGE_EXPR = "count(count_over_time(up[$window]))"

NOTES = (
    "Each row covers the interval that ENDS at its time. "
    "null means no value (not zero). Rows with status no_record have no data at all."
)

# 시리즈: (라벨, {시각(초): 값})
Series = list[tuple[dict[str, str], dict[int, float | None]]]


@cache
def templates() -> dict[str, dict[str, Any]]:
    path = Path(__file__).with_name("templates.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def list_templates() -> dict[str, Any]:
    return {
        name: {
            "title": spec["title"],
            "description": spec["description"],
            "params": {key: sorted(values) for key, values in spec.get("params", {}).items()},
        }
        for name, spec in templates().items()
    }


def _number(text: str) -> float | None:
    value = float(text)
    return value if math.isfinite(value) else None


def _query_range(expr: str, start: int, end: int, step: int, runner: kube.Runner | None) -> Series:
    query = urlencode({"query": expr, "start": start, "end": end, "step": step})
    body = kube.run_kubectl(["get", "--raw", f"{kube.PROMETHEUS_QUERY_RANGE}?{query}"], runner=runner)
    try:
        payload = json.loads(body)
        if payload["status"] != "success":
            raise kube.KubectlError(f"Prometheus rejected the query: {payload.get('errorType')}")
        return [
            (item.get("metric", {}), {int(round(float(ts))): _number(value) for ts, value in item["values"]})
            for item in payload["data"]["result"]
        ]
    except (ValueError, KeyError, TypeError):
        raise kube.KubectlError("Prometheus returned an unexpected response") from None


def _label_suffix(labels: dict[str, str], keys: list[str]) -> str:
    if not keys:
        return ""
    return "{" + ",".join(f"{key}={labels.get(key, '')}" for key in keys) + "}"


def _counter_columns(
    name: str, group_by: list[str], series: Series, end: int, step: int, count: int
) -> list[dict[str, Any]]:
    """누적값 시리즈마다 차이를 구해 칸에 더한 뒤 group_by 라벨로 합친다. values[0] 이 가장 오래된 칸."""
    groups: dict[str, dict[str, Any]] = {}
    for labels, points in series:
        column_name = name + _label_suffix(labels, group_by)
        group = groups.setdefault(column_name, {"values": [None] * count, "last": {}})
        previous: float | None = None
        for ts in sorted(points):
            value = points[ts]
            if value is None:
                continue
            index = (end - ts) // step  # 0 = 가장 최근 칸
            if 0 <= index < count:
                position = count - 1 - index
                delta = 0.0
                if previous is not None:
                    delta = value - previous if value >= previous else value  # 줄었으면 재시작
                group["values"][position] = (group["values"][position] or 0.0) + delta
            previous = value
        if previous is not None:
            # 같은 묶음의 시리즈(파드 교체)는 가장 늦게까지 있던 것의 누적값을 남긴다
            group["last"][max(points)] = previous
    columns = []
    for column_name, group in sorted(groups.items()):
        last = group["last"]
        columns.append(
            {
                "name": column_name,
                "type": "counter",
                "values": [None if v is None else int(round(v)) for v in group["values"]],
                "cumulative_last": int(round(last[max(last)])) if last else None,
            }
        )
    return columns


def _gauge_columns(name: str, series: Series, grid: list[int], decimals: int) -> list[dict[str, Any]]:
    columns = []
    for labels, points in sorted(series, key=lambda item: sorted(item[0].items())):
        keys = sorted(key for key in labels if key != "__name__")
        values = []
        for ts in grid:
            value = points.get(ts)
            if value is not None:
                value = round(value, decimals) if decimals else int(round(value))
            values.append(value)
        columns.append({"name": name + _label_suffix(labels, keys), "type": "gauge", "values": values})
    return columns


def _classify_received(columns: list[dict[str, Any]], position: int) -> str:
    def value(prefix: str) -> float | None:
        found = [c["values"][position] for c in columns if c["name"].startswith(prefix)]
        found = [v for v in found if v is not None]
        return sum(found) if found else None

    session = value("session_open")
    trades = value("received{kind=trade")
    quotes = value("received{kind=quote")
    if session is None:
        return "collector_not_scraped"
    if not session:
        return "session_closed"
    if trades:
        return "receiving"
    if value("closing_auction"):
        return "closing_auction"
    if not value("subscribed"):
        return "not_subscribed"
    if not quotes:
        return "subscribed_but_silent"
    return "no_trades"


def _runs(times: list[int], statuses: list[str], step: int) -> list[dict[str, str]]:
    runs: list[dict[str, Any]] = []
    for ts, status in zip(times, statuses):
        if runs and runs[-1]["status"] == status:
            runs[-1]["to"] = common.short_time(ts)
        else:
            runs.append({"status": status, "from": common.short_time(ts - step), "to": common.short_time(ts)})
    return runs


def _summary(column: dict[str, Any]) -> dict[str, Any]:
    present = [v for v in column["values"] if v is not None]
    if column["type"] == "counter":
        return {
            "sum": sum(present) if present else None,
            "max": max(present) if present else None,
            "cumulative_last": column["cumulative_last"],
        }
    return {
        "min": min(present) if present else None,
        "max": max(present) if present else None,
        "last": present[-1] if present else None,
    }


def query(
    template: str,
    minutes: int = 60,
    end: str | None = None,
    stage: str | None = None,
    *,
    now: datetime | None = None,
    runner: kube.Runner | None = None,
) -> dict[str, Any]:
    """허용 질문 하나를 실행한다."""
    spec = templates().get(template)
    if spec is None:
        raise common.InputError(f"unknown template; choose one of {sorted(templates())}")
    minutes = common.check_minutes(minutes)
    now = now or common.now_kst()
    end_time = common.parse_end(end, RETENTION, now)

    substitutions: dict[str, str] = {}
    params = spec.get("params", {})
    if "stage" in params:
        stage = stage or "commit"
        if stage not in params["stage"]:
            raise common.InputError(f"stage must be one of {sorted(params['stage'])}")
        substitutions["metric"] = params["stage"][stage]
    elif stage is not None:
        raise common.InputError(f"template {template} does not take stage")

    # 칸 폭은 표본 간격의 배수여야 한다. 아니면 칸마다 표본 수가 달라 일정한 수신이 늘었다 줄었다 하는 것처럼 보인다
    step = max(MIN_STEP, math.ceil(minutes * 60 / MAX_POINTS / FINE_STEP) * FINE_STEP)
    count = math.ceil(minutes * 60 / step)
    end_ts = int(end_time.timestamp())
    grid = [end_ts - step * index for index in range(count - 1, -1, -1)]
    substitutions["window"] = f"{step}s"
    substitutions["namespace"] = kube.READ_NAMESPACE
    substitutions["rate_window"] = f"{max(step, 120)}s"

    reference = _query_range(Template(COVERAGE_EXPR).substitute(substitutions), grid[0], end_ts, step, runner)
    recorded = {ts for _, points in reference for ts, value in points.items() if value is not None}

    columns: list[dict[str, Any]] = []
    empty: list[str] = []  # 시리즈가 하나도 없던 질문 열
    for column in spec["columns"]:
        expr = Template(column["expr"]).substitute(substitutions)
        if column["type"] == "counter":
            # 끝 시각에 맞춘 30초 격자. 첫 칸 앞의 기준값까지 받는다
            span = (count * step + BASELINE) // FINE_STEP
            series = _query_range(expr, end_ts - span * FINE_STEP, end_ts, FINE_STEP, runner)
            built = _counter_columns(column["name"], column["group_by"], series, end_ts, step, count)
        else:
            series = _query_range(expr, grid[0], end_ts, step, runner)
            built = _gauge_columns(column["name"], series, grid, column.get("decimals", 0))
        if not series:
            empty.append(column["name"])
        columns += built

    statuses = []
    for position, ts in enumerate(grid):
        if ts not in recorded:
            statuses.append("no_record")
            for column in columns:
                column["values"][position] = None  # lookback 이 이어 붙인 값을 지운다
        elif spec.get("classify") == "received":
            statuses.append(_classify_received(columns, position))
        else:
            statuses.append("recorded")

    omitted = 0
    if len(columns) > MAX_COLUMNS:
        # 값이 있는(0 이 아닌) 칸이 많은 열부터 남긴다
        ranked = sorted(columns, key=lambda c: -sum(1 for v in c["values"] if v))
        keep = {id(c) for c in ranked[:MAX_COLUMNS]}
        omitted = len(columns) - MAX_COLUMNS
        columns = [c for c in columns if id(c) in keep]

    rows = [
        [common.short_time(ts), statuses[position], *[c["values"][position] for c in columns]]
        for position, ts in enumerate(grid)
    ]
    missing = [ts for ts in grid if ts not in recorded]
    coverage = {
        "step_seconds": step,
        "expected_points": count,
        "recorded_points": count - len(missing),
        "recorded_ratio": round((count - len(missing)) / count, 2),
        "no_record": [
            {"from": run["from"], "to": run["to"]}
            for run in _runs(grid, ["no_record" if ts not in recorded else "ok" for ts in grid], step)
            if run["status"] == "no_record"
        ],
    }
    data = {
        "title": spec["title"],
        "meaning": spec["description"],
        "columns": ["time", "status", *[c["name"] for c in columns]],
        "rows": rows,
        "summary": {c["name"]: _summary(c) for c in columns},
        "status_runs": _runs(grid, statuses, step),
        "omitted_columns": omitted,
        "no_series": empty,
        "notes": NOTES,
    }
    asked = {"template": template, "minutes": minutes, "end": end_time.isoformat(timespec="seconds")}
    if "metric" in substitutions:
        asked["stage"] = stage
    return common.respond("prometheus", asked, coverage, data=data)
