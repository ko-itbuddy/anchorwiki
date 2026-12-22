"""Text of a private KB in the rows that a person or a model writes into another one.

What a tool writes comes from this KB's own sources and is not looked at. Of a hand-written row
the words are compared with what identifies something in the private KB: its id, the ids of its
nodes, paths with a folder, commits, and labels and symbols of 12 characters or more. Only whole
phrases count. Text in other words and short names are not found.
"""

from __future__ import annotations

import json
import re
import unicodedata
from bisect import bisect_left
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.domain.disclosure import PEER_SOURCE, RowKey
from kagkit.domain.model import JSON_COLUMNS, TABLE_ORDER, TABLE_SPECS, Rows, row_pk_tuple

LONG_ENOUGH = 12
_LONGEST = 200  # of a longer text its beginning is compared
_BY_TOOL = "extract"
_WORD = re.compile(r"\w+")
_HANGUL_TAIL = re.compile(r"[\uac00-\ud7a3]{1,4}\Z")  # Korean writes particles onto a word: `X` is in `X에서는`
_COMMIT = re.compile(r"(?<![0-9a-z])[0-9a-f]{7,40}(?![0-9a-z])")
_IS_AN_ID = re.compile(r"[/.:#]")
_PLACES = ("path", "doc_id", "file", "snapshot", "url")
_STATE_COLUMNS = ("origin", "confidence", "row_sha256", "reviewer_checklist_version", "reviewed_at", "verdict")


def _plain(text: str) -> str:
    """One spelling for the same words: letter case, spaces and lines, `\\` for `/`, joined letters."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().replace("\\", "/").split())


def _core(text: str) -> str:
    """From the first word to the last, without signs around them."""
    text = _plain(text)
    words = [m.span() for m in _WORD.finditer(text)]
    if not words:
        return ""
    start = words[0][0]
    return text[start : max(end for _, end in words if end - start <= _LONGEST or end == words[0][1])]


@dataclass(frozen=True)
class Facts:
    """What identifies something in one KB."""

    phrases: Mapping[str, str]  # as compared -> as written there
    commits: tuple[str, ...]  # sorted
    lengths: frozenset[int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "lengths", frozenset(map(len, self.phrases)))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


def _object(text: Any) -> dict[str, Any]:
    try:
        data = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _texts(table: str, row: Mapping[str, Any]) -> Iterator[str]:
    for column in TABLE_SPECS[table][0]:
        value = row.get(column)
        if not isinstance(value, str) or column in _STATE_COLUMNS:
            continue
        if column in JSON_COLUMNS:
            try:
                yield from _strings(json.loads(value or "{}"))
                continue
            except ValueError:
                pass
        yield value


def facts_of(tables: Mapping[str, Iterable[Mapping[str, Any]]], kb_id: str) -> Facts:
    phrases: dict[str, str] = {}
    commits: set[str] = set()

    def add(text: Any, *, always: bool = False) -> None:
        core = _core(str(text or ""))
        if core and (always or len(core) >= LONG_ENOUGH):
            phrases.setdefault(core, str(text))

    add(kb_id, always=True)
    for node in tables.get("node", ()):
        node_id = str(node["id"])
        add(node_id, always=bool(_IS_AN_ID.search(_core(node_id))))
        add(node["label"])
    for table in ("evidence", "chunk"):
        for row in tables.get(table, ()):
            place, anchor = _object(row["locator_json"]), _object(row["anchor_json"])
            for key in _PLACES:
                if place.get(key):
                    add(place[key], always="/" in _core(str(place[key])))
            add(place.get("symbol"))
            commits.update(c for c in (str(anchor.get("commit", "")), str(place.get("commit", ""))) if _COMMIT.fullmatch(c))
    return Facts(phrases, tuple(sorted(commits)))


def _ends(text: str) -> list[int]:
    ends = set()
    for word in _WORD.finditer(text):
        tail = _HANGUL_TAIL.search(word.group())
        ends.update(range(word.end() - (len(tail.group()) if tail else 0), word.end() + 1))
        ends.discard(word.start())
    return sorted(ends)


def phrases_in(text: str, facts: Facts) -> set[str]:
    """The phrases of `facts` that stand in `text` as whole words, as they are compared."""
    text = _plain(text)
    ends = _ends(text)
    end_set = set(ends)
    found = set()
    for word in _WORD.finditer(text):
        start = word.start()
        first = bisect_left(ends, start + 1)
        last = bisect_left(ends, start + _LONGEST + 1)
        if last - first < len(facts.lengths):
            pieces = (text[start:end] for end in ends[first:last])
        else:
            pieces = (text[start : start + n] for n in facts.lengths if start + n in end_set)
        found.update(piece for piece in pieces if piece in facts.phrases)
        found.update(w for w in (word.group(),) if w in facts.phrases)  # one word longer than the limit
    for match in _COMMIT.finditer(text):
        at = bisect_left(facts.commits, match.group())
        if at < len(facts.commits) and facts.commits[at].startswith(match.group()):
            found.add(match.group())
    return found


def _concepts_of_tools(rows: Rows, by_hand: Collection[RowKey]) -> set[str]:
    """`extract.py` writes a concept together with a term of its own."""
    return {
        str(t["concept"]) for t in rows.table("term")
        if t["origin"] == _BY_TOOL and ("term", row_pk_tuple("term", t)) not in by_hand
    }


def written_by_hand(rows: Rows, by_hand: Collection[RowKey] = ()) -> dict[RowKey, dict[str, Any]]:
    """Rows of a person or a model. `by_hand` are rows known to be, whatever they say of themselves."""
    concepts = _concepts_of_tools(rows, by_hand)
    found = {}
    for table in TABLE_ORDER:
        for row in rows.table(table):
            key = (table, row_pk_tuple(table, row))
            if table in ("chunk", "evidence", "schema_migration") and key not in by_hand:
                continue  # read from a source of this KB
            if (
                key in by_hand
                or table in ("source", "concept_rel", "review")
                or (table == "concept" and str(row["key"]) not in concepts)
                or row.get("origin", _BY_TOOL) != _BY_TOOL
            ):
                found[key] = row
    return found


def _known_texts(rows: Rows, by_hand: Collection[RowKey]) -> Iterator[str]:
    """What this KB has from its own sources: their text, what tools drew from them, where evidence lies."""
    hand = written_by_hand(rows, by_hand)
    for table in ("node", "term", "concept"):
        for row in rows.table(table):
            if (table, row_pk_tuple(table, row)) not in hand:
                yield from _texts(table, row)
    own = {str(s["name"]) for s in rows.table("source") if not str(s["name"]).startswith(PEER_SOURCE)}
    for table in ("chunk", "evidence"):
        for row in rows.table(table):
            if str(row["source"]) in own and (table, row_pk_tuple(table, row)) not in hand:
                place, anchor = _object(row["locator_json"]), _object(row["anchor_json"])
                yield from (str(place[key]) for key in _PLACES if place.get(key))
                yield str(anchor.get("commit", ""))
                yield str(row.get("text") or "")


def told(
    rows: Rows, looked_at: Mapping[RowKey, dict[str, Any]], facts: Facts, by_hand: Collection[RowKey] = ()
) -> dict[RowKey, str]:
    """Rows that hold something of the other KB which this one does not know from its own sources -> what."""
    found: dict[RowKey, set[str]] = {}
    for key, row in looked_at.items():
        hits = {hit for text in _texts(key[0], row) for hit in phrases_in(text, facts)}
        if hits:
            found[key] = hits
    if not found:
        return {}
    unknown = set().union(*found.values())
    asked = Facts({hit: hit for hit in unknown if hit in facts.phrases}, ())
    commits = {hit for hit in unknown if hit not in facts.phrases}
    for text in _known_texts(rows, by_hand):
        known = phrases_in(text, asked)
        if commits:
            known |= {c for c in commits for m in _COMMIT.finditer(text.lower()) if m.group().startswith(c)}
        unknown -= known
        if not unknown:
            return {}
    return {
        key: facts.phrases.get(first, first)
        for key, hits in found.items()
        if (first := max(hits & unknown, key=lambda hit: (len(hit), hit), default=""))
    }
