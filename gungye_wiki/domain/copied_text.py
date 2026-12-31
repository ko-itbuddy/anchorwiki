"""Text of an original that was written into a row or a wiki page a second time.

A row or page is compared only with the passages of the sources that it cites. A source in the KB's own repository is
exempt as an original; its documents are the wiki pages.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.personal_data import document_of
from gungye_wiki.domain.row_hash import SIGNATURE, parse_row_key, row_key_for_row

RUN = 200  # letters in one unbroken run: more than these are a copy
WHOLE = 120  # a passage of at least this length that is repeated as a whole is one too
SUMMARY = 200  # up to this length a summary may be a copied first sentence
QUOTE = 200  # what stands in quotation marks may be this long
_QUOTED = 40  # a shorter quotation is too short to make a passage a copy, and code is full of them
_CLOSING = {'"': '"', "“": "”", "「": "」", "『": "』", "«": "»"}
_APART = "\x00"  # stands in no passage, so no run goes across it
_STEP = (RUN + 1) // 2  # every run of more than RUN letters holds one of the pieces of this length

Table = Callable[[str], Collection[Mapping[str, Any]]]


@dataclass(frozen=True)
class Copy:
    """One row or page that repeats an original."""

    place: str  # the row key, or the page
    part: str  # "summary", "reason", ...; "" for a page
    letters: int
    original: str  # the place to cite, as record.py takes it

    def said(self) -> str:
        where = f"{self.place} ({self.part})" if self.part else f"page {self.place}"
        return (f"copied text: {where}: 원문 {self.letters}자를 그대로 옮겨 적었습니다. 옮긴 글은 빼고 {self.original} 를 근거로 가리키세요. "
                f"({self.letters} letters of an original stand here again; cite {self.original} instead of copying them.)")


@dataclass
class Looked:
    copies: list[Copy] = field(default_factory=list)
    no_text: set[str] = field(default_factory=set)  # ids of cited passages without text
    not_stored: set[str] = field(default_factory=set)  # cited sources of which no passage is stored

    def not_compared(self) -> list[str]:
        said = []
        if self.no_text:
            said.append(f"copied text: 글이 없는 문단 {len(self.no_text)}개는 비교하지 못했습니다. "
                        f"({len(self.no_text)} passages have no text here and were not compared.)")
        if self.not_stored:
            names = ", ".join(sorted(self.not_stored))
            said.append(f"copied text: 원본 {len(self.not_stored)}개는 저장된 문단이 없어 비교하지 못했습니다: {names} "
                        f"({len(self.not_stored)} cited sources have no stored passage and were not compared: {names})")
        return said


@dataclass
class _Block:
    """The passages of one section of a document, joined: a run goes across its paragraphs."""

    text: str = ""
    starts: list[int] = field(default_factory=list)
    places: list[str] = field(default_factory=list)
    passages: list[str] = field(default_factory=list)

    def add(self, text: str, place: str) -> None:
        self.starts.append(len(self.text) + bool(self.text))
        self.text = f"{self.text} {text}" if self.text else text
        self.places.append(place)
        self.passages.append(text)


def folded(text: str) -> str:
    return " ".join(text.split())


def unquoted(text: str) -> str:
    """Without the quotations of a sentence or more."""
    kept: list[str] = []
    at = 0
    while at < len(text):
        closing = _CLOSING.get(text[at])
        end = text.find(closing, at + 1, at + QUOTE + 2) if closing else -1
        if end < 0:
            kept.append(text[at])
            at += 1
        else:
            kept.append(_APART if end - at - 1 >= _QUOTED else text[at:end + 1])
            at = end + 1
    return "".join(kept)


def _repeat(written: str, blocks: Collection[_Block]) -> tuple[int, str]:
    """(letters, original place) of the longest copy in `written`; (0, "") without one."""
    best = (0, "")
    pieces = [written[at:at + _STEP] for at in range(0, len(written) - _STEP + 1, _STEP)] if len(written) > RUN else []
    for block in blocks:
        for passage, place in zip(block.passages, block.places, strict=True):
            if len(passage) >= WHOLE and len(passage) > best[0] and passage in written:
                best = (len(passage), place)
        if not any(piece in block.text for piece in pieces):
            continue
        match = SequenceMatcher(None, written, block.text, autojunk=False).find_longest_match()
        if match.size > max(RUN, best[0]):
            best = (match.size, block.places[bisect_right(block.starts, match.b) - 1])
    return best


def _place(source: str, locator: Mapping[str, Any]) -> str:
    """As `record.py --evidence` takes it."""
    if locator.get("doc_id") and locator.get("section"):
        number = int(locator.get("paragraph") or 1)
        return f"{source}:{locator['doc_id']}:{locator['section']}" + (f" #{number}" if number > 1 else "")
    if locator.get("path") and locator.get("line"):
        last = locator.get("line_end")
        return f"{source}:{locator['path']}:{locator['line']}" + (f"-{last}" if last and last != locator["line"] else "")
    return f"{source}:{locator.get('ticket_key') or document_of(locator)}"


def _locator(row: Mapping[str, Any]) -> Mapping[str, Any]:
    try:
        found = json.loads(str(row["locator_json"]))
    except ValueError:  # the checks name such a row
        return {}
    return found if isinstance(found, dict) else {}


class _Originals:
    """The passages of each source, by document and section, prepared when a source is first cited."""

    def __init__(self, table: Table) -> None:
        self.by_source: dict[str, list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = defaultdict(list)
        for chunk in table("chunk"):
            self.by_source[str(chunk["source"])].append((chunk, _locator(chunk)))
        self._blocks: dict[str, dict[tuple[str, str], _Block]] = {}
        self._files: dict[str, set[str]] = {}

    def files(self, source: str) -> set[str]:
        """The documents of a source that are named like files."""
        if source not in self._files:
            self._files[source] = {name for _, locator in self.by_source.get(source, []) if "." in (name := document_of(locator))}
        return self._files[source]

    def blocks(self, source: str) -> dict[tuple[str, str], _Block]:
        if source not in self._blocks:
            found: dict[tuple[str, str], _Block] = defaultdict(_Block)
            for chunk, locator in sorted(self.by_source.get(source, []), key=lambda one: _order(one[1])):
                if text := folded(str(chunk.get("text") or "")):
                    found[(document_of(locator), str(locator.get("section", "")))].add(text, _place(source, locator))
            self._blocks[source] = found
        return self._blocks[source]

    def compare(self, written: str, cited: Collection[str], looked: Looked) -> tuple[int, str]:
        best = (0, "")
        for source in sorted(cited):
            if source not in self.by_source:
                looked.not_stored.add(source)
                continue
            looked.no_text.update(str(c["chunk_id"]) for c, _ in self.by_source[source] if not c.get("text"))
            best = max(best, _repeat(written, self.blocks(source).values()), key=lambda one: one[0])
        return best


def _order(locator: Mapping[str, Any]) -> tuple[str, str, int, int]:
    return (document_of(locator), str(locator.get("section", "")), int(locator.get("line") or 0), int(locator.get("paragraph") or 0))


def _strings(value: object, name: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield name, value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key != SIGNATURE:  # a signature is the code's own line
                yield from _strings(inner, f"{name}.{key}")
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner, name)


def _written_rows(table: Table) -> Iterator[tuple[str, str, str]]:
    """(row key, part, text) of what people and AIs wrote; a row that the program drew is cut short by itself."""
    for name in ("node", "edge"):
        for row in table(name):
            if row.get("origin") == "extract":
                continue
            key = row_key_for_row(name, dict(row))
            for part in ("label", "summary"):
                yield key, part, str(row.get(part) or "")
            try:
                attrs = json.loads(str(row.get("attrs_json") or "{}"))
            except ValueError:
                continue
            for part, text in _strings(attrs, "attrs"):
                yield key, part, text
    for review in table("review"):
        yield str(review["row_key"]), "reason", str(review.get("reason") or "")


def _cited_by_rows(table: Table) -> dict[str, set[str]]:
    cited: dict[str, set[str]] = defaultdict(set)
    for item in table("evidence"):
        cited[str(item["row_key"])].add(str(item["source"]))
    of_chunk = {str(c["chunk_id"]): str(c["source"]) for c in table("chunk")}
    for link in table("chunk_node"):
        if source := of_chunk.get(str(link["chunk_id"])):
            cited[row_key_for_row("node", {"id": link["node_id"]})].add(source)
    return cited


def _rows(table: Table, originals: _Originals, cited: Mapping[str, set[str]], exempt: Callable[[str], bool], looked: Looked,
          only: Collection[str] | None) -> None:
    worst: dict[str, Copy] = {}
    for key, part, text in _written_rows(table):
        if only is not None and key not in only:
            continue
        written = folded(text)
        if len(written) < WHOLE or part == "summary" and len(written) <= SUMMARY:
            continue
        if sources := {s for s in cited.get(key, ()) if not exempt(s)}:
            letters, original = originals.compare(unquoted(written), sources, looked)
            if letters > (worst[key].letters if key in worst else 0):
                worst[key] = Copy(key, part, letters, original)
    looked.copies += worst.values()


def _cited_by_pages(table: Table, cited: Mapping[str, set[str]]) -> dict[tuple[str, str], set[str]]:
    """(source, document) -> the sources of the rows that cite it."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item in table("evidence"):
        found[(str(item["source"]), document_of(_locator(item)))] |= cited[str(item["row_key"])]
    return found


def _pages(table: Table, originals: _Originals, cited: Mapping[str, set[str]], exempt: Callable[[str], bool], is_page: Callable[[str], bool],
           looked: Looked) -> None:
    """A page cites a source when it writes `<source>:` or a file name of it, or when a row that cites the page cites it too."""
    names, of_rows = [str(s["name"]) for s in table("source")], _cited_by_pages(table, cited)
    for source in sorted(filter(is_page, originals.by_source)):
        documents: dict[str, list[str]] = defaultdict(list)
        for (document, _), block in originals.blocks(source).items():
            documents[document].append(block.text)
        for document, texts in documents.items():
            if all(len(text) < WHOLE for text in texts):
                continue
            page = " ".join(texts)
            named = {name for name in names if f"{name}:" in page or any(file in page for file in originals.files(name))}
            if not (sources := {s for s in named | of_rows.get((source, document), set()) if s != source and not exempt(s)}):
                continue
            letters, original = max((originals.compare(unquoted(t), sources, looked) for t in texts), key=lambda one: one[0])
            if letters:
                looked.copies.append(Copy(f"{source}:{document}", "", letters, original))


def look(table: Table, exempt: Callable[[str], bool], is_page: Callable[[str], bool], only: Collection[str] | None = None) -> Looked:
    """`table` gives the stored rows of a table, `exempt` and `is_page` speak of a source by its name. With `only`, these
    rows and no page are looked at."""
    looked = Looked()
    originals, cited = _Originals(table), _cited_by_rows(table)
    _rows(table, originals, cited, exempt, looked, only)
    if only is None:
        _pages(table, originals, cited, exempt, is_page, looked)
    return looked


def look_at(rows: Rows, exempt: Callable[[str], bool], keys: Collection[str]) -> Looked:
    """`look` with `only`, for one row after the other: what the rows with these keys say and cite is found by its key, and the
    originals are prepared once for as long as no passage changes."""
    some: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for name, pk in map(parse_row_key, keys):
        if (row := rows.get(name, pk)) is not None:
            some[name].append(row)
    links = rows.find("chunk_node", node_id={row["id"] for row in some["node"]})
    some |= {"review": rows.find("review", row_key=keys), "evidence": rows.find("evidence", row_key=keys), "chunk_node": links,
             "chunk": rows.find("chunk", chunk_id={link["chunk_id"] for link in links})}
    looked = Looked()
    _rows(lambda name: some[name], rows.once("originals", ("chunk",), lambda: _Originals(rows.table)), _cited_by_rows(lambda name: some[name]), exempt, looked, keys)
    return looked
