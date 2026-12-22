"""Load the map config file (TOML)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from kagkit.domain.route_map import BaseUrl, MapConfig, SourceConfig


def _table(value: Any, where: str, keys: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a table")
    unknown = sorted(set(value) - set(keys)) if keys else []
    if unknown:
        raise ValueError(f"unknown keys in {where}: {unknown}")
    return value


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{where} must be a string")
    return value


def _base_urls(value: Any, where: str) -> dict[str, BaseUrl]:
    found = {}
    for key, entry in _table(value, where).items():
        if isinstance(entry, str):
            found[key] = BaseUrl(prefix=entry)
            continue
        entry = _table(entry, f"{where}.{key}", ("prefix", "source"))
        found[key] = BaseUrl(
            _text(entry.get("prefix", ""), f"{where}.{key}.prefix"),
            _text(entry.get("source", ""), f"{where}.{key}.source"),
        )
    return found


def load_config(path: str) -> MapConfig:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    _table(data, "config", ("base_urls", "sources"))
    sources = {}
    for name, entry in _table(data.get("sources", {}), "sources").items():
        where = f"sources.{name}"
        entry = _table(entry, where, ("base_urls", "prefix", "file_prefixes"))
        files = _table(entry.get("file_prefixes", {}), f"{where}.file_prefixes")
        sources[name] = SourceConfig(
            _base_urls(entry.get("base_urls", {}), f"{where}.base_urls"),
            _text(entry.get("prefix", ""), f"{where}.prefix"),
            {k: _text(v, f"{where}.file_prefixes.{k}") for k, v in files.items()},
        )
    return MapConfig(_base_urls(data.get("base_urls", {}), "base_urls"), sources)
