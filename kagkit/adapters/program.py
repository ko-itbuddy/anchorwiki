"""Which AnchorWiki this is: several copies of different versions can lie on one computer."""

from __future__ import annotations

from pathlib import Path

from kagkit import __version__

# Where the programs keep what they installed, below the home folder.
_PLUGINS = ((".claude", "plugins"), (".codex", "plugins"), (".gemini", "extensions"))


def program_line(root: Path) -> str:
    root = root.resolve()
    home = Path.home().resolve()
    if any(root.is_relative_to(home.joinpath(*place)) for place in _PLUGINS):
        kind = "plugin"
    else:
        kind = "clone" if (root / ".git").exists() else f"copy at {root}"
    return f"AnchorWiki {__version__} ({kind})"
