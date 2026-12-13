"""실행기 설정(ops-agent/actions.yaml). 비밀값은 여기에 없다(Slack 토큰은 환경변수만)."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

OPS_AGENT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = OPS_AGENT_DIR / "actions.yaml"
_WINDOW = re.compile(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)")


class ConfigError(ValueError):
    """설정 파일이 기대한 모양이 아니다."""


@dataclass(frozen=True)
class Config:
    expiry_seconds: int
    max_per_day: int
    risk_restarts_per_day: int
    risk_restart_interval_minutes: int
    collector_actions_enabled: bool
    collector_starts_per_day: int
    stalled_trade_seconds: int
    not_subscribed_seconds: int
    quiet_windows: tuple[tuple[int, int], ...]  # 평일 KST, 자정부터의 분 [시작, 끝)
    verify_seconds: int
    inbox_seconds: int
    sweep_seconds: int


def _window(text: object, path: Path) -> tuple[int, int]:
    match = _WINDOW.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ConfigError(f"{path}: quiet window must look like HH:MM-HH:MM")
    h1, m1, h2, m2 = (int(group) for group in match.groups())
    start, end = h1 * 60 + m1, h2 * 60 + m2
    if start >= end:
        raise ConfigError(f"{path}: quiet window must not cross midnight")
    return start, end


def load(path: Path = DEFAULT_CONFIG) -> Config:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    names = {field.name for field in fields(Config)}
    unknown, missing = sorted(set(data) - names), sorted(names - set(data))
    if unknown or missing:
        raise ConfigError(f"{path}: unknown keys {unknown}, missing keys {missing}")
    values = dict(data)
    if not isinstance(values["collector_actions_enabled"], bool):
        raise ConfigError(f"{path}: collector_actions_enabled must be true or false")
    windows = values["quiet_windows"]
    if not isinstance(windows, list):
        raise ConfigError(f"{path}: quiet_windows must be a list")
    values["quiet_windows"] = tuple(_window(item, path) for item in windows)
    for field in fields(Config):
        if field.type == "int":
            value = values[field.name]
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ConfigError(f"{path}: {field.name} must be a positive integer")
    if values["expiry_seconds"] > 3600:
        raise ConfigError(f"{path}: expiry_seconds must be 3600 or less")
    return Config(**values)
