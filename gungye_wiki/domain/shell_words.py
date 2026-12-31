"""Text that stands in a command which a person or an agent may paste.

An id, a path or the name of a source comes from the files of a knowledge base, and those may be a stranger's:
between plain quotes a quote in it would end the argument, and the rest would run. So nothing else puts quotes
around such a value; tests/test_printed_commands.py looks for it.
"""

from __future__ import annotations

import re
from shlex import quote

from gungye_wiki.domain._rust_accel import bash_commands as bash_commands

_BARE = re.compile(r"\+?[A-Za-z0-9\\/:._][A-Za-z0-9\\/:._-]*|--[a-z]+(?:-[a-z]+)*")  # +: a refspec; or the name of an option
# Between double quotes PowerShell, cmd.exe and Git Bash hand on the same text if it is made of these alone. What is left out:
# $ ` " % ! and the curly quotes mean something in one of them, Git Bash makes one backslash of two and takes one at the end
# for a part of the quote, and it puts its own folder before a / that begins a text or follows a =.
_PLAIN_IN_ALL_SHELLS = frozenset(" _'()[]{}<>&|;,#@~*?^+.:/-")
WITHHELD = "<holds a key, not shown>"  # in quotes no shell takes it for a file, and no row, source or KB has this name
on_windows = False  # this layer does not ask the system: gungye_wiki/adapters/vcs/ sets it when it is loaded


def _same_in_all_shells(text: str) -> bool:
    return bool(text) and text[0] not in "/-" and all(
        one.isalnum() or one in _PLAIN_IN_ALL_SHELLS or (one == "=" and after != "/") or (one == "\\" and after not in ("", "\\"))
        for one, after in zip(text, [*text[1:], ""]))


def quoted(text: str, windows: bool | None = None) -> str:
    """One argument of a command that a person may paste. On Windows it is right in PowerShell, in cmd.exe and in Git Bash
    where one spelling is; else a bare one is right in the first two and one in single quotes in PowerShell only: say so
    with `in_powershell`."""
    from gungye_wiki.domain.redaction import holds_value  # not above: `gye --version` runs on an older Python, which cannot load it

    if holds_value(text):
        text = WITHHELD
    if not (on_windows if windows is None else windows):
        return quote(text)
    if _BARE.fullmatch(text) and "\\" not in text:
        return text
    if _same_in_all_shells(text):
        return f'"{text}"'
    if _BARE.fullmatch(text):
        return text
    # PowerShell runs `$(...)` inside double quotes, and takes curly quotes for straight ones.
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def in_powershell(*texts: str, windows: bool | None = None) -> str:
    needed = on_windows if windows is None else windows
    return " (in PowerShell)" if needed and not all(_BARE.fullmatch(text) or _same_in_all_shells(text) for text in texts) else ""
