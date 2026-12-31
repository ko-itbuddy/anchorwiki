"""A wide search: the calculated groups that a question is about, joined with what the usual search finds.

The usual search finds single rows. A question about a whole subject ("how are secrets kept out of what is printed")
is answered by many rows in many files, and few of them hold its words. Here a group of rows answers as one text: the
more of its members hold a word, the better it fits. No vectors and no model; a theme is a way to rows and no evidence."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.node_id import place_of, search_text

MOST_THEMES = 8
_SATURATION, _LENGTH = 1.2, 0.5  # as in bm25: many hits count little more than some, a large group has to hold more
_FIRST_RANKS = 10  # as in reciprocal rank fusion: how much the first places of a list count more than the next
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[가-힣]+")


def parts(text: str) -> set[str]:
    """The words in a text or a name: `maskSecrets` and `mask_secret` hold the same two."""
    return {_stem(p.lower()) for p in _PART.findall(text) if len(p) > 1}


def _stem(word: str) -> str:
    for end in ("ing", "es", "ed", "s", "e"):
        if word.isascii() and word.endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)]
    return word


@dataclass(frozen=True)
class Theme:
    group: str
    score: float
    words: tuple[str, ...]  # of the question, those that most members hold first
    members: tuple[str, ...]  # best first


def find_themes(
    nodes: Mapping[str, Mapping[str, str]], groups: Mapping[str, Sequence[str]], asked: Collection[str], most: int = MOST_THEMES,
) -> list[Theme]:
    """The groups that fit the words `asked` best. `nodes`: id -> row, of all rows that may be shown."""
    held = {i: parts(f"{search_text(i)} {row['label']} {row['summary']}") for i, row in nodes.items()}
    there = {g: [m for m in members if m in held] for g, members in groups.items()}
    there = {g: members for g, members in there.items() if members}
    wanted = sorted({p for word in asked for p in parts(word)})
    if not there or not wanted:
        return []
    known = Counter(w for words in held.values() for w in words)
    weight = {w: math.log(1 + (len(held) - known[w] + 0.5) / (known[w] + 0.5)) for w in wanted if known[w]}
    usual = sum(map(len, there.values())) / len(there)
    found = []
    for group, members in there.items():
        hits = {w: n for w in weight if (n := sum(w in held[m] for m in members))}
        room = _SATURATION * (1 - _LENGTH + _LENGTH * len(members) / usual)
        if hits:
            best = {m: sum(weight[w] for w in hits if w in held[m]) / (1 + 0.02 * len(held[m])) for m in members}
            found.append(Theme(
                group, round(sum(weight[w] * n * (_SATURATION + 1) / (n + room) for w, n in hits.items()), 6),
                tuple(sorted(hits, key=lambda w: (-weight[w] * hits[w], w))), tuple(sorted(members, key=lambda m: (-best[m], m)))))
    return sorted(found, key=lambda t: (-t.score, t.group))[:most]


def across(themes: Sequence[Theme]) -> list[str]:
    """The best row of each theme, then the second of each: no large theme fills the list."""
    deepest = max((len(t.members) for t in themes), default=0)
    return list(dict.fromkeys(t.members[n] for n in range(deepest) for t in themes if n < len(t.members)))


def file_of(node_id: str) -> str:
    """Where a row stands, as `source/path`; a row that stands in no file is a place of its own."""
    place = place_of(node_id)
    return f"{place[1]}/{place[2]}" if place and "::" in node_id else node_id


@dataclass(frozen=True)
class Place:
    name: str
    rows: tuple[str, ...]  # ids, best first
    sql: bool  # the caller's SELECT found it
    wide: bool  # a theme led to it


def join_places(sql: Sequence[str], wide: Sequence[str]) -> list[Place]:
    """Both lists of rows as one list of places. A place that both found stands before one that is as high in one."""
    score: dict[str, float] = {}
    rows: dict[str, dict[str, None]] = {}
    seen: tuple[set[str], set[str]] = (set(), set())
    for of, ids in zip(seen, (sql, wide)):
        for node_id in ids:
            place = file_of(node_id)
            rows.setdefault(place, {}).setdefault(node_id)
            if place not in of:
                score[place] = score.get(place, 0.0) + 1 / (_FIRST_RANKS + len(of))
                of.add(place)
    return [Place(p, tuple(rows[p]), p in seen[0], p in seen[1]) for p in sorted(score, key=lambda p: (-score[p], p))]
