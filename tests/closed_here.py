"""A file or folder that this user may not read, on every system: by its mode, and on Windows by a rule against reading for everybody."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

CLOSES = os.name == "nt" or os.geteuid() != 0
NEVER_CLOSED = "nothing is closed to the administrator of macOS and Linux"
_EVERYBODY = "*S-1-1-0"  # by its number: the name is another one in each language of Windows


def shut(place: Path) -> None:
    if os.name != "nt":
        place.chmod(0)
        return
    subprocess.run(["icacls", str(place), "/deny", f"{_EVERYBODY}:(RD)"], check=True, capture_output=True)


def open_again(place: Path) -> None:
    if os.name != "nt":
        place.chmod(0o700)
        return
    subprocess.run(["icacls", str(place), "/remove:d", _EVERYBODY], check=True, capture_output=True)
