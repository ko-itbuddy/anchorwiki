"""What the text of a regulation says about the regulation itself, and the ids made from its file."""

from __future__ import annotations

_AMENDS = "amends"


def file_slug(file: str) -> str:
    """The path without its ending: Hangul, ASCII letters and digits stay, all else becomes one `_`."""
    kept = (c if c == "_" or c.isascii() and c.isalnum() or "가" <= c <= "힣" else " " for c in file.rsplit(".", 1)[0])
    return "_".join("".join(kept).split()).strip("_")


def amended_act(text: str) -> str:
    """The act that the first `amends: <act>` or `amends = <act>` names, "" without one."""
    at = text.find(_AMENDS)
    while at >= 0:
        rest = text[at + len(_AMENDS):].lstrip()
        if rest.startswith((":", "=")) and (named := rest[1:].lstrip()):
            return named.split("\n", 1)[0].rstrip()
        at = text.find(_AMENDS, at + 1)
    return ""
