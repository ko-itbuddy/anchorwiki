"""Load the map config file (TOML)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from gungye_wiki.domain.route_map import Binding, MapConfig, SourceConfig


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


def _bindings(value: Any, where: str) -> dict[str, Binding]:
    found = {}
    for base, entry in _table(value, where).items():
        entry = _table(entry, f"{where}.{base}", ("server", "prefix"))
        if not entry.get("server"):
            raise ValueError(f"{where}.{base} needs a server")
        found[base] = Binding(
            _text(entry["server"], f"{where}.{base}.server"),
            _text(entry.get("prefix", ""), f"{where}.{base}.prefix"),
        )
    return found


def load_config(path: str) -> MapConfig:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    _table(data, "config", ("bindings", "sources"))
    sources = {}
    for name, entry in _table(data.get("sources", {}), "sources").items():
        where = f"sources.{name}"
        entry = _table(entry, where, ("bindings", "prefix", "file_prefixes", "branch"))
        files = _table(entry.get("file_prefixes", {}), f"{where}.file_prefixes")
        sources[name] = SourceConfig(
            _bindings(entry.get("bindings", {}), f"{where}.bindings"),
            _text(entry["prefix"], f"{where}.prefix") if "prefix" in entry else None,
            {k: _text(v, f"{where}.file_prefixes.{k}") for k, v in files.items()},
            _text(entry.get("branch", ""), f"{where}.branch"),
        )
    return MapConfig(_bindings(data.get("bindings", {}), "bindings"), sources)
