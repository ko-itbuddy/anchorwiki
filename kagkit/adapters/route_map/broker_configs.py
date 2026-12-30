"""Read broker declarations without joining similarly named destinations."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Iterator, Mapping
from typing import Any

from kagkit.adapters.route_map.backend import Spot
from kagkit.adapters.route_map.messages import CONSUMES, PUBLISHES, Message, QueueBinding
from kagkit.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml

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


def rabbit_bindings(data: str) -> tuple[QueueBinding, ...]:
    try:
        raw = json.loads(data)
    except (ValueError, RecursionError):
        return ()
    exchanges: dict[str, set[str]] = {}
    for entry in _items(raw, "exchanges"):
        exchange_type = entry.get("type")
        if entry.get("vhost") == "/" and (name := _name(entry.get("name"))) and isinstance(exchange_type, str):
            exchanges.setdefault(name, set()).add(exchange_type)
    queues = {_name(entry.get("name")) for entry in _items(raw, "queues") if entry.get("vhost") == "/"} - {""}
    result = []
    for entry in _items(raw, "bindings"):
        if entry.get("vhost") != "/" or entry.get("destination_type") != "queue":
            continue
        exchange, queue = _name(entry.get("source")), _name(entry.get("destination"))
        kinds = exchanges.get(exchange, set())
        key = entry.get("routing_key")
        if exchange and queue in queues and len(kinds) == 1 and (kind := next(iter(kinds))) in {"direct", "fanout", "topic"}:
            if isinstance(key, str) and (key == "" or _name(key)):
                result.append(QueueBinding(exchange, kind, key, queue))
    return tuple(dict.fromkeys(result))


def _entries(raw: Entry) -> Iterator[tuple[dict[str, str], int]]:
    for entry in raw.children.get("bindings", Entry()).members:
        yield {key: value.value for key, value in entry.children.items() if value.plain}, entry.line


def _bindings(path: str, data: str) -> Iterator[tuple[dict[str, object], int]]:
    try:
        if path.endswith(".toml"):
            raw = tomllib.loads(data)
            for entry in _items(raw, "bindings"):
                yield entry, 1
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
