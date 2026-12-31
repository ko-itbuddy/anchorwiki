"""Text of a private KB in the rows that a person or a model writes into another one.

What a tool writes comes from this KB's own sources and is not looked at. Of a hand-written row and
of the evidence given with it, the words are compared with what identifies something in the
private KB: its id, the ids of its nodes, paths with a folder, commits, the addresses of its
repositories, and labels and symbols of 12 characters or more. A name or path made only of words
that every program uses identifies nothing. Only whole phrases count. Text in other words, short
names and the name of the KB itself are not found.
"""

from __future__ import annotations

import json
import re
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.common_words import only_common
from gungye_wiki.domain.disclosure import PEER_ITEM, STAND_IN, RowKey, claims, peer_sources
from gungye_wiki.domain.model import JSON_COLUMNS, TABLE_ORDER, TOOL_CHECKED, Rows, every_column, row_pk_tuple
from gungye_wiki.domain.row_hash import parse_row_key

LONG_ENOUGH = 12
_LONGEST = 200  # of a longer text its beginning is compared
_BY_TOOL = "extract"
_WORD = re.compile(r"\w+")
# Korean writes particles onto a word: `X` is in `X에서는`.
_HANGUL_TAIL = re.compile(r"(?<=[^\uac00-\ud7a3])[\uac00-\ud7a3]+\Z|[\uac00-\ud7a3]{1,4}\Z")
_UNSEEN = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")  # characters without a shape
_ADDRESS = re.compile(r"(?:[a-z][a-z0-9+.-]*://)?(?:[^/@\s]*@)?([^/:@\s]+)(?::[0-9]+(?=/))?[:/]+(.+?)(?:\.git)?/*", re.IGNORECASE)
_COMMIT = re.compile(r"(?<![0-9a-z])[0-9a-f]{7,40}(?![0-9a-z])")
_IS_AN_ID = re.compile(r"[/.:#]")
PLACES = ("path", "doc_id", "file", "snapshot", "url")
_STATE_COLUMNS = ("origin", "confidence", "row_sha256", "reviewer_checklist_version", "reviewed_at", "verdict")


def _plain(text: str) -> str:
    """One spelling for the same words: letter case, spaces and lines, `\\` for `/`, joined letters."""
    return " ".join(unicodedata.normalize("NFC", _UNSEEN.sub("", text)).casefold().replace("\\", "/").split())


def _inner(word: re.Match[str]) -> tuple[int, int]:
    """Where a word stands without the underscores around it: Markdown writes `__name__` for a bold name."""
    start, end = word.span()
    name = word.group()
    if not name.strip("_"):
        return start, end
    return start + len(name) - len(name.lstrip("_")), end - (len(name) - len(name.rstrip("_")))


def _core(text: str) -> str:
    """From the first word to the last, without signs around them."""
    text = _plain(text)
    words = [_inner(m) for m in _WORD.finditer(text)]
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
    heads: frozenset[str] = field(init=False, repr=False, compare=False)  # how a phrase can begin

    def __post_init__(self) -> None:
        object.__setattr__(self, "lengths", frozenset(map(len, self.phrases)))
        object.__setattr__(self, "heads", frozenset(phrase[:3] for phrase in self.phrases))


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
    for column in every_column(table):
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


def addresses_as_written(address: str) -> tuple[str, ...]:
    """The forms by which text names a repository: `host/team/repo`, `host:team/repo`, `team/repo`."""
    if not (found := _ADDRESS.fullmatch(address.strip())):
        return ()
    host, path = found.groups()
    whole = (f"{host}/{path}", f"{host}:{path}")
    short = "/".join(path.split("/")[-2:])
    return whole if "/" not in short or only_common(short) else (*whole, short)


def facts_of(
    tables: Mapping[str, Iterable[Mapping[str, Any]]], kb_id: str, addresses: Iterable[str] = (), written: str = "",
) -> Facts:
    """`written` is the id of the KB that the facts are compared with: what a link here stores of its items is its own."""
    linked = tuple(f"{STAND_IN}{name}/" for name, (who, _) in claims(tables.get("source", ())).items() if written and who == written)
    phrases: dict[str, str] = {}
    commits: set[str] = set()

    def add(text: Any, *, always: bool = False) -> None:
        core = _core(str(text or ""))
        if core and (always or len(core) >= LONG_ENOUGH):
            phrases.setdefault(core, str(text))

    def add_name(text: Any, *, always: bool = False) -> None:
        if not only_common(str(text or "")):
            add(text, always=always)

    add(kb_id, always=True)
    for address in addresses:
        for form in addresses_as_written(address):
            add(form, always=True)
    for node in tables.get("node", ()):
        node_id = str(node["id"])
        if node.get("type") == PEER_ITEM and node_id.startswith(linked):
            continue
        add(node_id, always=bool(_IS_AN_ID.search(_core(node_id))))
        add_name(node["label"])
    for table in ("evidence", "chunk"):
        for row in tables.get(table, ()):
            place, anchor = _object(row["locator_json"]), _object(row["anchor_json"])
            for key in PLACES:
                if place.get(key):
                    add_name(place[key], always="/" in _core(str(place[key])))
            add_name(place.get("symbol"))
            commits.update(c for c in (str(anchor.get("commit", "")), str(place.get("commit", ""))) if _COMMIT.fullmatch(c))
    return Facts(phrases, tuple(sorted(commits)))


def _ends(text: str) -> list[int]:
    ends: set[int] = set()
    for word in _WORD.finditer(text):
        tail = _HANGUL_TAIL.search(word.group())
        tails = range(word.end() - (len(tail.group()) if tail else 0), word.end() + 1)
        start, end = _inner(word)
        ends.update((end, *tails))
        if tail:  # `_name_에서`
            ends.add(word.start() + len(text[word.start() : tails[0]].rstrip("_")))
        ends.difference_update(range(word.start(), start + 1))
    return sorted(ends)


def phrases_in(text: str, facts: Facts) -> set[str]:
    """The phrases of `facts` that stand in `text` as whole words, as they are compared."""
    text = _plain(text)
    heads, starts, found = facts.heads, [], set()
    for word in _WORD.finditer(text):
        if word.group() in facts.phrases:  # also one word longer than the limit
            found.add(word.group())
        start = _inner(word)[0]
        if text[start : start + 3] in heads or text[start : start + 2] in heads or text[start : start + 1] in heads:
            starts.append(start)
    ends = _ends(text) if starts else []
    end_set = set(ends)
    for start in starts:
        first = bisect_left(ends, start + 1)
        last = bisect_left(ends, start + _LONGEST + 1)
        if last - first < len(facts.lengths):
            pieces = (text[start:end] for end in ends[first:last])
        else:
            pieces = (text[start : start + n] for n in facts.lengths if start + n in end_set)
        found.update(piece for piece in pieces if piece in facts.phrases)
    for match in _COMMIT.finditer(text):
        at = bisect_left(facts.commits, match.group())
        if at < len(facts.commits) and facts.commits[at].startswith(match.group()):
            found.add(match.group())
    return found


def _by_tool(row: Mapping[str, Any], graded: bool) -> bool:
    if graded and row.get("confidence", TOOL_CHECKED) != TOOL_CHECKED:
        return False
    return row.get("origin", _BY_TOOL) == _BY_TOOL


def written_by_hand(rows: Rows, by_hand: Collection[RowKey] = (), graded: bool = False) -> dict[RowKey, dict[str, Any]]:
    """Rows of a person or a model. `by_hand` are rows known to be, whatever they say of themselves.

    `extract` as origin is only a word that a row says of itself. With `graded` a tool must have checked it
    too, so rows that may come from anyone are among these.
    """
    concepts = {  # `extract.py` writes a concept together with a term of its own
        str(t["concept"]) for t in rows.table("term") if _by_tool(t, graded) and ("term", row_pk_tuple("term", t)) not in by_hand
    }
    found = {}
    by_tool = set()  # tools give evidence only to nodes and relations of their own
    for table in TABLE_ORDER:
        for row in rows.table(table):
            key = (table, row_pk_tuple(table, row))
            if table in ("chunk", "evidence", "schema_migration") and key not in by_hand:
                continue  # read from a source of this KB; for evidence see below
            if (
                key in by_hand
                or table in ("source", "concept_rel", "review")
                or (table == "concept" and str(row["key"]) not in concepts)
                or not _by_tool(row, graded and table != "node_concept")
            ):
                found[key] = row
            elif table in ("node", "edge"):
                by_tool.add(key)
    for row in rows.table("evidence"):
        try:
            its_row = parse_row_key(str(row["row_key"]))
        except ValueError:
            its_row = None
        if its_row not in by_tool:
            found[("evidence", row_pk_tuple("evidence", row))] = row
    return found


def by_hand_among(rows: Rows, some: Mapping[RowKey, dict[str, Any]], by_hand: Collection[RowKey]) -> dict[RowKey, dict[str, Any]]:
    """Those of `some`, rows of `rows`, that `written_by_hand` gives. No table is walked."""
    needed = dict(some)
    for table, pk in some:
        if table == "concept":
            needed |= {("term", row_pk_tuple("term", term)): term for term in rows.find("term", concept=pk[0])}
        elif table == "evidence":
            try:
                owner = parse_row_key(str(pk[0]))
            except ValueError:
                continue
            if (row := rows.get(*owner)) is not None:
                needed[owner] = row
    near: dict[str, list[dict[str, Any]]] = {}
    for (table, _), row in needed.items():
        near.setdefault(table, []).append(row)
    return {key: row for key, row in written_by_hand(Rows(near), by_hand).items() if key in some}


def _known_texts(rows: Rows, hand: Collection[RowKey]) -> Iterator[str]:
    """What tools read from this KB's own sources: their text, the rows drawn from them, where evidence lies."""
    for table in ("node", "term", "concept"):
        for row in rows.table(table):
            if (table, row_pk_tuple(table, row)) not in hand:
                yield from _texts(table, row)
    others = peer_sources(rows.table("source"))
    web = {str(s["name"]) for s in rows.table("source") if s["kind"] == "web"}  # a page is its address
    for table in ("chunk", "evidence"):
        for row in rows.table(table):
            if str(row["source"]) not in others and (table, row_pk_tuple(table, row)) not in hand:
                place, anchor = _object(row["locator_json"]), _object(row["anchor_json"])
                if table == "evidence" or str(row["source"]) in web:  # of a chunk only the text was held against its source
                    yield from (str(place[key]) for key in PLACES if place.get(key))
                yield str(anchor.get("commit", ""))
                yield str(row.get("text") or "")


def texts_of(table: str, row: Mapping[str, Any]) -> list[str]:
    """What is compared of a row. The text of a chunk was held against the source it names."""
    return list(_texts(table, {**row, "text": None} if table == "chunk" else row))


def told(
    rows: Rows, looked_at: Mapping[RowKey, Iterable[str]], facts: Facts, hand: Collection[RowKey],
    in_own_source: Callable[[str], bool] = lambda _: False,
) -> dict[RowKey, str]:
    """Texts that hold something of the other KB which this one does not know from its own sources -> what.

    `hand` are the rows that no tool checked: they make nothing known. `in_own_source` answers for what
    no other row holds.
    """
    found: dict[RowKey, set[str]] = {}
    for key, texts in looked_at.items():
        hits = {hit for text in texts for hit in phrases_in(text, facts)}
        if hits:
            found[key] = hits
    if not found:
        return {}
    unknown = set().union(*found.values())
    asked = Facts({hit: hit for hit in unknown if hit in facts.phrases}, ())
    commits = {hit for hit in unknown if hit not in facts.phrases}
    for text in _known_texts(rows, hand):
        known = phrases_in(text, asked)
        if commits:
            known |= {c for c in commits for m in _COMMIT.finditer(text.lower()) if m.group().startswith(c)}
        unknown -= known
        if not unknown:
            return {}
    unknown = {hit for hit in unknown if not in_own_source(facts.phrases.get(hit, hit))}
    return {
        key: facts.phrases.get(first, first)
        for key, hits in found.items()
        if (first := max(hits & unknown, key=lambda hit: (len(hit), hit), default=""))
    }
