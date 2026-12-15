"""허용 질문 6개: 거부, 기록 비율, '0건'과 '기록 없음' 구별, 상한. 값은 모두 합성이다."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from conftest import END, NOW, always

from ops_agent import common, kube, prometheus

TEMPLATE_NAMES = ["db_connections", "latency_p95", "missing_volume", "pod_restarts", "received_volume", "reconnects"]
REPOSITORY = Path(__file__).resolve().parents[2]


def ask(prom, template, **kwargs):
    return prometheus.query(template, now=NOW, runner=prom, **kwargs)


def column(result, name):
    index = result["data"]["columns"].index(name)
    return [row[index] for row in result["data"]["rows"]]


def counter(increments):
    """{시각(END 기준 초 전): 그때 늘어난 양} 으로 누적 카운터를 만든다."""
    return lambda ts: 1000.0 + sum(amount for ago, amount in increments.items() if ts >= END - ago)


def test_exactly_six_templates():
    assert sorted(prometheus.templates()) == TEMPLATE_NAMES
    assert sorted(prometheus.list_templates()) == TEMPLATE_NAMES


def test_templates_use_only_documented_collector_metrics():
    documented = set(re.findall(r"collector_[a-z0-9_]+", (REPOSITORY / "docs/metrics.md").read_text(encoding="utf-8")))
    text = (Path(prometheus.__file__).with_name("templates.yaml")).read_text(encoding="utf-8")
    used = set(re.findall(r"collector_[a-z0-9_]+", text)) - {"collector_not_scraped"}
    assert used and used <= documented


@pytest.mark.parametrize("name", ["up", "received_volume; drop", "sum(rate(x[1m]))", "", "RECEIVED_VOLUME"])
def test_anything_outside_the_list_is_refused(prom, name):
    with pytest.raises(common.InputError):
        ask(prom, name)
    assert prom.calls == []


@pytest.mark.parametrize("minutes", [0, -1, 361, 10_000, 1.5, "60", True])
def test_range_is_limited_to_six_hours(prom, minutes):
    with pytest.raises(common.InputError):
        ask(prom, "reconnects", minutes=minutes)
    assert prom.calls == []


@pytest.mark.parametrize(
    "end",
    [
        (NOW + timedelta(minutes=5)).isoformat(),
        (NOW - timedelta(days=7, minutes=1)).isoformat(),
        "yesterday",
        "1d",
        "2026-12-02T09:00:00+09:00 or vector(1)",
    ],
)
def test_end_must_be_a_time_inside_retention(prom, end):
    with pytest.raises(common.InputError):
        ask(prom, "reconnects", end=end)
    assert prom.calls == []


def test_end_without_zone_is_korea_time(prom):
    result = ask(prom, "reconnects", minutes=10, end="2026-12-02T09:00:00")
    assert result["query"]["end"] == "2026-12-02T09:00:00+09:00"
    assert result["data"]["rows"][-1][0] == "12-02 09:00:00"


def test_stage_is_a_choice_and_only_for_latency(prom):
    with pytest.raises(common.InputError):
        ask(prom, "latency_p95", stage='x_bucket{a="b"}')
    with pytest.raises(common.InputError):
        ask(prom, "reconnects", stage="commit")
    assert prom.calls == []
    ask(prom, "latency_p95", stage="receive", minutes=5)
    assert any('collector_trade_to_receive_seconds_bucket{namespace="margin-watch"}[120s]' in expr for expr in prom.exprs)
    assert not any("collector_receive_to_commit" in expr for expr in prom.exprs)


def test_only_get_raw_query_range_is_called(prom):
    for name in TEMPLATE_NAMES:
        ask(prom, name, minutes=30)
    assert prom.calls
    for argv in prom.calls:
        assert argv[: len(kube.BASE_ARGS)] == list(kube.BASE_ARGS)
        assert argv[len(kube.BASE_ARGS) : -1] == ["get", "--raw"]
        assert urlsplit(argv[-1]).path == kube.PROMETHEUS_QUERY_RANGE


@pytest.mark.parametrize("minutes", [61, 80, 100, 215])
def test_a_steady_counter_is_the_same_in_every_row(prom, minutes):
    # 칸 폭이 30초 표본 간격의 배수가 아니면 칸마다 표본 수가 달라져 없던 증감이 보인다
    prom.add("reconnect", lambda ts: ts // 30)  # 30초마다 1씩 느는 합성 누적값
    result = ask(prom, "reconnects", minutes=minutes)
    step = result["coverage"]["step_seconds"]
    column = next(i for i, name in enumerate(result["data"]["columns"]) if name.startswith("reconnects"))
    assert step % 30 == 0
    assert {row[column] for row in result["data"]["rows"]} == {step // 30}


@pytest.mark.parametrize(
    "minutes, step, points", [(1, 60, 1), (60, 60, 60), (80, 90, 54), (90, 90, 60), (360, 360, 60)]
)
def test_at_most_sixty_points(prom, minutes, step, points):
    result = ask(prom, "reconnects", minutes=minutes)
    assert result["coverage"]["step_seconds"] == step
    assert result["coverage"]["expected_points"] == points
    assert len(result["data"]["rows"]) == points


def test_gap_is_reported_as_no_record_not_as_zero(prom):
    asleep = range(END - 240, END - 60)  # 합성: 4분 전부터 1분 전 직전까지 기록 없음
    prom.series.clear()
    prom.add("count_over_time(up", lambda ts: None if ts in asleep else 3)
    prom.add("collector_ws_reconnects_total", always(5))
    prom.add('state="BACKOFF"', always(0))  # lookback 이 이어 붙인 값처럼 빈 구간에도 값이 온다
    prom.add("collector_market_session_open", always(1))

    result = ask(prom, "reconnects", minutes=10)

    assert result["coverage"]["recorded_points"] == 7
    assert result["coverage"]["recorded_ratio"] == 0.7
    assert result["coverage"]["no_record"] == [{"from": "12-02 09:55:00", "to": "12-02 09:58:00"}]
    statuses = column(result, "status")
    assert statuses.count("no_record") == 3
    assert [value for value, status in zip(column(result, "backoff_seen"), statuses) if status == "no_record"] == [None] * 3
    assert [value for value, status in zip(column(result, "reconnects"), statuses) if status == "recorded"] == [0] * 7


def test_everything_missing_is_no_record(prom):
    prom.series.clear()
    result = ask(prom, "received_volume", minutes=5)
    assert result["coverage"]["recorded_points"] == 0
    assert column(result, "status") == ["no_record"] * 5


def test_an_increase_on_a_bucket_boundary_is_not_lost(prom):
    # 합성: 재접속 1회가 칸 경계(2분 전 정각)에, 1회가 경계 사이(150초 전)에 있다
    prom.add("collector_ws_reconnects_total", counter({120: 1, 150: 1}))
    result = ask(prom, "reconnects", minutes=5)
    assert column(result, "reconnects") == [0, 0, 2, 0, 0]
    assert result["data"]["summary"]["reconnects"]["sum"] == 2


def test_pod_change_and_counter_reset_are_summed_once(prom):
    old = lambda ts: 100.0 + (4 if ts >= END - 200 else 0) if ts <= END - 150 else None
    new = lambda ts: (2.0 if ts >= END - 60 else 0.0) if ts > END - 150 else None
    prom.add("collector_missing_volume_total", old, kind="reconnect", pod="a")
    prom.add("collector_missing_volume_total", new, kind="reconnect", pod="b")
    result = ask(prom, "missing_volume", minutes=5)
    assert result["data"]["summary"]["missing_contracts{kind=reconnect}"] == {"sum": 6, "max": 4, "cumulative_last": 2}


def received(prom, *, session, subscribed, trades, quotes, auction=0):
    prom.add("collector_messages_received_total", counter(trades), kind="trade", tr_id="H0IFCNT0")
    prom.add("collector_messages_received_total", counter(quotes), kind="quote", tr_id="H0IFASP0")
    prom.add('state="SUBSCRIBED"', always(subscribed))
    prom.add("collector_closing_auction", always(auction))
    prom.add("collector_market_session_open", always(session))
    return ask(prom, "received_volume", minutes=1)


@pytest.mark.parametrize(
    "state, expected",
    [
        (dict(session=1, subscribed=1, trades={30: 5}, quotes={30: 9}), "receiving"),
        (dict(session=1, subscribed=1, trades={}, quotes={30: 9}), "no_trades"),
        (dict(session=1, subscribed=1, trades={}, quotes={}), "subscribed_but_silent"),
        (dict(session=1, subscribed=0, trades={}, quotes={}), "not_subscribed"),
        (dict(session=1, subscribed=1, trades={}, quotes={30: 9}, auction=1), "closing_auction"),
        (dict(session=0, subscribed=0, trades={}, quotes={}), "session_closed"),
    ],
)
def test_receive_status_tells_zero_apart(prom, state, expected):
    assert column(received(prom, **state), "status") == [expected]


def test_collector_gone_while_prometheus_records(prom):
    result = ask(prom, "received_volume", minutes=1)
    assert column(result, "status") == ["collector_not_scraped"]
    assert sorted(result["data"]["no_series"]) == ["closing_auction", "received", "session_open", "subscribed"]


def test_latency_without_trades_has_no_value(prom):
    prom.add("histogram_quantile", always(float("nan")))
    result = ask(prom, "latency_p95", minutes=3)
    assert column(result, "p95_seconds") == [None, None, None]


def test_many_series_stay_under_the_output_limit(prom):
    for number in range(40):
        prom.add("kube_pod_container_status_restarts_total", counter({60: 1}), pod=f"pod-{number}", container="app")
    result = ask(prom, "pod_restarts", minutes=360)
    assert result["data"]["omitted_columns"] == 40 - prometheus.MAX_COLUMNS
    assert len(json.dumps(result, ensure_ascii=False)) < 24_000


def test_label_values_are_masked(prom):
    prom.add("hikaricp_connections_active", always(1), job="token=FAKEKEY123")
    result = ask(prom, "db_connections", minutes=1)
    assert "FAKEKEY123" not in json.dumps(result, ensure_ascii=False)


def test_prometheus_error_is_reported(prom):
    def broken(argv, timeout):
        return 0, b'{"status":"error","errorType":"bad_data"}', b""

    with pytest.raises(kube.KubectlError):
        prometheus.query("reconnects", now=NOW, runner=broken)


# ===== U6: 읽기 대상 네임스페이스 =====


def test_every_app_metric_is_bound_to_the_target_namespace():
    # 리플레이 환경(margin-watch-replay)이 같은 job 이름으로 뜬다. 네임스페이스 조건 없는 앱 지표가 있으면 실 조사에 리플레이 값이 섞인다
    text = (Path(prometheus.__file__).with_name("templates.yaml")).read_text(encoding="utf-8")
    exprs = re.findall(r"expr: (.+)", text)
    assert exprs
    for expr in exprs:
        for selector in re.findall(r"(?:collector_[a-z0-9_]+|\$\{metric\}_[a-z]+|hikaricp_[a-z_]+|kube_[a-z_]+)(\{[^}]*\})?", expr):
            assert 'namespace="$namespace"' in selector, expr


def test_default_target_is_the_real_namespace(prom):
    for name in TEMPLATE_NAMES:
        ask(prom, name, minutes=30)
    app = [expr for expr in prom.exprs if "count_over_time(up" not in expr]
    assert app and all('namespace="margin-watch"' in expr for expr in app)
    assert not any("margin-watch-replay" in expr for expr in prom.exprs)


def test_replay_target_reads_only_the_replay_namespace(prom, monkeypatch):
    monkeypatch.setattr(kube, "READ_NAMESPACE", kube.REPLAY_NAMESPACE)
    for name in TEMPLATE_NAMES:
        ask(prom, name, minutes=30)
    app = [expr for expr in prom.exprs if "count_over_time(up" not in expr]
    assert app and all('namespace="margin-watch-replay"' in expr for expr in app)
    assert not any('namespace="margin-watch"' in expr for expr in prom.exprs)
