"""Questions about the system as a whole, each named by what the caller needs."""

from __future__ import annotations

import os


def windows_or_here(windows: bool | None = None) -> bool:
    """For a rule of this package that takes `windows`: what was given, else what this computer is."""
    return os.name == "nt" if windows is None else windows
