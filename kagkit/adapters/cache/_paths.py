"""Shared external cache root directory resolution (`$KAG_CACHE_DIR` or `~/.cache/kag-harness`)."""

from __future__ import annotations

import os
from pathlib import Path


def default_cache_dir() -> Path:
    override = os.environ.get("KAG_CACHE_DIR")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "kag-harness"
