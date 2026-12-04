"""응답기 설정(ops-agent/responder.yaml). 비밀값은 여기에 없다."""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path

import yaml

OPS_AGENT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = OPS_AGENT_DIR / "responder.yaml"


class ConfigError(ValueError):
    """설정 파일이 기대한 모양이 아니다."""


@dataclass(frozen=True)
class Config:
    alerts: tuple[str, ...]
    model: str
    poll_seconds: int
    batch_seconds: int
    queue_max: int
    max_per_hour: int
    max_per_day: int
    late_minutes: int
    timeout_seconds: int
    lookback_minutes: int
    min_post_delay_seconds: int
    runbook_base: str


def load(path: Path = DEFAULT_CONFIG) -> Config:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    names = {field.name for field in fields(Config)}
    unknown, missing = sorted(set(data) - names), sorted(names - set(data))
    if unknown or missing:
        raise ConfigError(f"{path}: unknown keys {unknown}, missing keys {missing}")
    values = dict(data)
    alerts = values["alerts"]
    if not isinstance(alerts, list) or not alerts or not all(isinstance(name, str) and name for name in alerts):
        raise ConfigError(f"{path}: alerts must be a non-empty list of names")
    values["alerts"] = tuple(alerts)
    for field in fields(Config):
        if field.type == "int" and (not isinstance(values[field.name], int) or values[field.name] < 1):
            raise ConfigError(f"{path}: {field.name} must be a positive integer")
        if field.type == "str" and (not isinstance(values[field.name], str) or not values[field.name]):
            raise ConfigError(f"{path}: {field.name} must be a non-empty string")
    if not values["runbook_base"].startswith("https://"):
        raise ConfigError(f"{path}: runbook_base must be an https URL")
    return Config(**values)
