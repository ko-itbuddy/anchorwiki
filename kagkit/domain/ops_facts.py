"""Validation of operational facts and detection of credentials in record input."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

from kagkit.domain.writer_rules import attrs_of

_IDEA_STATES = {"new", "trying", "adopted", "dropped"}
_AUTHORITY_END = frozenset("/?#\\\"'<>[]{}")
_URL_END = frozenset("#\\\"'<>{}")

CONNECTION_SECRET_MESSAGE = "접속 문자열에 자격 증명이 있습니다. PAYMENT_DB_URL처럼 환경 변수나 설정 이름을 기록하세요."


def is_unset_idea(row: Mapping[str, Any]) -> bool:
    return row.get("type") == "idea" and attrs_of(row).get("status") not in ("adopted", "dropped")


def idea_problem(attrs: Mapping[str, Any]) -> str:
    status = attrs.get("status")
    return "" if isinstance(status, str) and status in _IDEA_STATES else "idea.status에는 new, trying, adopted, dropped 중 하나가 필요합니다."


def find_connection_secret(text: str) -> str | None:
    """Return the kind of credential found, without returning any part of its value."""
    authority = -1
    in_url = False
    option = -1
    for pos, char in enumerate(text):
        if 0 <= authority <= pos:
            if char.isspace() or char in _AUTHORITY_END:
                authority = -1
            elif char == "@" and pos > authority:
                return "url credentials"
        if char == ":" and pos and text[pos - 1].isalnum() and text.startswith("://", pos):
            authority = pos + 3
            in_url = True
        if in_url and (char.isspace() or char in _URL_END):
            if option >= 0 and _password_option(text[option:pos]):
                return "password field"
            in_url = False
            option = -1
        elif in_url and option >= 0:
            if char == "&":
                if _password_option(text[option:pos]):
                    return "password field"
                option = pos + 1
            continue
        elif in_url and char == "?":
            option = pos + 1
            continue
        if char in "pP" and (not pos or not (text[pos - 1].isalnum() or text[pos - 1] == "_")):
            if _password_value(text, pos):
                return "password field"
    if option >= 0 and _password_option(text[option:]):
        return "password field"
    return None


def _password_option(option: str) -> bool:
    key, _, value = option.partition("=")
    return unquote(key).lower() in {"password", "pwd"} and bool(unquote(value))


def _password_value(text: str, pos: int) -> bool:
    word = text[pos:pos + 8].lower()
    if word == "password":
        pos += 8
    elif word.startswith("pwd"):
        pos += 3
    else:
        return False
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos == len(text) or text[pos] != "=":
        return False
    pos += 1
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos == len(text) or text[pos] == ";":
        return False
    return text[pos] not in "\"'" or (pos + 1 < len(text) and text[pos + 1] != text[pos])
