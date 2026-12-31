"""What this user may do with a folder."""

from __future__ import annotations

import os
from pathlib import Path

from gungye_wiki.adapters.system.kind import windows_or_here


def can_list(folder: Path) -> bool:
    """Tried, not asked: on Windows `os.access` looks at no rule of a folder and always says yes."""
    try:
        with os.scandir(folder):
            return True
    except OSError:
        return False


def can_enter(folder: Path, windows: bool | None = None) -> bool:
    """False on Windows, where nothing tells it of a folder that cannot be listed."""
    return not windows_or_here(windows) and os.access(folder, os.X_OK)
