"""Every setting that a yes accepts, spelled out for the person who is asked.

A value that can hold a password is not printed. What is hidden is never more than plain characters
of a login: a program that starts there would still be seen.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from kagkit.adapters.vcs.trust import quoted, spelled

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
_LOGIN = re.compile(r"(?i)(https?://)[\w.~%:+-]+@|(://[\w.~%+-]*:)[\w.~%:+-]+@")
_NAMED_LOGIN = re.compile(r"(?i)\b((?:password|passwd|token|secret|api-?key)=)[\w.~%:+/=-]+")
_HIDDEN = "(hidden)"


def starts_something(key: str, value: str) -> bool:
    return value.lstrip().startswith("!") or bool(_HELPER_ADDRESS.match(value) or _STARTS.fullmatch(key))


def without_login(text: str) -> str:
    text = _LOGIN.sub(lambda m: f"{m.group(1) or m.group(2)}{_HIDDEN}@", text)
    return _NAMED_LOGIN.sub(lambda m: m.group(1) + _HIDDEN, text)


def _one(key: str, value: str) -> list[str]:
    name, text = without_login(key), without_login(value)
    if value and _HOLDS_LOGIN.fullmatch(key) and not starts_something(key, value):
        text = "value hidden"
    lines = [f"  {spelled(name)} = {spelled(text)}"]
    if name != key or text != value:
        ask = "--list" if name != key or not key.isprintable() else f"--get-all {quoted(key)}"
        # Without --no-pager git would start the pager that this folder names.
        lines.append(f"    It can hold a password. To see it, run in that folder: git --no-pager config --show-origin {ask}")
    return lines


def everything(settings: Sequence[tuple[str, str]], places: Iterable[str]) -> tuple[str, str]:
    """The text, and why it is too much to be accepted on a screen, or ""."""
    first = [pair for pair in settings if starts_something(*pair)]
    others = [pair for pair in settings if not starts_something(*pair)]
    places = [f"  {spelled(place)}" for place in places]
    count = len(settings) + len(places)
    if count > MOST:
        return "", f"there are {count} of them, more than can be judged on a screen"
    if any(len(spelled(key)) + len(spelled(value)) > LONGEST for key, value in settings) or any(len(p) > LONGEST for p in places):
        return "", f"one of them is longer than {LONGEST} characters"
    blocks = (
        ("These can start a program on this computer, or lead git to another place:", [line for pair in first for line in _one(*pair)]),
        ("Its git folder is not only its own:", places),
        ("Other settings (it is not known what each of them does):", [line for pair in others for line in _one(*pair)]),
    )
    text = "\n".join(line for title, lines in blocks if lines for line in (title, *lines))
    return (text, "") if len(text) <= ALTOGETHER else ("", f"together they are longer than {ALTOGETHER} characters")
