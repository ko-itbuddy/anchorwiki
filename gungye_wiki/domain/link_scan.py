"""Which items of two KBs are the same thing, by a key that a system outside both has given.

A name, a slug or a path is given by a KB itself and never makes a link. A link needs the same key, on the
same site, held by exactly one item on each side. What is only nearly so is a gap: one question for a person.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from urllib.parse import urlsplit

from gungye_wiki.domain.signs import is_number, is_ticket_key

_IN_A_WIKI = frozenset({"spaces", "pages", "display", "x", "rest"})  # what follows the site in the address of a page
_PORTS = {"http": 80, "https": 443}
FIGMA = "figma"  # one service gives all file keys

SEVERAL, NO_SITE, IN_ADDRESS, OTHER_SITE = "several", "site", "address", "sites"


@dataclass(frozen=True)
class Keyed:
    """An item with its key. `site` "" = nobody can tell which system gave it; not `sure`: only part of it is stated."""

    id: str
    kind: str
    value: str
    site: str
    sure: bool


@dataclass(frozen=True)
class Gap:
    why: str
    kind: str
    value: str  # one of the keys
    mine: tuple[Keyed, ...]
    theirs: tuple[Keyed, ...]
    keys: int = 1  # how many keys this one question stands for


@dataclass(frozen=True)
class Matched:
    pairs: tuple[tuple[Keyed, Keyed], ...]
    gaps: tuple[Gap, ...]


def _site_and_rest(address: str) -> tuple[str, str, str]:
    """(host with port, path, query), all "" for what is no web address. Never who asks."""
    address = address.strip()
    try:
        found = urlsplit(address)
        host, port = found.hostname or "", found.port
    except ValueError:
        return "", "", ""
    # `urlsplit` leaves out line ends and tabs, and takes nearly any sign for a part of the host.
    if found.scheme not in _PORTS or not host or not address.isprintable() or not all(c.isalnum() or c in "_.-" for c in host):
        return "", "", ""
    return host.rstrip(".") + (f":{port}" if port not in (None, _PORTS[found.scheme]) else ""), found.path, found.query


def _ticket(attrs: dict[str, str]) -> tuple[str, str, bool] | None:
    key = attrs.get("ticket_key", "").strip().upper()
    if not is_ticket_key(key):
        return None
    host, path, _ = _site_and_rest(attrs.get("origin_url", ""))
    before, browse, named = path.partition("/browse/")
    if not host or not browse or named.strip("/").upper() != key:
        return key, "", False
    return key, host + before, True


def _page(attrs: dict[str, str]) -> tuple[str, str, bool] | None:
    stated = attrs.get("page_id", "").strip()
    host, path, query = _site_and_rest(attrs.get("origin_url", ""))
    parts = path.split("/")
    site = next((i for i, part in enumerate(parts[:-1]) if i and part in _IN_A_WIKI), 0) if host else 0
    given = [number for name, number in pairwise(parts) if name == "pages"] + [
        value for name, _, value in (part.partition("=") for part in query.split("&")) if name == "pageId"]
    in_address = next(filter(is_number, given), "") if site else ""
    if stated and not is_number(stated):
        return None
    if not (key := stated or in_address):
        return None
    if not site or in_address not in ("", key):
        return key, "", False
    return key, host + "/".join(parts[:site]), bool(stated)


def _frame(attrs: dict[str, str]) -> tuple[str, str, bool] | None:
    file, node = attrs.get("file_key", "").strip(), attrs.get("node_id", "").strip().replace("%3A", ":").replace("%3a", ":")
    node = node.removeprefix(f"{file}/")
    if not file or not node or "/" in node or "/" in file:
        return None
    return f"{file}/{node.replace('-', ':') if node.count('-') == 1 and all(map(is_number, node.split('-'))) else node}", FIGMA, True


_KEYS: dict[str, tuple[str, Callable[[dict[str, str]], tuple[str, str, bool] | None]]] = {
    "ticket": ("ticket", _ticket), "page": ("page", _page), "screen": ("frame", _frame), "component": ("frame", _frame),
}


def key_of(item_id: str, item_type: str, attrs_json: str) -> Keyed | None:
    """The key of an item, when it is one of the kinds that have one. An item that only mentions a key has none."""
    if item_type not in _KEYS:
        return None
    try:
        attrs = json.loads(attrs_json or "{}")
    except (ValueError, RecursionError):
        return None
    if not isinstance(attrs, dict):
        return None
    kind, read = _KEYS[item_type]
    found = read({name: value for name, value in attrs.items() if isinstance(value, str)})
    return Keyed(item_id, kind, *found) if found else None


def matched(mine: Iterable[Keyed], theirs: Iterable[Keyed]) -> Matched:
    held: dict[tuple[str, str], tuple[list[Keyed], list[Keyed]]] = defaultdict(lambda: ([], []))
    for side, items in enumerate((mine, theirs)):
        for item in sorted(items, key=lambda k: k.id):
            held[item.kind, item.value][side].append(item)
    pairs, gaps = [], []
    elsewhere: dict[tuple[str, tuple[str, ...], tuple[str, ...]], list[Gap]] = defaultdict(list)
    for (kind, value), (ours, others) in sorted(held.items()):
        if not ours or not others:
            continue
        sites = [{k.site for k in side} for side in (ours, others)]
        if "" in sites[0] | sites[1]:  # it may be one more holder on any site
            gaps.append(Gap(NO_SITE, kind, value, tuple(ours), tuple(others)))
            continue
        if not (both := sorted(sites[0] & sites[1])):
            elsewhere[kind, tuple(sorted(sites[0])), tuple(sorted(sites[1]))].append(Gap(OTHER_SITE, kind, value, tuple(ours), tuple(others)))
        for site in both:
            here, there = (tuple(k for k in side if k.site == site) for side in (ours, others))
            if len(here) > 1 or len(there) > 1:
                gaps.append(Gap(SEVERAL, kind, value, here, there))
            elif not (here[0].sure and there[0].sure):
                gaps.append(Gap(IN_ADDRESS, kind, value, here, there))
            else:
                pairs.append((here[0], there[0]))
    # Two sites are one question: are they one system under two names?
    gaps += [Gap(OTHER_SITE, kind, some[0].value, some[0].mine, some[0].theirs, len(some)) for (kind, _, _), some in sorted(elsewhere.items())]
    return Matched(tuple(pairs), tuple(sorted(gaps, key=_size)))


def _size(gap: Gap) -> tuple[int, str, str]:
    """The questions with the fewest candidates first, always in one order."""
    return len(gap.mine) * len(gap.theirs), gap.kind, gap.value


def sites_of(items: Sequence[Keyed]) -> str:
    return ", ".join(sorted({k.site for k in items if k.site})) or "an unknown site"
