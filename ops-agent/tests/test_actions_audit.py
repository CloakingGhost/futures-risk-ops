"""해시 체인 감사 로그: 한 줄을 고치면 검증이 실패한다(카드 Day 15 L103). 값은 합성."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from actions_support import Clock, World

from ops_agent.actions import audit as audit_mod
from ops_agent.actions import cli
from ops_agent.actions.audit import AuditError, AuditLog


def _log(tmp_path: Path, count: int = 5) -> tuple[AuditLog, Path]:
    log = AuditLog(tmp_path, Clock())
    for index in range(count):
        log.append("requested", actor="cli:fake-user", request_id=f"0000000{index}", note=f"합성 {index}")
    return log, next(tmp_path.glob("audit-*.jsonl"))


def _rewrite(path: Path, lines: list[str]) -> None:
    path.write_text("".join(lines), encoding="utf-8", newline="\n")


def test_chain_verifies_and_each_line_points_to_the_previous_hash(tmp_path):
    log, path = _log(tmp_path)
    lines = audit_mod.read_lines([path])
    assert [item["seq"] for item in lines] == [1, 2, 3, 4, 5]
    assert lines[0]["prev"] == audit_mod.GENESIS
    assert all(lines[i]["prev"] == lines[i - 1]["hash"] for i in range(1, 5))
    verdict = audit_mod.verify_dir(tmp_path)
    assert verdict.ok and verdict.count == 5 and verdict.last_hash == log.last_hash


def test_changing_one_character_fails_verification_at_that_line(tmp_path):
    _, path = _log(tmp_path)
    raw = path.read_text(encoding="utf-8").splitlines(keepends=True)
    raw[2] = raw[2].replace("합성 2", "합성 9")
    _rewrite(path, raw)
    verdict = audit_mod.verify_dir(tmp_path)
    assert not verdict.ok and verdict.bad_seq == 3 and "hash" in verdict.reason


@pytest.mark.parametrize("damage", ["delete", "swap", "recompute_one"])
def test_deleting_reordering_or_rehashing_one_line_is_detected(tmp_path, damage):
    _, path = _log(tmp_path)
    raw = path.read_text(encoding="utf-8").splitlines(keepends=True)
    if damage == "delete":
        del raw[1]
    elif damage == "swap":
        raw[1], raw[2] = raw[2], raw[1]
    else:
        # 고친 줄의 hash 까지 다시 계산해도 다음 줄의 prev 가 맞지 않는다
        item = json.loads(raw[1])
        item["detail"]["note"] = "고침"
        body = {key: value for key, value in item.items() if key != "hash"}
        item["hash"] = audit_mod.line_hash(item["prev"], body)
        raw[1] = json.dumps(item, ensure_ascii=False) + "\n"
    _rewrite(path, raw)
    assert not audit_mod.verify_dir(tmp_path).ok


def test_truncation_passes_the_chain_but_fails_the_outside_anchor(tmp_path):
    log, path = _log(tmp_path)
    anchor_line = audit_mod.read_lines([path])[-1]
    seq, prefix = anchor_line["seq"], anchor_line["hash"][: audit_mod.ANCHOR_CHARS]
    raw = path.read_text(encoding="utf-8").splitlines(keepends=True)
    _rewrite(path, raw[:-1])  # 끝 줄을 잘라 냄
    lines = audit_mod.read_lines([path])
    assert audit_mod.verify_lines(lines).ok  # 체인만으로는 못 잡는다
    assert not audit_mod.check_anchor(lines, seq, prefix)  # PC 밖 고정점으로 잡는다


def test_chain_continues_across_months(tmp_path):
    clock = Clock()
    log = AuditLog(tmp_path, clock)
    log.append("daemon_started", actor="executor")
    clock.advance(31 * 24 * 3600)
    log.append("daemon_started", actor="executor")
    assert len(list(tmp_path.glob("audit-*.jsonl"))) == 2
    assert audit_mod.verify_dir(tmp_path).ok


def test_opening_a_broken_log_fails_and_external_edits_are_noticed(tmp_path):
    log, path = _log(tmp_path)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write('{"seq": 6, "event": "approved"}\n')
    with pytest.raises(AuditError):
        AuditLog(tmp_path, Clock())
    with pytest.raises(AuditError):
        log.lines()


def test_lines_are_written_with_lf_only(tmp_path):
    _, path = _log(tmp_path, 2)
    assert b"\r\n" not in path.read_bytes()


def test_no_secret_shaped_values_in_the_log_of_a_normal_flow(tmp_path):
    world = World(tmp_path)
    request = world.propose()
    world.daemon.approve(request.id, world.slack_click(request.id))
    text = "".join(p.read_text(encoding="utf-8") for p in world.store.audit_dir.glob("audit-*.jsonl"))
    for shape in ("xoxb-", "xapp-", "hooks.slack.com", "KIS_APP"):
        assert shape not in text


def test_verify_audit_command_exit_codes(tmp_path, capsys):
    world = World(tmp_path)
    request = world.propose()
    world.daemon.approve(request.id, world.slack_click(request.id))
    data = ["--data-dir", str(world.store.data_dir)]
    assert cli.main([*data, "verify-audit", "--check-approvals"]) == 0
    out = capsys.readouterr().out
    assert "without valid approval: 0" in out
    last = world.audit.lines()[-1]
    anchor = f"{last['seq']}:{last['hash'][:12]}"
    assert cli.main([*data, "verify-audit", "--anchor", anchor]) == 0
    assert cli.main([*data, "verify-audit", "--anchor", f"{last['seq']}:000000000000"]) == 1
    # 한 글자 고친 복사본
    path = next(world.store.audit_dir.glob("audit-*.jsonl"))
    copy = tmp_path / "copy.jsonl"
    copy.write_text(path.read_text(encoding="utf-8").replace("risk", "riks", 1), encoding="utf-8", newline="\n")
    assert cli.main([*data, "verify-audit", "--file", str(copy)]) == 1
    assert "FAIL" in capsys.readouterr().out
