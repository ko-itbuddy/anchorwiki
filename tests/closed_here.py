"""A file or folder that this user may not read, on every system: by its mode, and on Windows by a rule against reading for everybody."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

CLOSES = os.name == "nt" or os.geteuid() != 0
NEVER_CLOSED = "nothing is closed to this administrator"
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


def _closes_folders() -> bool:
    """An administrator of Windows whose right to make backups is turned on, as on the computers of GitHub, lists every folder."""
    if os.name != "nt" or not CLOSES:
        return CLOSES
    with tempfile.TemporaryDirectory() as folder:
        shut(Path(folder))
        try:
            os.listdir(folder)
        except PermissionError:
            return True
        finally:
            open_again(Path(folder))
        return False


CLOSES_FOLDERS = _closes_folders()
