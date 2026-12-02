"""가림 시험. 비밀처럼 보이는 값은 모두 가짜이고, 비밀 검사 도구가 오해하지 않게 실행할 때 조립한다."""

from __future__ import annotations

import pytest

from ops_agent.redact import MASK, redact, redact_tree

FAKE_JWT = ".".join(["eyJ" + "mYWtl", "eyJ" + "mYWtl", "sig" + "fake"])
FAKE_WEBHOOK = "https://hooks.slack.com/" + "services/T0000/B0000/" + "x" * 12
FAKE_BASE64 = "Ab3dEf6hIj" * 4 + "=="
FAKE_HEX = "0123456789abcdef" * 2


@pytest.mark.parametrize(
    "text, secret",
    [
        ("appkey=FAKEKEY123", "FAKEKEY123"),
        ("appsecret: FAKESECRET123", "FAKESECRET123"),
        ("KIS_APP_SECRET=FAKEVALUE9 next", "FAKEVALUE9"),
        ("POSTGRES_PASSWORD=pw-fake", "pw-fake"),
        ('{"approval_key":"fake-approval-1"}', "fake-approval-1"),
        ('{\\"approval_key\\":\\"fake-approval-2\\"}', "fake-approval-2"),
        ("password: 'two words fake'", "two words fake"),
        ("GET /x?token=fakeTok&y=1", "fakeTok"),
        ("accessToken=fakeTok2", "fakeTok2"),
        ("Authorization: Bearer fake.bearer-value", "fake.bearer-value"),
        ("header Bearer abcdefgh12345 end", "abcdefgh12345"),
        (f"jwt {FAKE_JWT} end", FAKE_JWT),
        (f"posting to {FAKE_WEBHOOK} failed", "hooks.slack.com"),
        (f"value {FAKE_BASE64} end", FAKE_BASE64.rstrip("=")),
        (f"value {FAKE_HEX} end", FAKE_HEX),
        ("jdbc postgres://reader:fakepw@db:5432/x", "fakepw"),
        ("account 12345678-01 rejected", "12345678-01"),
    ],
)
def test_secret_looking_values_are_masked(text, secret):
    masked = redact(text)
    assert secret not in masked
    assert MASK in masked


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-02T09:17:04.123+09:00 INFO ingest stats trades=100 quotes=200",
        "pod collector-7684cd69d6-dhb2f restarted",
        # CronJob 파드 이름은 '8자리-숫자' 모양을 품을 수 있다(계좌번호 모양과 겹친다)
        "pod pg-backup-29936010-77bcd Completed",
        "job pg-backup-29936010-12 done",
        "prometheus-kube-prometheus-stack-prometheus-0",
        "backup file futures_risk_ops-20261202-063000.dump",
        "data dir /var/lib/postgresql/data/pgdata/pg_wal",
        "/api/v1/namespaces/monitoring/services/loki:3100/proxy",
        "image sha256:" + "a1" * 32,
        "collector_token_expiry_timestamp_seconds 0.0",
        "o.s.b.w.embedded.tomcat.TomcatWebServer : Tomcat started on port 8081",
        "KIS_APP_KEY:  <set to the key 'KIS_APP_KEY' in secret 'kis-keys'>  Optional: false",
        "secretKeyRef:\n  name: kis-keys",
        "gap detected: missing=457 contracts",
    ],
)
def test_ordinary_operations_text_is_unchanged(text):
    assert redact(text) == text


def test_masking_twice_changes_nothing():
    once = redact('appkey=FAKEKEY123 "password": "fake pw" Authorization: Bearer abcdefgh123')
    assert redact(once) == once


def test_tree_masks_strings_and_values_under_secret_names():
    tree = {"rows": [["appkey=FAKEKEY123", 3, None]], "password": "plain", "meta": {"token_count": 5}}
    assert redact_tree(tree) == {"rows": [[f"appkey={MASK}", 3, None]], "password": MASK, "meta": {"token_count": 5}}
