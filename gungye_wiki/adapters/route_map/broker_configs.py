"""Read broker declarations without joining similarly named destinations."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Iterator, Mapping
from typing import Any

from gungye_wiki.adapters.route_map.backend import Spot
from gungye_wiki.adapters.route_map.messages import CONSUMES, PUBLISHES, Message, QueueBinding
from gungye_wiki.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml

_TARGET = {"kafka": "topic", "sqs": "queue", "sns": "topic"}


def config_kind(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if name in {"definitions.json", "rabbitmq-definitions.json"}:
        return "rabbitmq"
    if name.endswith((".yml", ".yaml", ".toml")):
        return next((broker for broker in _TARGET if name.rsplit(".", 1)[0].split("-")[0] == broker), "")
    return ""


def _items(raw: Any, key: str) -> Iterator[dict[str, Any]]:
    if isinstance(raw, dict) and isinstance(values := raw.get(key), list):
        yield from (one for one in values if isinstance(one, dict))


def _name(value: object) -> str:
    return value if isinstance(value, str) and value and len(value) <= 255 and all(
        c.isalnum() or c in "._-*" or c == "#" for c in value
    ) else ""


def vhost_name(value: object) -> str:
    if isinstance(value, str) and 0 < len(value) <= 255 and all(c.isalnum() or c in "/._-" for c in value):
        return value
    return ""


def rabbit_bindings(data: str) -> tuple[QueueBinding, ...]:
    try:
        raw = json.loads(data)
    except (ValueError, RecursionError):
        return ()
    exchanges: dict[tuple[str, str], set[str]] = {}
    for entry in _items(raw, "exchanges"):
        exchange_type = entry.get("type")
        if (vhost := vhost_name(entry.get("vhost"))) and (name := _name(entry.get("name"))) and isinstance(exchange_type, str):
            exchanges.setdefault((vhost, name), set()).add(exchange_type)
    queues = {(vhost_name(entry.get("vhost")), _name(entry.get("name"))) for entry in _items(raw, "queues")}
    result = []
    for entry in _items(raw, "bindings"):
        if not (vhost := vhost_name(entry.get("vhost"))) or entry.get("destination_type") != "queue":
            continue
        exchange, queue = _name(entry.get("source")), _name(entry.get("destination"))
        kinds = exchanges.get((vhost, exchange), set())
        key = entry.get("routing_key")
        if exchange and queue and (vhost, queue) in queues and len(kinds) == 1 and (kind := next(iter(kinds))) in {"direct", "fanout", "topic"}:
            if isinstance(key, str) and (key == "" or _name(key)):
                result.append(QueueBinding(exchange, kind, key, queue, vhost))
    return tuple(dict.fromkeys(result))


def _entries(raw: Entry) -> Iterator[tuple[dict[str, str], int]]:
    for entry in raw.children.get("bindings", Entry()).members:
        yield {key: value.value for key, value in entry.children.items() if value.plain}, entry.line


def _toml_binding_lines(data: str) -> list[int]:
    lines = []
    multiline = ""
    for number, raw in enumerate(data.splitlines(), 1):
        line = raw.lstrip()
        if not multiline and line.startswith("[["):
            name, ending, tail = line[2:].partition("]]")
            if ending and name.strip() in {"bindings", '"bindings"', "'bindings'"} and (
                not tail.strip() or tail.lstrip().startswith("#")
            ):
                lines.append(number)
        position = 0
        while position < len(line):
            char = line[position]
            if char == "#" and not multiline:
                break
            if multiline and line.startswith(multiline, position):
                position += 3
                multiline = ""
                while position < len(line) and line[position] == char:
                    position += 1
                continue
            if char == "\\" and multiline == '"' * 3:
                position += 2
                continue
            if not multiline and char in {'"', "'"}:
                if line.startswith(char * 3, position):
                    multiline = char * 3
                    position += 3
                    continue
                position += 1
                while position < len(line) and line[position] != char:
                    position += 2 if char == '"' and line[position] == "\\" else 1
            position += 1
    return lines


def _bindings(path: str, data: str) -> Iterator[tuple[dict[str, object], int]]:
    try:
        if path.endswith(".toml"):
            raw = tomllib.loads(data)
            lines = _toml_binding_lines(data)
            entries = list(_items(raw, "bindings"))
            if len(entries) == len(lines):
                yield from zip(entries, lines, strict=True)
        else:
            for raw_yaml in parse_yaml(data):
                for values, line in _entries(raw_yaml):
                    yield dict(values), line
    except (ValueError, RecursionError, YamlUnread):
        return


def configured_messages(repo: str, files: Mapping[str, str]) -> Iterator[Message]:
    for path, data in sorted(files.items()):
        broker = config_kind(path)
        if broker not in _TARGET:
            continue
        for entry, line in _bindings(path, data):
            role, name = entry.get("role"), _name(entry.get(_TARGET[broker]))
            if isinstance(role, str) and role in {PUBLISHES, CONSUMES} and name:
                yield Message(role, broker, Spot(repo, path, line, line, "", (0, 0)), name)
