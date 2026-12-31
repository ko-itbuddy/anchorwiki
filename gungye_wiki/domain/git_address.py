"""The parts of an address that git is given: https, ssh, git, or the short form `user@host:path`.

`urllib.parse` is not used: it drops line ends and tabs, so it would show another address than the one git opens.
"""

from __future__ import annotations

from typing import NamedTuple

from gungye_wiki.domain.signs import is_number

SCHEMES = frozenset({"http", "https", "ssh", "git", "git+ssh", "ssh+git"})
_SCHEME_SIGNS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789+.-")
_NOT_IN_HOST = frozenset("/:@?#\\[]")
_IN_BRACKETS = frozenset("0123456789abcdefABCDEF:.")


class Parts(NamedTuple):
    """`scheme` is small, and "" for the short form. A login is left out."""

    scheme: str
    host: str
    port: str
    path: str


def is_scheme(text: str) -> bool:
    return bool(text) and text.isascii() and _SCHEME_SIGNS.issuperset(text.lower())


def on_a_drive(text: str) -> bool:
    """`C:\\..` or `C:/..`, a folder on Windows."""
    return text[:1].isascii() and text[:1].isalpha() and text[1:3] in (":\\", ":/")


def _is_host(text: str) -> bool:
    if text.startswith("["):
        return text.endswith("]") and len(text) > 2 and _IN_BRACKETS.issuperset(text[1:-1])
    return bool(text) and not any(c in _NOT_IN_HOST or c.isspace() for c in text)


def parts_of(address: str) -> Parts | None:
    """None when it cannot be read for certain."""
    scheme, web, rest = address.partition("://")
    if web:
        server, slash, path = rest.partition("/")
        # Everything up to the last `@` before the path is a login, also when a password holds an `@`.
        host, port = _host_and_rest(server.rpartition("@")[2])
        known = scheme.lower() in SCHEMES and _is_host(host) and (not port or is_number(port[1:]))
        return Parts(scheme.lower(), host, port[1:], slash + path) if known and not {"?", "#"} & set(path) else None
    before = address.partition(":")[0]
    if "/" in before:
        return None
    host, path = _host_and_rest(address[before.rfind("@") + 1:])
    return Parts("", host, "", path[1:]) if _is_host(host) and len(path) > 1 else None


def _host_and_rest(text: str) -> tuple[str, str]:
    """The rest keeps its colon, so that an empty one is seen."""
    if not text.startswith("["):
        host, colon, rest = text.partition(":")
        return host, colon + rest
    host, end, rest = text.partition("]")
    return (host + end, rest) if not rest or rest.startswith(":") else ("", "")
