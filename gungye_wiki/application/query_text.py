"""The results of a question as text, for a reader and for a model."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from gungye_wiki.application.running_uc import NOTHING_BESIDE
from gungye_wiki.application.source_dates_uc import Cited, chunk_as_cited
from gungye_wiki.application.findings import read_ahead
from gungye_wiki.application.wiki_reads import SoFar, Wiki
from gungye_wiki.domain.addresses import address_note
from gungye_wiki.domain.answer_schema import NO_REASON, grade_badge
from gungye_wiki.domain.decision import place, stands_beside
from gungye_wiki.domain.filters import Filtered
from gungye_wiki.domain.found_rows import marks_of
from gungye_wiki.domain.not_seen import NO_TEXT
from gungye_wiki.domain.read_from import read_from
from gungye_wiki.domain.record_date import RecordDate, describe_record
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.relation_values import in_words
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.same_name import SEVERAL
from gungye_wiki.domain.source_date import CHANGED, SourceDate, describe
from gungye_wiki.domain.told import NEXT_IN_JSON, in_text, inert, joined, option_in_text, quotation

Row = Mapping[str, Any]
ROWS, PASSAGES = 20, 10  # how many of one step are written out


def lines_of_filter(one: Filtered, listing: bool) -> list[str]:
    lines = [f"filter: {in_text(one.said)} (rows matched: {one.matched})"]
    lines += [f"  {n} row(s) have no {name}: {'listed too, marked' if one.unknown_shown else 'left out, --include-unknown lists them'}" for name, n in one.unknown.items() if n]
    if one.passages:
        lines.append(f"  {one.passages} passage(s) of the originals {'have no date that is known' if listing else 'match the question and have no date that this filter asks for: left out, add --include-unknown or ask without it to see them' if one.undated else 'match the question and cannot be judged by this filter: left out, ask without it to see them'}")
    if one.texts:
        lines.append("  the originals have passages too, which are judged by the filter only with words: ask with words to see them")
    if one.short:
        lines.append(f"  may be short: no reader knows {', '.join(one.short[:3])}{f' and {len(one.short) - 3} more' if len(one.short) > 3 else ''}")
    if one.next:
        lines.append(f"  next: {option_in_text('--after', one.next, NEXT_IN_JSON)}")
    return lines


def lines_of_what_is_missing(so_far: SoFar, related: bool) -> list[str]:
    """What the results do not say by themselves. `related`: the relations of the rows asked for by name are listed apart."""
    out, lines = so_far.outcome, []
    if out.stands:
        lines.append("no place holds all of it: " + "; ".join(f"{in_text(', '.join(one['words']))} in {in_text(', '.join(one['in']))}" for one in out.stands))
    lines += [f"{in_text(name)} is written {in_text(', '.join(found))} here" for name, found in out.spelled.items()]
    lines += [f"no {in_text(name)} here; similar: {in_text(', '.join(found))}; calls and relations below belong to that other name" for name, found in out.similar.items()]
    for count, what in (
        (out.no_place, "match(es) for which there was no place; --limit shows more"), (out.called_left_out, "row(s) of the very name asked for; --limit shows more"),
        (so_far.edges_of_others if related else 0, "relation(s) of other rows"), (0 if related else out.edges_left_out, "relation(s)"),
    ):
        if count:
            lines.append(f"left out: {count} more {what}")
    if too_little := len(so_far.left_out - so_far.no_place):
        lines.append(f"left out: {too_little} weaker match(es) that hold too little of the question")
    if out.missing:
        parts_of = {w: f" (only in parts: {', '.join(found)})" for w, found in out.only_parts.items()}
        lines.append(f"not in this knowledge base: {', '.join(w + parts_of.get(w, '') for w in out.missing)}")
    if out.nowhere:
        lines.append(f"words of the question that stand nowhere here: {', '.join(out.nowhere)}")
    return lines + [f"searched {in_text(w)}" for w in out.widened]


class ResultText:
    """Writes the result of each step. `marks` says what stands beside a row, `related` as above, `names` those of the repositories."""

    def __init__(self, wiki: Wiki, marks: Mapping[str, str], related: bool, names: Mapping[str, str], *, max_rows: int = ROWS) -> None:
        self._wiki, self._marks, self._related, self._names = wiki, marks, related, names
        self._max_rows = max(1, max_rows)
        self._said: set[str] = set()
        self._everywhere = ""
        self.dates: Mapping[Cited, SourceDate] = {}
        self.written: Mapping[str, RecordDate] = {}
        self.beside = NOTHING_BESIDE  # running branches and ended services

    def cited(self, results: Sequence[Row]) -> list[Row]:
        """All evidence that is written out, and the passages in the form of evidence."""
        found: list[Row] = []
        for data in results:
            kind, items = data.get("kind"), data.get("items", [])
            if kind in ("nodes", "graph"):
                found += [ev for n in items[: self._max_rows] for ev in self._wiki.evidence_of(n["id"])]
            elif kind == "chunks":
                found += [chunk_as_cited(ch, self._wiki.sources) for ch in items[:PASSAGES]]
            elif kind == "sources":
                self._wiki.passages.read(s["id"] for s in items)
                found += [ev for s in items for ev in self._behind(s)]
        self._read_marks(results)
        places = [(str(ev["row_key"]), int(ev["seq"])) for ev in found]
        read_ahead(self._wiki.drift, places)
        self._wiki.read_newer(found)
        return found

    def _read_marks(self, results: Sequence[Row]) -> None:
        """What stands beside each row, passage and relation that is written out, read together."""
        keys: list[str] = []
        for data in results:
            kind, items = data.get("kind"), data.get("items", [])
            if kind in ("nodes", "graph"):
                keys += [format_row_key("node", (n["id"],)) for n in items]
            elif kind == "chunks":
                keys += [str(ch["chunk_id"]) for ch in items]
            elif kind == "sources":
                keys += [str(s.get("row_key") or s["id"]) for s in items]
            keys += [f"edge:{e['src']}|{e['rel']}|{e['dst']}" for e in (items if kind == "edges" else data.get("edges", ()))]
        read_ahead(self._marks, keys)

    def _behind(self, excerpt: Row) -> list[Row]:
        if excerpt["id"] in self._wiki.passages:
            return [chunk_as_cited(self._wiki.passages[excerpt["id"]], self._wiki.sources)]
        return [ev for ev in self._wiki.evidence.get(str(excerpt.get("row_key") or ""), []) if ev["seq"] == excerpt["seq"]]

    def read_from(self, cited: Sequence[Row]) -> list[str]:
        """Where all code of the answer was read from is said once."""
        origins = {self._origin(ev) for ev in cited} - {None}
        self._everywhere = (origins.pop() or "") if len(origins) == 1 else ""
        return [f"code read from {in_text(self._everywhere)}"] if self._everywhere else []

    def _origin(self, ev: Row) -> str | None:
        """Where a piece of code was read from; None for what is no code."""
        if self._wiki.adapter_of_source(ev["source"]) != "code":
            return None
        return mask_values(read_from(ev["source"], json.loads(ev["anchor_json"]), self._names))

    def _at_origin(self, ev: Row | None, cite: str) -> str:
        origin = "" if self._everywhere or ev is None else self._origin(ev)
        return f"{origin} {cite}" if origin else cite

    def _when(self, key: str, seq: int) -> str:
        return f" · {describe(self.dates[key, seq], self._wiki.clock.now())}" if (key, seq) in self.dates else ""

    def _written(self, key: str) -> str:
        """Since when the row or the passage is in this wiki; the day of its original stands beside its place."""
        return f"; {describe_record(self.written[key])}" if key in self.written else ""

    def node(self, n: Row) -> str:
        key = format_row_key("node", (n["id"],))
        cites = [in_text(self._at_origin(ev, self._wiki.citation(ev)) + self._when(key, int(ev["seq"]))) + inert(self.beside.of(ev)) for ev in self._wiki.evidence_of(n["id"])]
        return f"  - {grade_badge(n)} {in_text(n['id'])} ({in_text(n['type'])}): {in_text(n['label'])} — {', '.join(cites) or '미확인'}{self._written(key)}{inert(marks_of(n, self._said) + self._marks.get(key, ''))}"

    def step(self, name: str, data: Row) -> list[str]:
        """The lines of one step."""
        kind, items = data.get("kind"), data.get("items", [])
        writes: dict[Any, tuple[str, Callable[[Sequence[Row]], list[str]]]] = {
            "nodes": ("node(s)", self._nodes), "graph": ("node(s)", self._nodes), "sources": ("source excerpt(s)", self._excerpts), "chunks": ("chunk(s)", self._passages),
            "drifts": ("drift check(s)", self._drifts), "edges": ("path edge(s)", self._edges),
        }
        if kind == "counts":
            return [f"[{name}] counts: {in_text(items)}"]
        if kind == "graph" and self._related:
            return [f"[{name}] {len(items)} node(s) in all: those related to what was named are listed above"]
        if kind not in writes:
            return []
        what, lines_of = writes[kind]
        beside = ", text of the sources and no reviewed rows" if kind == "chunks" and any(c.get("beside") for c in items) else ""
        return [f"[{name}] {len(items)} {what}{beside}", *lines_of(items)]

    def _nodes(self, items: Sequence[Row]) -> list[str]:
        """What holds, what is open, what is no longer in force: among the answers and among the weak rows each."""
        lines: list[str] = []
        parts: dict[tuple[bool, int], list[Row]] = defaultdict(list)
        for n in items[: self._max_rows]:
            parts[bool(n.get("weak")), place(self._wiki.decisions.get(n["id"]))].append(n)
        under_open = apart_from_name = False
        for (faint, stands), group in sorted(parts.items(), key=lambda part: part[0]):
            if faint and self._related and not apart_from_name:
                lines.append("  these only share words with the question:")
                apart_from_name = True
            if stands == 1:
                lines.append(f"  not decided yet: {len(group)}, no basis for a statement of fact")
            elif under_open:  # so that nobody reads these as open
                lines.append(f"  {'no longer in force' if stands > 1 else 'decided or no decision, but only a part of the question'}: {len(group)}")
            under_open = stands == 1
            lines += map(self.node, sorted(group, key=lambda n: self.beside.gone(self._wiki.evidence_of(n["id"]))))
        if len(items) > self._max_rows:
            omitted = len(items) - self._max_rows
            lines.append(f"  ... {omitted} more row(s) not shown (--limit {len(items)} or --json shows all)")
        return lines

    def _excerpts(self, items: Sequence[Row]) -> list[str]:
        lines = []
        for s in sorted(items, key=lambda s: self.beside.gone(self._behind(s))):
            key, behind = s.get("row_key") or s["id"], next(iter(self._behind(s)), None)
            lines.append(f"  - {grade_badge(s)} {in_text(self._at_origin(behind, s['citation']))}{self._when(key, s.get('seq', 0))}{inert(self.beside.of(behind)) if behind else ''} ({in_text(s['label'])}){inert(marks_of(s, self._said) + self._marks.get(key, ''))}")
            lines += [f"      <read error: {in_text(s['read_error'])}>"] if s.get("read_error") else quotation(str(s["text"]), 4, "      ")
        return lines

    def _passages(self, items: Sequence[Row]) -> list[str]:
        lines = []
        for ch in sorted(items[:PASSAGES], key=lambda ch: self.beside.gone([ch])):
            key, first_line = ch["chunk_id"], NO_TEXT if ch["text"] is None else ch["text"].splitlines()[0] if ch["text"] else ""
            lines.append(f"  - {in_text(self._at_origin(ch, self._wiki.place_of(ch) or key))}{self._when(key, 0)}{self._written(f'chunk:{key}')}{inert(self.beside.of(chunk_as_cited(ch, self._wiki.sources)) + self._marks.get(key, '') + marks_of(ch, self._said))}: {in_text(first_line[:100])}")
        return lines

    def _drifts(self, items: Sequence[Row]) -> list[str]:
        return [f"  - {d['status']} {in_text(d['citation'])}{' -> ' + in_text(d['new_anchor']) if d['new_anchor'] else ''} ({in_text(d['detail'])})" for d in items]

    def _edges(self, items: Sequence[Row]) -> list[str]:
        lines = []
        asked = self.beside is not NOTHING_BESIDE  # else the evidence of a relation has nothing to say
        drawn: dict[int, list[Row]] = {id(e): self._wiki.evidence.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}", [])[:1] if asked else [] for e in items}
        for e in sorted(items, key=lambda e: self.beside.gone(drawn[id(e)])):
            said = address_note(e) + stands_beside(e, self._wiki.decisions) + self._marks.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}", "") + marks_of(e)
            said += "".join(map(self.beside.of, drawn[id(e)]))
            lines.append(f"  - {in_text(e['src'])} {joined(in_text(e['rel']), e.get('two_way'))} {in_text(e['dst'])}{f' [{e[SEVERAL]}]' if e.get(SEVERAL) else ''}{f' [{in_text(values)}]' if (values := in_words(e)) else ''} {grade_badge(e)}{NO_REASON[1] if e.get('no_reason') else ''}{inert(said)}")
        return lines


def lines_of_dates(stated: Mapping[Cited, str], dates: Mapping[Cited, SourceDate]) -> list[str]:
    lines = []
    for url in dict.fromkeys(stated.values()):
        lines.append(f"link given in the document, not checked: {url} (for {', '.join(map(in_text, dict.fromkeys(key for (key, _), of_one in stated.items() if of_one == url)))})")
    if any(d.meaning == CHANGED and d.at for d in dates.values()):
        lines.append("dates: the last commit that changed the cited lines in this repository; copied code may be older")
    return lines
