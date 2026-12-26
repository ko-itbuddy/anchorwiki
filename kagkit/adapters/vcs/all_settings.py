"""Every setting that a yes accepts, spelled out for the person who is asked, on their own terminal.

What can start a program is shown in full, also when a password stands in it: whoever hides a part of
such a line can hide the program too. Any other value is shown in full or hidden whole. Messages that
an agent reads or that land in a log hold no value at all (`short_name`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from kagkit.adapters.vcs.trust import quoted, shown, spelled

MOST, LONGEST, ALTOGETHER = 100, 1000, 20_000  # settings; characters of one; characters of all

# By the last part of the name. Wide on purpose: too many under this heading do no harm.
_STARTS = re.compile(
    r"(?:.*\.)?[a-z0-9-]*(?:command|cmd|program|helper|editor|pager|driver|process|clean|smudge|hook|hookspath|fsmonitor|textconv|askpass"
    r"|proxy|browser|exec|external|path|paths|difffilter|uploadpack|receivepack|vcs|insteadof|allow|templatedir|worktree)"
    r"|(?:pager|include|includeif|url|lfs\.(?:customtransfer|extension)|credential|protocol)\..*",
    re.IGNORECASE | re.DOTALL,
)
_HELPER_ADDRESS = re.compile(r"[A-Za-z0-9+.-]+::")  # git starts a program of that name
_HOLDS_LOGIN = re.compile(
    r"(?!alias\.).*(?:extraheader|cookie|passw(?:or)?d|passphrase|smtppass|token|secret|api-?key)", re.IGNORECASE | re.DOTALL
)
_CODES = "   <- contains characters that cannot be shown, written as codes; \\\\ is a real backslash"


def starts_something(key: str, value: str) -> bool:
    return value.lstrip().startswith("!") or bool(_HELPER_ADDRESS.match(value) or _STARTS.fullmatch(key))


def short_name(name: str) -> str:
    """For messages that others may read: the name of a setting can hold an address with a login."""
    if name.isprintable() and not re.search(r"[@=?%$\s]", name):
        return shown(name)
    return f"{shown(name.partition('.')[0])}.(...).{shown(name.rpartition('.')[2])}" if name.count(".") > 1 else "(...)"


def short_place(place: str) -> str:
    """The same for a pointer or link of the git folder: borrowed objects can lie at an address."""
    what, leads, where = place.partition(" leads to ")
    return shown(what + leads + ("(...)" if "@" in where else where))


def _line(text: str) -> str:
    return f"  {text}" if text.isprintable() else f"  {spelled(text)}{_CODES}"


def _odd_name(key: str) -> str:
    return f"   <- the first {len(spelled(key))} characters are the name" if "=" in key else ""


def _one(key: str, value: str) -> list[str]:
    hidden = not starts_something(key, value) and bool(value and _HOLDS_LOGIN.fullmatch(key) or re.search(r".@", value, re.DOTALL))
    if not hidden:
        return [_line(f"{key} = {value}") + _odd_name(key)]
    ask = f"--get-all {quoted(key)}" if key.isprintable() else "--list"
    return [
        _line(f"{key} = value hidden, it can hold a password") + _odd_name(key),
        # Without --no-pager git would start the pager that this folder names.
        f"    To see it, run in that folder: git --no-pager config --show-origin {ask}",
    ]


def _is_annex_metadata(key: str) -> bool:
    low = key.lower()
    return low.startswith("annex.") or (low.startswith("remote.") and low.rpartition(".")[2].startswith("annex-"))


def everything(settings: Sequence[tuple[str, str]], places: Iterable[str]) -> tuple[str, str]:
    """The text, and why it is too much to be accepted on a screen, or ""."""
    first = [pair for pair in settings if starts_something(*pair)]
    rest = [pair for pair in settings if not starts_something(*pair)]
    annex_meta = [pair for pair in rest if _is_annex_metadata(pair[0])]
    others = [pair for pair in rest if not _is_annex_metadata(pair[0])]
    places = [_line(place) for place in places]
    count = len(settings) + len(places)
    if count > MOST:
        return "", f"there are {count} of them, more than can be judged on a screen"
    if any(len(spelled(key)) + len(spelled(value)) > LONGEST for key, value in settings) or any(len(p) > LONGEST for p in places):
        return "", f"one of them is longer than {LONGEST} characters"
    blocks = (
        ("These can start a program on this computer, or lead git to another place:", [line for pair in first for line in _one(*pair)]),
        ("Its git folder is not only its own:", places),
        ("git-annex metadata settings (no program is started by these):", [line for pair in annex_meta for line in _one(*pair)]),
        ("Other settings (it is not known what each of them does):", [line for pair in others for line in _one(*pair)]),
    )
    text = "\n".join(line for title, lines in blocks if lines for line in (title, *lines))
    return (text, "") if len(text) <= ALTOGETHER else ("", f"together they are longer than {ALTOGETHER} characters")
