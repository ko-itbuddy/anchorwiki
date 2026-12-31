"""The documentation fields that may be kept from marketing services."""

from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass
from typing import Any, Iterator

from gungye_wiki.domain.design_unit import normalize_keywords
from gungye_wiki.domain.signs import is_word
from gungye_wiki.domain.tool_output import object_of

_PERSON = frozenset({
    "email", "emailaddress", "phone", "phonenumber", "userid", "deviceid", "externalid",
    "customerid", "brazeid", "amplitudeid", "firstname", "lastname", "fullname", "address", "ipaddress",
})
_MESSAGE_FIELDS = ("name", "channel", "subject", "title", "body", "text", "message", "html", "preheader", "template")
_ALLOWED_TEMPLATE_KEYS = frozenset({
    *_MESSAGE_FIELDS, "alert", "subtitle", "header", "footer", "cta", "button_text",
    "greeting", "copy", "description", "label",
})
_MAX_TEMPLATE_BYTES = 65_536
_MAX_TEMPLATE_DEPTH = 16
_MAX_JSON_UNWRAPS = 4
_MAX_TEMPLATE_NODES = 512
_ASCII_ALNUM = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
_TOKEN = _ASCII_ALNUM | frozenset("_.-")
_EMAIL_LOCAL = "_+.-"
_EMAIL_DOMAIN = "_.-"
_ASSIGNMENT_END = frozenset(",;}]\n\r")


def _skip(text: str, start: int, chars: str | frozenset[str]) -> int:
    while start < len(text) and text[start] in chars:
        start += 1
    return start


def _skip_whitespace(text: str, start: int) -> int:
    while start < len(text) and text[start].isspace():
        start += 1
    return start


def _placeholder_end(text: str, start: int) -> int:
    if not text.startswith("{{", start):
        return -1
    pos = _skip_whitespace(text, start + 2)
    wrapped = text.startswith("${", pos)
    if wrapped:
        pos += 2
    end = _skip(text, pos, _TOKEN)
    if end == pos or (wrapped and not text.startswith("}", end)):
        return -1
    pos = _skip_whitespace(text, end + int(wrapped))
    return pos + 2 if text.startswith("}}", pos) else -1


def _is_placeholder(text: str) -> bool:
    return _placeholder_end(text, 0) == len(text)


def _has_placeholder(text: str) -> bool:
    start = text.find("{{")
    while start != -1:
        if _placeholder_end(text, start) != -1:
            return True
        start = text.find("{{", start + 1)
    return False


def _has_email(text: str) -> bool:
    at = text.find("@")
    while at != -1:
        left = at
        while left > max(0, at - 64) and (text[left - 1].isalnum() or text[left - 1] in _EMAIL_LOCAL):
            left -= 1
        if left < at:
            end = at + 1
            limit = min(len(text), end + 255)
            seen_dot = False
            ascii_tld = 0
            while end < limit and (text[end].isalnum() or text[end] in _EMAIL_DOMAIN):
                ch = text[end]
                if seen_dot and ascii_tld >= 2 and not ch.isascii():
                    break
                if ch == ".":
                    seen_dot = end > at + 1
                    ascii_tld = 0
                elif seen_dot:
                    ascii_tld = ascii_tld + 1 if (ch.isascii() and ch.isalpha() and ascii_tld >= 0) else -1
                end += 1
            domain = text[at + 1:end]
            # A sentence-ending period is outside the address.
            if domain.endswith(".") and not domain.endswith(".."):
                domain = domain[:-1]
            host, dot, suffix = domain.rpartition(".")
            if (dot and host and not host.startswith(".") and ".." not in domain
                    and len(suffix) >= 2 and suffix.isascii() and suffix.isalpha()):
                return True
        at = text.find("@", at + 1)
    return False


def _international_phone(text: str, start: int) -> bool:
    if start and (text[start - 1].isalnum() or text[start - 1] == "_"):
        return False
    if start + 1 == len(text) or not text[start + 1].isdecimal():
        return False
    count = 0
    for char in text[start + 1:start + 21]:
        if char.isdecimal():
            count += 1
            if count >= 8:
                return True
        elif char not in " .()-":
            break
    return False


def _local_phone(text: str, start: int) -> bool:
    pos = start
    for shortest, longest in ((2, 3), (3, 4), (4, 4)):
        end = pos
        while end < min(len(text), pos + longest) and text[end].isdecimal():
            end += 1
        if end - pos < shortest:
            return False
        if shortest == 4:
            return end == len(text) or not text[end].isdecimal()
        if end == len(text) or text[end] not in "- .":
            return False
        pos = end + 1
    return False


def _has_phone(text: str) -> bool:
    after_digit = False
    for index, char in enumerate(text):
        digit = char.isdecimal()
        if (char == "+" and _international_phone(text, index)
                or digit and not after_digit and _local_phone(text, index)):
            return True
        after_digit = digit
    return False


def _placeholder_assignment(text: str, start: int) -> bool:
    pos = _skip_whitespace(text, start)
    if pos < len(text) and text[pos] in ('"', "'"):
        end = text.find(text[pos], pos + 1)
        return end != -1 and _is_placeholder(text[pos + 1:end].strip())
    end = _placeholder_end(text, pos)
    if end == -1:
        return False
    end = _skip(text, end, " \t")
    return end == len(text) or text[end] in _ASSIGNMENT_END


def _has_private_assignment(text: str) -> bool:
    if ":" not in text and "=" not in text:
        return False
    pos = 0
    starts: list[int] = []
    while pos < len(text):
        if text[pos] not in _TOKEN:
            starts.clear()
            pos += 1
            continue
        starts = [*starts[-2:], pos]
        end = _skip(text, pos, _TOKEN)
        after_quote = end + int(end < len(text) and text[end] in ('"', "'"))
        marker = _skip_whitespace(text, after_quote)
        if marker < len(text) and text[marker] in ":=" and _private_name(text[starts[0]:end]):
            if not _placeholder_assignment(text, marker + 1):
                return True
        if end == marker or after_quote != end or any(ch != " " for ch in text[end:marker]):
            starts.clear()
        pos = marker
    return False


def safe_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    if not value.isalpha() and (_has_email(value) or _has_phone(value) or _has_private_assignment(value)):
        raise ValueError("marketing documentation appears to contain customer information")
    return value.strip()


def marketing_url(url: str) -> str:
    place = urllib.parse.urlsplit(url)
    if (place.scheme != "https" or not place.hostname or place.username or place.password
            or any(char.isspace() for char in url)):
        raise ValueError("marketing origin_url must be a credential-free HTTPS address")
    if place.query:
        params = urllib.parse.parse_qsl(place.query, keep_blank_values=True)
        if len(params) != 1 or params[0][0] not in ("campaign_id", "canvas_id") or not is_word(params[0][1], "-_"):
            raise ValueError("marketing origin_url query must identify a campaign or Canvas")
    safe_text(urllib.parse.unquote(url))
    return url


@dataclass(frozen=True)
class MarketingDocument:
    title: str
    body: str
    keywords: tuple[str, ...]
    origin_url: str = ""
    revision: str = ""
    events: tuple[str, ...] = ()


def _entries(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return list(value.values())
    return [value] if isinstance(value, str) else []


def _name(value: Any) -> str:
    fields = object_of(value)
    name = value if isinstance(value, str) else (
        fields.get("event_type") or fields.get("eventType") or fields.get("event_name")
        or fields.get("eventName") or fields.get("custom_event_name") or fields.get("custom_event")
        or fields.get("event") or fields.get("name")
    )
    return safe_text(name)


def _private_name(name: str) -> bool:
    pos = 0
    words: list[str] = []
    while pos < len(name):
        if name[pos] not in _ASCII_ALNUM:
            pos += 1
            continue
        end = _skip(name, pos, _ASCII_ALNUM)
        words = [*words[-2:], name[pos:end].lower()]
        if any("".join(words[index:]) in _PERSON for index in range(len(words))):
            return True
        pos = end
    return False


def _properties(value: Any) -> Iterator[str]:
    entries = list(value.items()) if isinstance(value, dict) else [("", item) for item in _entries(value)]
    for key, item in entries:
        prop = object_of(item)
        name = key or str(prop.get("name") or prop.get("property_name") or prop.get("propertyName") or "")
        if not name and isinstance(item, str):
            name = item
        labels = {str(label).casefold() for label in _entries(prop.get("classifications"))}
        if not name or _private_name(name) or labels & {"pii", "sensitive"}:
            continue
        description = safe_text(prop.get("description"))
        yield f"- {safe_text(name)}" + (f" — {description}" if description else "")


def _chart_events(definition: Any) -> Iterator[str]:
    pending = [definition]
    while pending:
        item = pending.pop()
        if isinstance(item, list):
            pending.extend(reversed(item))
        elif isinstance(item, dict):
            for key in ("event_type", "eventType", "event_name", "eventName", "event"):
                if name := _name(item.get(key)):
                    yield name
            # Follow event definitions, not filters or result series.
            pending.extend(item[key] for key in ("events", "series", "steps", "definition", "params", "e", "e2") if key in item)


def _amplitude(data: dict[str, Any]) -> MarketingDocument:
    title = _name(data)
    description = safe_text(data.get("description") or data.get("meaning"))
    url = safe_text(data.get("chart_url") or data.get("chartUrl") or data.get("url"))
    props = list(_properties(data.get("properties") or data.get("event_properties") or data.get("eventProperties")))
    events = [_name(item) for item in _entries(data.get("events"))]
    events.extend(_chart_events(data.get("definition")))
    chart = bool(url or "definition" in data or data.get("object") == "chart")
    if not title or not (description or props or events or chart or data.get("object") == "event" or "description" in data):
        raise ValueError("Amplitude output needs a named event definition or saved chart")
    if not chart:
        events = [title, *events]
    keywords = normalize_keywords([title, safe_text(data.get("display_name")), *events])
    body = [description, *sorted(set(props)), *(f"- 이벤트: {event}" for event in sorted(set(filter(None, events))))]
    if chart and url:
        body.append(f"- 저장된 차트: {marketing_url(url)}")
    return MarketingDocument(title, "\n".join(filter(None, body)), keywords, marketing_url(url) if url else "",
                             events=tuple(sorted(set(filter(None, events)))))


def _unwrap_json_str(value: Any) -> Any:
    unwraps = 0
    while isinstance(value, str):
        start = value.lstrip()
        if not (start.startswith(("{", "[")) or (start.startswith('"') and value.rstrip().endswith('"'))):
            break
        if len(value.encode("utf-8")) > _MAX_TEMPLATE_BYTES:
            raise ValueError("Braze template exceeds size limit")
        if unwraps >= _MAX_JSON_UNWRAPS:
            raise ValueError("Braze template exceeds encoding depth")
        try:
            decoded = json.loads(value)
        except RecursionError:
            raise ValueError("Braze template exceeds nesting limit") from None
        except ValueError:
            break
        if not isinstance(decoded, str):
            return decoded
        value = decoded
        unwraps += 1
    return value


def _contains_placeholder(value: Any) -> bool:
    pending = [value]
    while pending:
        child = pending.pop()
        if isinstance(child, dict):
            pending.extend(child.values())
        elif isinstance(child, list):
            pending.extend(child)
        elif _has_placeholder(child):
            return True
    return False


def _keep_template_text(key: str | None, text: str) -> bool:
    if key is None:
        return _has_placeholder(text)
    if _private_name(key):
        return _is_placeholder(text.strip())
    return key.casefold() in _ALLOWED_TEMPLATE_KEYS or _has_placeholder(text)


def _screen_template(value: dict[str, Any] | list[Any]) -> Any:
    result: list[Any] = []
    # Revisit a container after its children so empty or private branches can be dropped.
    pending: list[tuple[Any, str | None, Any, int, bool]] = [(result, None, value, 0, False)]
    nodes = 1
    while pending:
        parent, key, child, depth, finished = pending.pop()
        if depth > _MAX_TEMPLATE_DEPTH:
            raise ValueError("Braze template exceeds nesting limit")
        if not finished:
            child = _unwrap_json_str(child)
            if isinstance(child, (dict, list)):
                nodes += len(child)
                if nodes > _MAX_TEMPLATE_NODES:
                    raise ValueError("Braze template exceeds node limit")
                filtered: dict[str, Any] | list[Any] = {} if isinstance(child, dict) else []
                pending.append((parent, key, filtered, depth, True))
                entries = reversed(child.items()) if isinstance(child, dict) else ((None, item) for item in reversed(child))
                pending.extend((filtered, name, item, depth + 1, False) for name, item in entries)
                continue
            if not isinstance(child, str) or not _keep_template_text(key, child):
                continue
            child = safe_text(child)
        elif key is not None and _private_name(key) and not _contains_placeholder(child):
            continue
        if child:
            if key is None:
                parent.append(child)
            else:
                parent[safe_text(key)] = child
    return result[0] if result else None


def _template_text(value: Any) -> str:
    decoded = _unwrap_json_str(value)
    if isinstance(decoded, (dict, list)):
        filtered = _screen_template(decoded)
        return json.dumps(filtered, ensure_ascii=False) if filtered else ""
    return safe_text(decoded)


def _messages(data: dict[str, Any]) -> Iterator[str]:
    for key in ("messages", "message_templates", "templates", "variants"):
        for item in _entries(data.get(key)):
            if isinstance(item, str):
                yield _template_text(item)
            else:
                message = object_of(item)
                for field in _MESSAGE_FIELDS:
                    if text := _template_text(message.get(field)):
                        yield f"- {field}: {text}"
                alert = message.get("alert")
                if text := _template_text(alert):
                    yield f"- alert: {text}"


def _braze(data: dict[str, Any]) -> MarketingDocument:
    title = safe_text(data.get("name"))
    if not title or not ({"description", "status", "archived", "draft", "enabled", "goal", "conversion_events",
                          "conversion_behaviors", "messages", "templates", "message_templates", "steps"} & data.keys()):
        raise ValueError("Braze output needs named campaign or Canvas details")
    status = safe_text(data.get("status"))
    if not status:
        status = next((flag for flag in ("archived", "draft", "enabled") if data.get(flag) is True), "")
        if not status and data.get("enabled") is False:
            status = "disabled"
    goal = _name(data.get("goal") or data.get("objective"))
    events = [
        name for key in ("conversion_events", "conversion_behaviors", "goal_events", "events")
        for item in _entries(data.get(key)) if (name := _name(item))
    ]
    behaviors = [safe_text(object_of(item).get("type")) for item in _entries(data.get("conversion_behaviors"))]
    body = [safe_text(data.get("description")), f"- 상태: {status}" if status else "", f"- 목적: {goal}" if goal else ""]
    body.extend(f"- 전환 목표: {behavior}" for behavior in sorted(set(filter(None, behaviors))))
    body.extend(f"- 전환 이벤트: {event}" for event in sorted(set(events)))
    for part in [data, *map(object_of, _entries(data.get("steps")))]:
        body.extend(_messages(part))
    return MarketingDocument(title, "\n".join(filter(None, body)), normalize_keywords([title, goal, *events, *behaviors]),
                             events=tuple(sorted(set(events))))


def marketing_document(kind: str, payload: dict[str, Any]) -> MarketingDocument:
    data = object_of(payload.get("data")) or payload
    data = next((data[key] for key in ("campaign", "canvas", "chart", "event") if isinstance(data.get(key), dict)), data)
    doc = _amplitude(data) if kind == "amplitude" else _braze(data)
    value = data.get("revision") or data.get("version") or data.get("updated_at") or data.get("last_edited")
    revision = safe_text(value) if not isinstance(value, int) or isinstance(value, bool) else str(value)
    return MarketingDocument(doc.title, doc.body, doc.keywords, doc.origin_url, revision, doc.events)


def event_code_links(event: str, source: str, file_url: str) -> tuple[str, ...]:
    """Link lines containing the exact quoted event name in a source file."""
    if not event.strip():
        return ()
    url = marketing_url(file_url).split("#", 1)[0]
    spellings = tuple(f"{quote}{event}{quote}" for quote in ("\"", "'", "`") if quote not in event)
    return tuple(f"{url}#L{number}" for number, line in enumerate(source.splitlines(), 1)
                 if any(spelling in line for spelling in spellings))
