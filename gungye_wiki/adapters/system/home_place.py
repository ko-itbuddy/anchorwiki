"""Where a path lies in the user's home, whatever name the home is called by."""

from __future__ import annotations

import os
from pathlib import Path


def under_home(path: Path, home: Path) -> Path | None:
    """The path written from the home's real name, or None when it does not lie in the home.

    The home may be reached by another name: through a link to it or above it (`/home` -> `/var/home`), or on
    Windows in other letter case or as a short name. Links below the home stay as written, for the checks there."""
    written, real = Path(os.path.abspath(path)), home.resolve()
    if written.is_relative_to(real):
        return written
    for above in (*reversed(written.parents), written):
        try:
            same = os.path.samefile(above, real)
        except OSError:
            continue
        if same:
            return real / written.relative_to(above)
    return None
