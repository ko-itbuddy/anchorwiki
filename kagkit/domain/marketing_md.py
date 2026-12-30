"""The documentation fields that may be kept from marketing services."""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, Iterator

from kagkit.domain.design_unit import normalize_keywords
from kagkit.domain.signs import is_word
from kagkit.domain.tool_output import object_of

_PRIVATE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\w)\+\d[\d .()-]{7,}\d|"
    r"(?<!\d)\d{2,3}[- .]\d{3,4}[- .]\d{4}(?!\d)",
    re.IGNORECASE,
)
_PERSON = frozenset({
    "email", "emailaddress", "phone", "phonenumber", "userid", "deviceid", "externalid",
    "customerid", "brazeid", "amplitudeid", "firstname", "lastname", "fullname", "address", "ipaddress",
})
_MESSAGE_FIELDS = ("name", "channel", "subject", "title", "body", "text", "message", "html", "preheader", "template")
_ASSIGNMENT = re.compile(
    r"""(?<![\w.-])([a-zA-Z][\w.-]*(?: [a-zA-Z]+ [a-zA-Z]+| [a-zA-Z]+|))["']?\s*[:=]"""
)
_PLACEHOLDER = re.compile(r"\{\{\s*(?:\$\{[\w.-]+\}|[\w.-]+)\s*\}\}")


def _placeholder_assignment(value: str) -> bool:
    value = value.lstrip()
    if value.startswith(('"', "'")):
        head, quote, _ = value[1:].partition(value[0])
        return bool(quote and _PLACEHOLDER.fullmatch(head.strip()))
    match = _PLACEHOLDER.match(value)
    return match is not None and value[match.end():].lstrip(" \t")[:1] in ("", ",", ";", "}", "]", "\n", "\r")


def safe_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    if _PRIVATE.search(value):
        raise ValueError("marketing documentation appears to contain customer information")
    for assignment in _ASSIGNMENT.finditer(value):
        if _private_name(assignment[1]) and not _placeholder_assignment(value[assignment.end():]):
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
    parts = re.findall(r"[a-z0-9]+", name.casefold())
    return any("".join(parts[index:end]) in _PERSON
               for index in range(len(parts)) for end in range(index + 1, min(index + 4, len(parts) + 1)))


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


def _screen_template(value: Any) -> Any:
    if isinstance(value, dict):
        return {safe_text(key): _screen_template(child) for key, child in value.items()
                if not _private_name(key) or (isinstance(child, str) and _PLACEHOLDER.fullmatch(child.strip()))}
    if isinstance(value, list):
        return [_screen_template(child) for child in value]
    if isinstance(value, str):
        return _template_text(value)
    return value


def _template_text(value: Any) -> str:
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            decoded = json.loads(value)
        except ValueError:
            return safe_text(value)
        return json.dumps(_screen_template(decoded), ensure_ascii=False)
    return safe_text(value)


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
                for field in ("title", "subtitle", "body"):
                    if text := _template_text(object_of(alert).get(field)):
                        yield f"- alert {field}: {text}"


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
