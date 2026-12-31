"""Validation of operational facts and detection of credentials in record input."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote, urlsplit

from gungye_wiki.domain.writer_rules import attrs_of

_IDEA_STATES = {"new", "trying", "adopted", "dropped"}
_PASSWORD_KEYS = frozenset({"password", "pwd", "passwd"})
_LIBPQ_KEYS = frozenset({
    "application_name", "fallback_application_name", "options", "connect_timeout",
    "client_encoding", "target_session_attrs", "channel_binding", "sslmode",
    "sslcompression", "sslcert", "sslkey", "sslkeylogfile", "sslrootcert", "sslcrl",
    "sslcrldir", "sslsni", "sslpassword", "ssl_min_protocol_version",
    "ssl_max_protocol_version", "sslnegotiation", "require_auth", "krbsrvname", "gsslib",
    "gssencmode", "gssdelegation", "keepalives", "keepalives_idle", "keepalives_interval",
    "keepalives_count", "tcp_user_timeout", "requirepeer", "passfile",
    "load_balance_hosts", "service", "host", "hostaddr", "port", "dbname", "user",
    "requiressl",
})
_CONNECTION_KEYS = _LIBPQ_KEYS | frozenset({
    "server", "address", "addr", "database", "username", "uid", "user_id", "dsn", "driver",
})
_URL_END = frozenset("#\\\"'<>")
_WRAPPER_END = {"[": "]", "(": ")", "{": "}"}

CONNECTION_SECRET_MESSAGE = "접속 문자열에 자격 증명이 있습니다. PAYMENT_DB_URL처럼 환경 변수나 설정 이름을 기록하세요."


def is_unset_idea(row: Mapping[str, Any]) -> bool:
    return row.get("type") == "idea" and attrs_of(row).get("status") not in ("adopted", "dropped")


def idea_problem(attrs: Mapping[str, Any]) -> str:
    status = attrs.get("status")
    return "" if isinstance(status, str) and status in _IDEA_STATES else "idea.status에는 new, trying, adopted, dropped 중 하나가 필요합니다."


def find_connection_secret(text: str, *, allow_password_only: bool = True) -> str | None:
    """Return the kind of credential found, without returning any part of its value."""
    pos = 0
    dsn_mode = ""
    dsn_field = password_field = False
    wrappers: list[str] = []
    # A quoted text field can end a connection string before the end of the input.
    quote = ""
    while pos < len(text):
        if _url_starts_at(text, pos):
            pos, found = _scan_url(text, pos, wrappers[-1] if wrappers else "")
            if found:
                return found
            dsn_mode = ""
            dsn_field = password_field = False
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
            elif text[pos] in _WRAPPER_END:
                wrappers.append(_WRAPPER_END[text[pos]])
            elif wrappers and text[pos] == wrappers[-1]:
                wrappers.pop()
            if text[pos] != ";" or dsn_mode != "odbc":
                dsn_mode = ""
                dsn_field = password_field = False
            pos += 1
            continue
        equals = _after_space(text, key_end)
        if equals == len(text) or text[equals] != "=":
            pos = equals
            dsn_mode = ""
            dsn_field = password_field = False
            continue
        value = _after_space(text, equals + 1)
        key = text[pos:key_end].lower()
        dsn_field = dsn_field or key in _CONNECTION_KEYS
        if key in _PASSWORD_KEYS and _has_password(text, value, dsn_mode=dsn_mode, quote=quote):
            password_field = True
        if password_field and (dsn_field or allow_password_only):
            return "password field"
        pos, found = _scan_value(text, value, quote, wrappers[-1] if wrappers else "")
        if found:
            return found
        if pos < len(text) and text[pos] == ";" and _odbc_terminator(text, pos, quote):
            dsn_mode = "odbc"
            pos += 1
        elif pos < len(text) and text[pos].isspace():
            dsn_mode = "libpq"
        else:
            dsn_mode = ""
            dsn_field = password_field = False
    return None


def _url_starts_at(text: str, pos: int) -> bool:
    return (
        text[pos] == ":" and pos > 0
        and (text[pos - 1].isalnum() or text[pos - 1] in "+.-")
        and text.startswith("://", pos)
    )


def _scan_url(text: str, colon: int, wrapper: str, *, in_field: bool = False) -> tuple[int, str | None]:
    start = colon
    while start > 0:
        char = text[start - 1]
        if not (char.isascii() and (char.isalnum() or char in "+.-")):
            break
        start -= 1
    pos = colon + 3
    authority = True
    bracketed_host = False
    query = False
    nested: list[str] = []
    while pos < len(text):
        char = text[pos]
        if char.isspace() or char in _URL_END:
            break
        if authority and char == "[":
            bracketed_host = True
        elif bracketed_host:
            if char == "]":
                bracketed_host = False
        elif char == ";" and in_field and not query and _odbc_terminator(text, pos, ""):
            break
        elif char in "/?":
            authority = False
            query = query or char == "?"
        elif char in _WRAPPER_END:
            nested.append(_WRAPPER_END[char])
        elif nested and char == nested[-1]:
            nested.pop()
        elif not nested and char == wrapper:
            break
        pos += 1
    return pos, _url_problem(text[start:pos], colon - start)


def _url_problem(candidate: str, colon: int) -> str | None:
    # A scheme-like prefix in prose can still introduce a credential-bearing authority.
    first = candidate[0]
    url = candidate if first.isascii() and first.isalpha() else candidate[colon + 1:]
    try:
        parts = urlsplit(url)
        netloc, query = parts.netloc, parts.query
    except ValueError:
        # A malformed host must not hide userinfo or query options.
        before_query, _, query = candidate[colon + 3:].partition("?")
        netloc = before_query.partition("/")[0]
    if "@" in netloc:
        return "url credentials"
    if _query_has_password(query):
        return "password field"
    return None


def _query_has_password(query: str) -> bool:
    for option in query.split("&"):
        key, _, value = option.partition("=")
        if _option_key(key) in _PASSWORD_KEYS:
            if value:
                return True
        elif any(_password_option(part) for part in option.split(";")[1:]):
            return True
    return False


def _password_option(option: str) -> bool:
    key, _, value = option.partition("=")
    return bool(value) and _option_key(key) in _PASSWORD_KEYS


def _option_key(key: str) -> str:
    return unquote(key.replace("+", " ")).lower()


def _after_space(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def _identifier_end(text: str, pos: int) -> int:
    while pos < len(text) and (text[pos].isalnum() or text[pos] == "_"):
        pos += 1
    return pos


def _has_password(text: str, pos: int, *, dsn_mode: str, quote: str) -> bool:
    if pos == len(text) or text[pos] == quote:
        return False
    first = text[pos]
    if first in "\"'":
        return pos + 1 < len(text) and text[pos + 1] != first
    if first == "{" and text.startswith("{}", pos) and not text.startswith("{}}", pos):
        return dsn_mode != "odbc" and not text.startswith(";", pos + 2)
    if first != ";" or dsn_mode == "libpq":
        return True
    next_field = pos + 1
    if (not dsn_mode and next_field < len(text) and text[next_field].isspace()
            and _starts_pair(text, _after_space(text, next_field))):
        return True
    return not _odbc_terminator(text, pos, quote)


def _odbc_terminator(text: str, pos: int, quote: str) -> bool:
    # A semicolon can close an empty ODBC field if the next field has a key.
    next_field = pos + 1
    if next_field == len(text) or text[next_field].isspace() or text[next_field] in (";", quote):
        return True
    return _starts_pair(text, next_field)


def _starts_pair(text: str, pos: int) -> bool:
    end = _identifier_end(text, pos)
    return end > pos and text.startswith("=", _after_space(text, end))


def _scan_value(text: str, pos: int, quote: str, wrapper: str) -> tuple[int, str | None]:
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
    wrappers: list[str] = []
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
            url_wrapper = wrappers[-1] if wrappers else ("}" if close == "}" else wrapper)
            pos, found = _scan_url(text, pos, url_wrapper, in_field=not close)
            if found:
                return pos, found
            continue
        if char in _WRAPPER_END:
            wrappers.append(_WRAPPER_END[char])
        elif wrappers and char == wrappers[-1]:
            wrappers.pop()
        pos += 1
    return pos, None
