"""Whether this user can make a link to a file. macOS and Linux let everybody; Windows an administrator or one who turned on developer mode."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def _can() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        try:
            os.symlink(folder, Path(folder) / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            return False
        return True


LINKS = _can()
NO_LINKS = "this user cannot make a link here"
