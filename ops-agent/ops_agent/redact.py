"""키처럼 보이는 문자열 가림. 도구가 내보내는 모든 문자열에 적용한다.

놓치는 것이 있을 수 있는 '모양 찾기'다. 비밀값이 로그에 남지 않게 하는 것이 먼저이고 이것은 두 번째 방어선이다.
"""

from __future__ import annotations

import re
from typing import Any

MASK = "<가림>"

_SECRET_NAME = r"(?:app_?key|app_?secret|sec_?key|secret|token|password|passwd|authorization|approval_?key)"

# 이름=값, 이름: 값, "이름":"값". 이름 앞뒤에 다른 글자가 붙어도 잡는다(KIS_APP_SECRET, accessToken).
# 'kubectl describe' 의 '<set to the key ... in secret ...>' 는 값이 아니라 참조라 남긴다.
_NAMED_VALUE = re.compile(
    r"(?P<head>[\w.\-]{0,40}?" + _SECRET_NAME + r"[\w.\-]{0,40}"
    r"(?:\\?[\"'])?[ \t]*[=:][ \t]*)"
    r"(?!<set to the key |" + MASK + r")"
    r"(?P<value>(?:(?:Bearer|Basic)[ \t]+)?+"
    r"(?:\\?\"(?!" + MASK + r")[^\"\r\n]*?\\?\"|'(?!" + MASK + r")[^'\r\n]*'"
    r"|(?!" + MASK + r")[^\s,;&\"'\\}\])]+))",
    re.IGNORECASE | re.ASCII,
)
_BEARER = re.compile(r"\b(Bearer)[ \t]+[A-Za-z0-9._~+/\-]{8,}=*", re.IGNORECASE)
_JWT = re.compile(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*")
_SLACK_WEBHOOK = re.compile(r"(?:https?://)?hooks\.slack(?:-gov)?\.com/[^\s\"'<>]+", re.IGNORECASE)
_URL_PASSWORD = re.compile(r"(?P<head>[a-z][a-z0-9+.\-]*://[^\s/:@]+:)[^\s/@]+@", re.IGNORECASE)
# 앞뒤가 글자·'-' 이면 계좌번호가 아니라 이름의 일부로 본다(CronJob 파드: pg-backup-29936010-77bcd)
_ACCOUNT = re.compile(r"(?<![A-Za-z0-9\-])\d{8}-\d{2}(?![A-Za-z0-9\-])")
_LONG_CHUNK = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{32,}={0,2}")
_HEX = re.compile(r"[0-9a-fA-F]+\Z")
_SECRET_KEY_ONLY = re.compile(_SECRET_NAME, re.IGNORECASE)


def _mask_chunk(match: re.Match[str]) -> str:
    chunk = match.group(0)
    if match.string[: match.start()].endswith("sha256:"):
        return chunk  # 이미지 digest
    body = chunk.rstrip("=")
    if _HEX.match(body):
        return MASK
    # base64 모양: 대문자·소문자·숫자가 모두 있어야 한다. 소문자 경로(/var/lib/...)는 남는다.
    mixed = any(c.isupper() for c in body) and any(c.islower() for c in body) and any(c.isdigit() for c in body)
    return MASK if mixed else chunk


def redact(text: str) -> str:
    text = _SLACK_WEBHOOK.sub(MASK, text)
    text = _JWT.sub(MASK, text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} {MASK}", text)
    text = _NAMED_VALUE.sub(lambda m: m.group("head") + MASK, text)
    text = _URL_PASSWORD.sub(lambda m: f"{m.group('head')}{MASK}@", text)
    text = _LONG_CHUNK.sub(_mask_chunk, text)
    return _ACCOUNT.sub(MASK, text)


def redact_tree(value: Any) -> Any:
    """dict·list 안의 모든 문자열을 가린다. 이름이 비밀값 이름인 칸은 문자열 값을 통째로 가린다."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if isinstance(item, str) and item and isinstance(key, str) and _SECRET_KEY_ONLY.search(key):
                result[redact(key)] = MASK
            else:
                result[redact(key) if isinstance(key, str) else key] = redact_tree(item)
        return result
    if isinstance(value, (list, tuple)):
        return [redact_tree(item) for item in value]
    return value
