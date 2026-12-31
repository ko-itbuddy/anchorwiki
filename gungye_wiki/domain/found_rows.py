"""What a question found, and the rules on it that need neither the wiki nor a clock."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.addresses import Address, rests_on
from gungye_wiki.domain.alignment import OWN_WORDS, Named, telling
from gungye_wiki.domain.decision import is_open
from gungye_wiki.domain.definition_text import program_behind
from gungye_wiki.domain.filters import Filtered
from gungye_wiki.domain.model import MODEL, PERSON, REFUTED, Rows
from gungye_wiki.domain.passages import two_sides
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.same_name import SEVERAL
from gungye_wiki.domain.told import told

FOUND, NOTHING, UNDECIDED = "found", "nothing", "undecided"


@dataclass
class QueryOutcome:
    ok: bool
    exit_code: int
    question: str
    citations: list[str] = field(default_factory=list)
    bundle: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    rendered_text: str = ""
    filtered: list[Filtered] = field(default_factory=list)  # what each filter of the plan did
    result: str = FOUND  # or WEAK, NOTHING, UNDECIDED; a plan without a search step has always "found"
    missing: list[str] = field(default_factory=list)  # words of the question that can be a name and are nowhere in this KB
    widened: list[str] = field(default_factory=list)  # which words were searched as which others
    near: list[str] = field(default_factory=list)  # known words to ask with, when nothing matched
    left_out: int = 0  # matches that are not shown
    no_place: int = 0  # those of them that hold enough of the question
    called_left_out: int = 0  # rows of the very name asked for, beyond the limit
    edges_left_out: int = 0
    called: dict[str, str] = field(default_factory=dict)  # row that is called just what the question names, the best first -> how it is written there
    several: dict[str, str] = field(default_factory=dict)  # row of the answer whose name has several definitions in its file -> the sentence
    body_at: int = 0  # the line of `rendered_text` where the rows begin
    stands: list[dict[str, Any]] = field(default_factory=list)  # which words stand where, when no place holds them all
    only_parts: dict[str, list[str]] = field(default_factory=dict)  # word of `missing` -> its parts, which stand here in different places
    nowhere: list[str] = field(default_factory=list)  # other words of the question that stand nowhere here; only said, nothing is decided by them
    spelled: dict[str, list[str]] = field(default_factory=dict)  # name of the question -> how it is written here
    similar: dict[str, list[str]] = field(default_factory=dict)  # name of the question that is not here -> other names that hold its words
    # Rows that only unreviewed everyday words lead to. No part of the answer: everything above is the same without them.
    leads: list[dict[str, Any]] = field(default_factory=list)
    leads_left_out: int = 0
    several_unread: int = 0  # files where nobody could look for several definitions of a name


def shortest_path(all_edges: Iterable[dict[str, Any]], a_ids: list[str], b_ids: set[str], max_hops: int) -> list[dict[str, Any]]:
    adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in all_edges:
        adj[e["src"]].append(e)
        adj[e["dst"]].append(e)
    q: deque[tuple[str, list[dict[str, Any]]]] = deque((s, []) for s in a_ids)
    visited: set[str] = set(a_ids)
    while q:
        cur, path = q.popleft()
        if cur in b_ids:
            return path
        if len(path) >= max_hops:
            continue
        for e in adj.get(cur, []):
            nxt = e["dst"] if e["src"] == cur else e["src"]
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, path + [e]))
    return []


def graded(
    bundle: dict[str, Any], refuted: Collection[str], by_person: Collection[str], addresses: Collection[Address],
    evidence: Mapping[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """The same results with `refuted` as the grade of what review refuted, who confirmed the rest, and whether that cites a source."""

    def grade(key: str, item: dict[str, Any]) -> dict[str, Any]:
        if key in refuted:
            return dict(item, confidence=REFUTED)
        if item.get("confidence") != "confirmed":
            return item
        bare = key.startswith(("node:", "edge:")) and not evidence.get(key, [])
        return dict(item, confirmed_by=PERSON if key in by_person else MODEL, **({"no_source": True} if bare else {}))

    def mark(table: str, item: dict[str, Any]) -> dict[str, Any]:
        item = grade(row_key_for_row(table, item), item)
        rests = rests_on(item, addresses) if table == "edge" else []
        return dict(item, rests_on=rests) if rests else item

    marked = {}
    for name, data in bundle.items():
        data, kind = dict(data), data.get("kind")
        if kind in ("nodes", "graph", "edges"):
            data["items"] = [mark("edge" if kind == "edges" else "node", one) for one in data["items"]]
            if "edges" in data:
                data["edges"] = [mark("edge", e) for e in data["edges"]]
        elif kind == "sources":
            data["items"] = [grade(str(s.get("row_key") or ""), s) for s in data["items"]]
        marked[name] = data
    return marked


def marks_of(item: Mapping[str, Any], said: set[str] | None = None) -> str:
    """What a reader must know of a row, a passage, an excerpt or a relation before using it.

    Which words a sound row holds is said once, `said` are the rows of which it was said.
    """
    out = " [undecided]" if is_open(item.get("decision")) else ""
    if item.get("no_source"):
        out += " [no source given: a person said so]" if item.get("confirmed_by") == PERSON else " [no source given: a model's review alone confirms nothing]"
    if program := program_behind(item):
        out += f" [read by {told(program)}: the server may never register it, and a prefix from the environment may be missing]"
    if item.get("undecided"):  # it goes to such a row
        out += f" [undecided: {told(', '.join(item['undecided']))}]"
    if item.get("found_by"):
        out += f" [found only through unreviewed everyday words: {told(', '.join(item['found_by']))}]"
    if item.get("unknown"):
        out += f" [not recorded: {told(', '.join(item['unknown']))}]"
    if item.get("in_answer"):
        out += " [also in the answer, beside another row]"
    if item.get(SEVERAL):
        out += f" [{item[SEVERAL]}]"
    if item.get("same_heading"):
        out += f" [found by its heading, like {item['same_heading']} more below it]"
    if item.get("same_file"):
        out += f" [{item['same_file']} more in this file]"
    if item.get("another"):
        return f"{out} [weak: not the one asked for: {told(item['another'])}]"
    if held := ", ".join(item.get("holds") or ()):
        if not item.get("weak"):
            key = str(item.get("id") or item.get("chunk_id"))
            if said is None or key in said:
                return out
            said.add(key)
            return f"{out} [holds {held}]"
        rest = f", not {item['lacks'][0]}" if len(item["holds"]) + len(item["lacks"]) == 2 else ""
        return f"{out} [weak: holds {'' if rest else 'only '}{held}{rest}]"
    return f"{out} [weak: holds only a part of the question]" if item.get("weak") else out


def widened(named: Iterable[Named], read: Iterable[Rows]) -> list[str]:
    """`"typed words" as other words of the same concept`, for each concept a question named."""
    others: dict[str, list[str]] = defaultdict(list)
    concepts: dict[str, dict[str, Any]] = {}
    terms: dict[tuple[str, str], dict[str, Any]] = {}
    for rows in read:
        concepts |= {str(c["key"]): c for c in rows.table("concept")}
        terms |= {(str(t["term"]), str(t["concept"])): t for t in rows.table("term")}
    for key, concept in sorted(concepts.items()):
        if not key.startswith(OWN_WORDS):
            others[key].append(str(concept["phrase"]).lower())
    for (term, concept_key), _ in sorted(terms.items()):
        if concept_key in others:
            others[concept_key].append(term)
    out = []
    for name in named:
        words = dict.fromkeys(w for c in sorted(name.concepts) for w in others.get(c, ()) if w and w != name.words.lower())
        if words:
            out.append(f'"{name.words}" as {", ".join(words)}')
    return list(dict.fromkeys(out))


def by_name_first(
    strong: dict[str, float], faint: dict[str, list[str]], held: Mapping[str, Mapping[str, float]], subject: list[str], offered: Collection[str],
    *, names: Collection[str], longer: Collection[str], called: Collection[str], led_to: Collection[str],
) -> tuple[dict[str, float], dict[str, list[str]], tuple[list[str], list[str]] | None]:
    """(what is an answer, what is weak -> the words it holds, the two sides when nothing holds a name of the question and the rest of it together).

    `names` of the question are known here; `longer` writes a longer one, `called` is called just so, and a concept of the question `led_to` the others.
    """
    def words_of(ids: Iterable[str]) -> dict[str, list[str]]:
        return {i: list(held.get(i, ())) for i in ids}

    # What writes a longer name is shown, never as the answer.
    strong, faint = {i: much for i, much in strong.items() if i not in longer}, {**faint, **words_of(i for i in offered if i in longer)}
    if called:  # then a row or passage without the name is no answer, whatever else it holds
        without = {i for i in strong if names and i not in called and i not in led_to and not any(key in names for key in held.get(i, ()))}
        firmest = max(strong.values(), default=1.0)
        strong = {**{i: much for i, much in strong.items() if i not in without}, **dict.fromkeys(called, firmest)}
        faint = {**{i: words for i, words in faint.items() if i not in called}, **words_of(without)}
    elif names and (halves := two_sides(names, telling(subject), held, sorted(offered))):
        # Nothing holds the name and the rest together: both are shown, marked, and neither shuts the other out.
        both = {i: sum(held[i].values()) for side in halves for i in side}
        return both, words_of({*strong, *faint} - both.keys()), halves
    return strong, faint, None
