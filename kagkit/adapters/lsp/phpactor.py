"""Phpactor in a folder of its own: where it may write, what it must not run, and what it calls the place of a declaration."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

WHICH_TYPE = "Goto type"  # it asks this back when a value may be of several types

_OPTIONS: dict[str, Any] = {
    "composer.enable": False,  # it would run vendor/autoload.php of the source
    "language_server_configuration.auto_config": False,  # it would write .phpactor.json into the project
    "language_server.enable_trust_check": False,
    # Without watchers and checks of open files it starts no further process.
    "indexer.enabled_watchers": [],
    "language_server.diagnostics_on_open": False,
    "language_server.diagnostics_on_update": False,
    "language_server.diagnostics_on_save": False,
    # What PHP itself has is found without an index of it, which takes 17,000 files and most of the time to start.
    "indexer.stub_paths": [],
}


def options(data: Path) -> dict[str, Any]:
    return {**_OPTIONS, "indexer.index_path": str(data / "index"), "worse_reflection.cache_dir": str(data / "built-in")}


def environment(data: Path) -> dict[str, str]:
    """Its settings, trusted folders and cache are those of this run, never those of the user."""
    own = {f"XDG_{what}": str(data / what.lower()) for what in ("CACHE_HOME", "CONFIG_HOME", "CONFIG_DIRS", "DATA_HOME", "RUNTIME_DIR", "STATE_HOME")}
    return {**os.environ, **own}


def _at(place: dict[str, int]) -> tuple[int, int]:
    return place["line"], place["character"]


def name_span(symbols: Sequence[dict[str, Any]], span: dict[str, Any]) -> dict[str, Any]:
    """Where the name of a declaration stands: its answers go from the first word of the declaration to the last. `span`
    itself when `symbols`, which it lists of the file, have no such declaration."""
    start, end = _at(span["start"]), _at(span["end"])
    for one in symbols:
        whole, name = one["range"], one["selectionRange"]
        if _at(whole["end"]) == end and _at(whole["start"]) <= start <= _at(name["start"]):
            return name
        if _at(whole["start"]) <= start and end <= _at(whole["end"]):
            return name_span(one.get("children") or (), span)
    return span
