"""Which code file and which stored screen agree in facts that are stored already.

A fact counts for a pair only when it stands on one screen and in one file. A pair is joined when two such facts
agree, one of them more than a name, and nothing speaks for another file or another screen. All else is a candidate.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.domain.drawn_screens import DRAWS
from kagkit.domain.model import Rows
from kagkit.domain.node_id import evidence_by_key, new_id, place_of
from kagkit.domain.refuted import refuted_rows
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.screen_titles import titles_of
from kagkit.domain.writer_rules import attrs_of

SCREEN = "screen"
NAME, TITLE, BUTTON, ROUTE = "name", "title", "button", "route"
_COMMON = 5  # what stands on more screens or in more files than this points to none of them


@dataclass(frozen=True)
class Fact:
    kind: str
    words: str
    proof: str  # row key whose evidence shows it in the code


@dataclass(frozen=True)
class Candidate:
    code: str  # the component when it is certain, else the file
    facts: tuple[Fact, ...]


@dataclass
class ScreenFacts:
    joined: dict[str, Candidate] = field(default_factory=dict)  # screen -> its code
    open: dict[str, list[Candidate]] = field(default_factory=dict)  # screen -> what it may be, often nothing
    without_screen: list[str] = field(default_factory=list)  # files with titles that no screen was found for


def _plain(words: str) -> str:
    return " ".join(unicodedata.normalize("NFC", words).casefold().split())


def _bare(words: str) -> str:
    """Letters and digits alone: `RefundPage`, `refund-page` and `Refund page` are one name."""
    return "".join(c for c in _plain(words) if c.isalnum())


def _texts_of_screens(rows: Rows, screens: Mapping[str, dict[str, Any]]) -> dict[str, set[str]]:
    """Screen -> the texts it shows; the reader of the design writes each as an item of a list. An address in it counts alone too."""
    chunks = rows.by_key("chunk")
    found: dict[str, set[str]] = {view: set() for view in screens}
    for link in rows.table("chunk_node"):
        chunk = chunks.get((link["chunk_id"],)) if link["node_id"] in found else None
        for line in (chunk["text"] or "").split("\n") if chunk is not None else ():
            if line.startswith("- "):
                found[link["node_id"]].update([_plain(line[2:]), *(w for w in _plain(line).split() if w.startswith("/"))])
    return found


class _Code:
    """What the stored code shows, by file."""

    def __init__(self, rows: Rows, refuted: Collection[str]) -> None:
        self.evidence = evidence_by_key(rows)
        self.facts: dict[str, dict[tuple[str, str], Fact]] = {}  # file -> (how it is looked up, words) -> fact
        self.titled: list[str] = []
        self.components: dict[str, list[str]] = {}
        nodes = rows.by_key("node")
        for node in rows.table("node"):
            if (at := place_of(str(node["id"]))) is None:
                continue
            _, source, path, symbol = at
            file = new_id("module", source, path)
            if node["type"] == "module":
                titles = titles_of(node)
                self.titled += [file] if titles else []
                for title in titles:
                    self._add(file, TITLE, title, f"node:{file}")
                self._add(file, NAME, path.rpartition("/")[2].partition(".")[0], f"node:{file}")
            elif node["type"] in ("function", "class") and symbol[:1].isupper() and "." not in symbol:
                self.components.setdefault(file, []).append(str(node["id"]))
                self._add(file, NAME, symbol, f"node:{node['id']}")
        for edge in rows.table("edge"):
            if edge["rel"] == "requests" and row_key_for_row("edge", edge) not in refuted:
                self._request(edge, nodes.get((edge["dst"],)))

    def _add(self, file: str, kind: str, words: str, proof: str) -> None:
        key = (NAME, _bare(words)) if kind == NAME else (TITLE, _plain(words))
        if _bare(words) and proof in self.evidence:
            self.facts.setdefault(file, {}).setdefault(key, Fact(kind, words, proof))

    def _request(self, edge: dict[str, Any], route: dict[str, Any] | None) -> None:
        proof = row_key_for_row("edge", edge)
        at = place_of(str(edge["src"]))
        files = {new_id("module", at[1], at[2])} if at is not None else set()
        for item in self.evidence.get(proof, []):
            for said in json.loads(item["locator_json"]).get("said") or ():
                file = new_id("module", str(item["source"]), said["path"])
                files.add(file)
                self._add(file, BUTTON, said["text"], proof)
        path = str(attrs_of(route).get("path") or "") if route is not None else ""
        for file in files:
            self._add(file, ROUTE, path, proof)

    def component(self, file: str) -> str:
        """The one stored component whose lines hold the title of the file; else the file."""
        own = self.evidence.get(f"node:{file}", [])
        if file not in self.titled or not own:
            return file
        line = json.loads(own[0]["locator_json"]).get("line", 0)
        around = []
        for node_id in self.components.get(file, ()):
            at = json.loads(self.evidence[f"node:{node_id}"][0]["locator_json"]) if f"node:{node_id}" in self.evidence else {}
            if at.get("line", 0) <= line <= at.get("line_end", -1):
                around.append(node_id)
        return around[0] if len(around) == 1 else file


def _file_of(node_id: str) -> str:
    at = place_of(node_id)
    return new_id("module", at[1], at[2]) if at is not None else node_id


def _enough(facts: Iterable[Fact]) -> bool:
    """Two facts that say different words, and not only names."""
    kept = list(facts)
    return len({_bare(f.words) for f in kept}) > 1 and any(f.kind != NAME for f in kept)


def drawn_pairs(rows: Rows, *, by_tool: bool = True) -> list[tuple[str, str]]:
    """(code, screen) of the stored relations that review did not refute; without `by_tool` those of a person or a model."""
    refuted = refuted_rows(rows)
    return [
        (str(e["src"]), str(e["dst"])) for e in rows.table("edge")
        if e["rel"] == DRAWS and (by_tool or e["origin"] != "extract") and row_key_for_row("edge", e) not in refuted
    ]


def screen_facts(rows: Rows, drawn: Iterable[tuple[str, str]]) -> ScreenFacts:
    """`drawn`: (code, screen) of the relations that stand whatever the facts say. Their screens are not asked for."""
    drawn = list(drawn)
    cited = {str(e["row_key"]) for e in rows.table("evidence")}
    screens = {str(n["id"]): n for n in rows.table("node") if n["type"] == SCREEN and f"node:{n['id']}" in cited}
    if not screens:
        return ScreenFacts()
    wrong = refuted_rows(rows)
    code, taken = _Code(rows, wrong), {view for _, view in drawn}
    busy = {_file_of(src) for src, _ in drawn}
    refuted = {
        (_file_of(str(e["src"])), str(e["dst"])) for e in rows.table("edge") if e["rel"] == DRAWS and row_key_for_row("edge", e) in wrong
    }
    shown = {view: {(TITLE, words) for words in texts} for view, texts in _texts_of_screens(rows, screens).items()}
    for view, node in screens.items():
        shown[view].add((NAME, _bare(str(node["label"]))))
    files_with: dict[tuple[str, str], list[str]] = {}
    for file, facts in code.facts.items():
        for key in facts:
            files_with.setdefault(key, []).append(file)
    screens_with: dict[tuple[str, str], int] = {}
    for keys in shown.values():
        for key in keys:
            screens_with[key] = screens_with.get(key, 0) + 1

    agree: dict[str, dict[str, list[Fact]]] = {}  # screen -> file -> what both say
    sure: dict[str, dict[str, list[Fact]]] = {}  # the same, of what stands on one screen and in one file
    rivals: dict[str, set[str]] = {}  # screen -> files whose title stands on it
    points_to: dict[str, set[str]] = {}  # file -> screens it alone shares something with
    for view, keys in shown.items():
        for key in sorted(keys):
            files = files_with.get(key, [])
            rivals.setdefault(view, set()).update(f for f in files if code.facts[f][key].kind == TITLE)
            if len(files) > _COMMON or screens_with[key] > _COMMON:
                continue
            for file in files:
                agree.setdefault(view, {}).setdefault(file, []).append(code.facts[file][key])
                if len(files) == 1 and screens_with[key] == 1:
                    sure.setdefault(view, {}).setdefault(file, []).append(code.facts[file][key])
                    points_to.setdefault(file, set()).add(view)

    found = ScreenFacts()
    for view in sorted(set(screens) - taken):
        certain = sure.get(view, {})
        file = next(iter(certain), "")
        if (
            len(certain) == 1 and _enough(certain[file]) and points_to[file] == {view} and rivals[view] <= {file}
            and file not in busy and (file, view) not in refuted
        ):
            found.joined[view] = Candidate(code.component(file), tuple(agree[view][file]))
        else:
            found.open[view] = [
                Candidate(code.component(f), tuple(facts)) for f, facts in sorted(agree.get(view, {}).items()) if (f, view) not in refuted
            ]
    has_screen = busy | {_file_of(c.code) for c in found.joined.values()}
    found.without_screen = sorted(set(code.titled) - has_screen)
    return found
