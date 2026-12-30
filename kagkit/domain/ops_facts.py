"""Validation of operational facts and detection of credentials in record input."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

from kagkit.domain.writer_rules import attrs_of

_IDEA_STATES = {"new", "trying", "adopted", "dropped"}
_PASSWORD_KEYS = frozenset({"password", "pwd", "passwd"})
_URL_END = frozenset("#\\\"'<>]){}")

CONNECTION_SECRET_MESSAGE = "접속 문자열에 자격 증명이 있습니다. PAYMENT_DB_URL처럼 환경 변수나 설정 이름을 기록하세요."


def is_unset_idea(row: Mapping[str, Any]) -> bool:
    return row.get("type") == "idea" and attrs_of(row).get("status") not in ("adopted", "dropped")


def idea_problem(attrs: Mapping[str, Any]) -> str:
    status = attrs.get("status")
    return "" if isinstance(status, str) and status in _IDEA_STATES else "idea.status에는 new, trying, adopted, dropped 중 하나가 필요합니다."


def find_connection_secret(text: str) -> str | None:
    """Return the kind of credential found, without returning any part of its value."""
    pos = 0
    previous_pair = False
    # A quoted text field can end a connection string before the end of the input.
    quote = ""
    while pos < len(text):
        if _url_starts_at(text, pos):
            pos, found = _scan_url(text, pos + 3)
            if found:
                return found
            previous_pair = False
            continue
        if text[pos].isspace():
            pos = _after_space(text, pos)
            continue
        key_end = _identifier_end(text, pos)
        if key_end == pos:
            if text[pos] == quote:
                quote = ""
            elif not quote and text[pos] in "\"'":
                quote = text[pos]
            elif quote and text[pos] == "\\" and text[pos + 1:pos + 2] in (quote, "\\"):
                pos += 1
            pos += 1
            previous_pair = False
            continue
        equals = _after_space(text, key_end)
        if equals == len(text) or text[equals] != "=":
            pos = equals
            previous_pair = False
            continue
        value = _after_space(text, equals + 1)
        if text[pos:key_end].lower() in _PASSWORD_KEYS:
            if _has_password(text, value, libpq=previous_pair, quote=quote):
                return "password field"
        pos, found = _scan_value(text, value, quote)
        if found:
            return found
        previous_pair = pos < len(text) and text[pos].isspace()
    return None


def _url_starts_at(text: str, pos: int) -> bool:
    return (
        text[pos] == ":" and pos > 0
        and (text[pos - 1].isalnum() or text[pos - 1] in "+.-")
        and text.startswith("://", pos)
    )


def _scan_url(text: str, pos: int, *, in_field: bool = False) -> tuple[int, str | None]:
    authority = True
    bracketed_host = False
    option = None
    while pos < len(text):
        char = text[pos]
        if authority and char == "[":
            bracketed_host = True
        elif authority and bracketed_host and char == "]":
            bracketed_host = False
        elif char.isspace() or char in _URL_END:
            break
        elif char == ";" and in_field and option is None and _odbc_terminator(text, pos, ""):
            break
        elif authority and char == "@":
            return pos, "url credentials"
        elif char == "/":
            authority = False
        elif char == "?" and option is None:
            authority = False
            option = pos + 1
        elif option is not None and char in "&;":
            if _password_option(text[option:pos]):
                return pos, "password field"
            option = pos + 1
        pos += 1
    if option is not None and _password_option(text[option:pos]):
        return pos, "password field"
    return pos, None


def _password_option(option: str) -> bool:
    key, _, value = option.partition("=")
    key = unquote(key.replace("+", " ")).lower()
    return key in _PASSWORD_KEYS and bool(unquote(value.replace("+", " ")))


def _after_space(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def _identifier_end(text: str, pos: int) -> int:
    while pos < len(text) and (text[pos].isalnum() or text[pos] == "_"):
        pos += 1
    return pos


def _has_password(text: str, pos: int, *, libpq: bool, quote: str) -> bool:
    if pos == len(text) or text[pos] == quote:
        return False
    first = text[pos]
    if first in "\"'":
        return pos + 1 < len(text) and text[pos + 1] != first
    if first == "{" and not libpq:
        return not text.startswith("{}", pos) or text.startswith("{}}", pos)
    if first != ";" or libpq:
        return True
    return not _odbc_terminator(text, pos, quote)


def _odbc_terminator(text: str, pos: int, quote: str) -> bool:
    # A semicolon can close an empty ODBC field if the next field has a key.
    next_field = pos + 1
    if next_field == len(text) or text[next_field].isspace() or text[next_field] in (";", quote):
        return True
    end = _identifier_end(text, next_field)
    equals = _after_space(text, end)
    return end > next_field and equals < len(text) and text[equals] == "="


def _scan_value(text: str, pos: int, quote: str) -> tuple[int, str | None]:
    """Consume a field value, checking URLs embedded in fields as well as prose."""
    if pos == len(text) or text[pos] == quote:
        return pos, None
    first = text[pos]
    if first == "{":
        close = "}"
    elif first in "\"'":
        close = first
    else:
        close = ""
    if close:
        pos += 1
    while pos < len(text):
        char = text[pos]
        if char == close:
            if close == "}" and text.startswith("}}", pos):
                pos += 2
                continue
            return pos + 1, None
        if not close:
            if char.isspace() or char in ",)]}" or char == quote:
                break
            if char == ";" and _odbc_terminator(text, pos, quote):
                break
        if char == "\\" and close != "}":
            pos = min(pos + 2, len(text))
            continue
        if _url_starts_at(text, pos):
            pos, found = _scan_url(text, pos + 3, in_field=not close)
            if found:
                return pos, found
            continue
        pos += 1
    return pos, None
