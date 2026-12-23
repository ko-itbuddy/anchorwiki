"""Text that stands in a command which a person or an agent may paste.

An id, a path or the name of a source comes from the files of a knowledge base, and those may be a stranger's:
between plain quotes a quote in it would end the argument, and the rest would run. So nothing else puts quotes
around such a value; tests/test_printed_commands.py looks for it.
"""

from __future__ import annotations

import re

_BARE = re.compile(r"[A-Za-z0-9\\/:._][A-Za-z0-9\\/:._-]*")
_BARE_POSIX = re.compile(r"[\w@%+=:,./-]+", re.ASCII)
WITHHELD = "<holds a key, not shown>"  # in quotes no shell takes it for a file, and no row, source or KB has this name
on_windows = False  # this layer does not ask the system: kagkit/adapters/vcs/ sets it when it is loaded


def quoted(text: str, windows: bool | None = None) -> str:
    """One argument of a command that a person may paste. On Windows it is right in PowerShell and in
    cmd.exe when it needs no quotes, and else only in PowerShell: say so with `in_powershell`."""
    from kagkit.domain.redaction import holds_value  # not above: `anc --version` runs on an older Python, which cannot load it

    if holds_value(text):
        text = WITHHELD
    if not (on_windows if windows is None else windows):
        # as shlex.quote does it, which this layer does not import; the test compares the two
        return text if _BARE_POSIX.fullmatch(text) else "'" + text.replace("'", "'\"'\"'") + "'"
    if _BARE.fullmatch(text):
        return text
    # PowerShell runs `$(...)` inside double quotes, and takes curly quotes for straight ones.
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def in_powershell(*texts: str, windows: bool | None = None) -> str:
    needed = on_windows if windows is None else windows
    return " (in PowerShell)" if needed and not all(_BARE.fullmatch(text) for text in texts) else ""
