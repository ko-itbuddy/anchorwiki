"""Deterministic logical-form query executor."""

from __future__ import annotations

import functools
import json
from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.application.open_ends_uc import unread_libraries
from kagkit.application.same_name_uc import SEVERAL, names_with_several
from kagkit.application.snapshot_uc import folders_away
from kagkit.application.source_dates_uc import Cited, chunk_as_cited, date_citations
from kagkit.application.sources import all_but, own_sources, resolve_source
from kagkit.application.stated_links_uc import documents_of, stated_links
from kagkit.application.findings import Found, Made
from kagkit.domain.alignment import (
    LEADS,
    LONGER,
    OWN_WORDS,
    WEAK,
    WEAK_ROWS,
    Expansion,
    Named,
    all_sides,
    content_words,
    expand,
    expand_terms,
    forms,
    held_words,
    judge_each,
    names_in,
    letter_pairs,
    nearest,
    rank,
    said_words,
    standing_for,
    telling,
    tokenize_question,
)
from kagkit.domain.decision import NOT_RECORDED, Standing, arranged, is_open, not_in_force, place
from kagkit.domain.decision import describe as describe_decision, stands_beside
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.documents import DOCUMENT
from kagkit.domain.logical_form import QueryPlan, default_plan, list_plan
from kagkit.domain.addresses import Address, address_note, rests_on
from kagkit.domain.answer_schema import grade_badge
from kagkit.domain.model import MODEL, PERSON, REFUTED, Anchor, DriftStatus, Locator, Rows, Source
from kagkit.domain.filters import (
    STEP_TIMES,
    TIMES,
    FilterError,
    Filtered,
    Page,
    Where,
    argument,
    check_field,
    declared_for,
    fields_of,
    in_order_of,
    in_time,
    matches,
    parse_condition,
    settled,
)
from kagkit.domain.names import Name, asked_numbers, cuts, either_or, exact_names, is_called, joined_to, keys_of_name, rest_of, together, words_with
from kagkit.domain.passages import beside_rows, best_first, document_of, in_different_places, more_in_file, one_for_each_heading, spread, two_sides
from kagkit.domain.pack_schema import Pack
from kagkit.domain.read_from import read_from, repository_names
from kagkit.domain.redaction import mask_tree, mask_values
from kagkit.domain.relations import TABLE_WORDS, beside_its_type
from kagkit.domain.row_hash import format_row_key, row_key_for_row
from kagkit.domain.writer_rules import attrs_of
from kagkit.domain.record_date import RecordDate, describe_record
from kagkit.domain.row_time import as_text
from kagkit.domain.source_date import CHANGED, IN_FORCE, SourceDate, describe
from kagkit.domain.told import NEXT_IN_JSON, in_text, inert, option_in_text, quotation, told
from kagkit.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    SourceCache,
    WorkspaceFS,
)


AT_FIRST = 1000  # of how many passages, best first, the dates are asked for before those of all others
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
    called: dict[str, str] = field(default_factory=dict)  # row that is called just what the question names -> how it is written there
    several: dict[str, str] = field(default_factory=dict)  # row of the answer whose name has several definitions in its file -> the sentence
    body_at: int = 0  # the line of `rendered_text` where the rows begin
    stands: list[dict[str, Any]] = field(default_factory=list)  # which words stand where, when no place holds them all
    only_parts: dict[str, list[str]] = field(default_factory=dict)  # word of `missing` -> its parts, which stand here in different places
    spelled: dict[str, list[str]] = field(default_factory=dict)  # name of the question -> how it is written here
    # Rows that only unreviewed everyday words lead to. No part of the answer: everything above is the same without them.
    leads: list[dict[str, Any]] = field(default_factory=list)
    leads_left_out: int = 0
    several_unread: int = 0  # files where nobody could look for several definitions of a name


def _shortest_path(
    all_edges: list[dict[str, Any]], a_ids: list[str], b_ids: set[str], max_hops: int
) -> list[dict[str, Any]]:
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


def _format_evidence_entry(
    ev: dict[str, Any],
    pack: Pack,
    src_map: dict[str, Source],
    adapters: dict[str, EvidenceAdapter],
    superseded: Mapping[tuple[str, int], str] | None = None,
) -> tuple[str, str]:
    """(adapter name, citation). `superseded` holds what a check of all evidence already found."""
    kind_spec = pack.evidence_kinds.get(ev["kind"])
    adapter_name = kind_spec.adapter if kind_spec else ev["kind"]
    adapter = adapters.get(adapter_name)
    loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
    anc = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
    if adapter is None:
        return ev["kind"], f"{ev['source']}:{ev['locator_json']}"
    cite = adapter.format(loc, anc)
    src = src_map.get(ev["source"])
    if superseded is not None:
        if new_cite := superseded.get((str(ev["row_key"]), int(ev["seq"]))):
            cite = f"{cite} [superseded -> {new_cite}]"
    elif src is not None:
        drift = adapter.is_current(src, loc, anc)
        if drift.status == DriftStatus.SUPERSEDED and drift.new_anchor is not None:
            new_cite = adapter.format(loc, drift.new_anchor)
            cite = f"{cite} [superseded -> {new_cite}]"
    return adapter_name, cite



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
        if kind in ("nodes", "graph"):
            data["items"] = [mark("node", n) for n in data.get("items", [])]
            if "edges" in data:
                data["edges"] = [mark("edge", e) for e in data["edges"]]
        elif kind == "edges":
            data["items"] = [mark("edge", e) for e in data.get("items", [])]
        elif kind == "sources":
            data["items"] = [
                grade(str(s.get("row_key") or ""), s) for s in data.get("items", [])
            ]
        marked[name] = data
    return marked




def _marks(item: Mapping[str, Any], said: set[str] | None = None) -> str:
    """What a reader must know of a row, a passage, an excerpt or a relation before using it.

    Which words a sound row holds is said once, `said` are the rows of which it was said.
    """
    out = " [undecided]" if is_open(item.get("decision")) else ""
    if item.get("no_source"):
        out += " [no source given: a person said so]" if item.get("confirmed_by") == PERSON else " [no source given: a model's review alone confirms nothing]"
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


def _widened(named: list[Named], read: Iterable[Rows]) -> list[str]:
    """`"typed words" as other words of the same concept`, for each concept a question named."""
    others: dict[str, list[str]] = defaultdict(list)
    concepts = {str(c["key"]): c for rows in read for c in rows.table("concept")}
    terms = {(str(t["term"]), str(t["concept"])): t for rows in read for t in rows.table("term")}
    for _, concept in sorted(concepts.items()):
        if not concept["key"].startswith(OWN_WORDS):
            others[concept["key"]].append(str(concept["phrase"]).lower())
    for _, term in sorted(terms.items()):
        if term["concept"] in others:
            others[term["concept"]].append(str(term["term"]))
    out = []
    for name in named:
        words = dict.fromkeys(w for c in sorted(name.concepts) for w in others.get(c, ()) if w and w != name.words.lower())
        if words:
            out.append(f'"{name.words}" as {", ".join(words)}')
    return list(dict.fromkeys(out))


def _places(ids: Collection[str], passages: Mapping[str, Mapping[str, Any]], nodes: Collection[str], scored: Mapping[str, float]) -> list[str]:
    """The first few places of these rows and passages: documents and ids, not every paragraph."""
    rows = sorted((i for i in ids if i in nodes), key=lambda i: (-scored.get(i, 0.0), i))
    texts = [i for i in passages if i in ids]
    return list(dict.fromkeys([*rows, *(document_of(passages[i]["locator_json"]) or str(passages[i]["source"]) for i in texts)]))[:3]


@dataclass(frozen=True)
class _Asked:
    """What one search of a plan asks of what it finds."""

    where: Where  # as it was asked, without the types that a search leaves out by itself
    rows: Collection[str]  # those that meet it
    may: Callable[[str], bool]  # whether such a row may be one of this search
    left: set[str] = field(default_factory=set)  # passages that it left out, because that cannot be told of them


class CitedEvidence(dict[str, list[dict[str, Any]]]):
    """Evidence rows by row key, read from the store when a row is cited."""

    def __init__(self, store: KnowledgeStore) -> None:
        super().__init__()
        self._store = store

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self[key] = self._store.evidence(key)
        return self[key]

    def read(self, keys: Iterable[str]) -> None:
        """Read these together, before each of them is asked for."""
        if missing := {key for key in keys if key not in self}:
            self.update(self._store.evidence_of(missing))

    def read_for(self, results: Iterable[Mapping[str, Any]]) -> None:
        """The evidence of all rows and relations in these results of steps."""
        for data in results:
            items, relations = data.get("items", ()), data.get("edges", ())
            if data.get("kind") == "edges":
                items, relations = (), items
            if data.get("kind") in ("nodes", "graph", "edges"):
                self.read([*(format_row_key("node", (n["id"],)) for n in items if "id" in n), *(row_key_for_row("edge", e) for e in relations)])


class ById(Mapping[str, dict[str, Any]]):
    """Rows of "node" or "chunk" by their id, read from the store when they are asked for; `read` takes many at once."""

    def __init__(self, store: KnowledgeStore, table: str) -> None:
        self._store, self._table = store, table
        self._key = "id" if table == "node" else "chunk_id"
        self._found: dict[str, dict[str, Any] | None] = {}

    def read(self, ids: Iterable[str]) -> None:
        if new := {str(i) for i in ids if i not in self._found}:
            self._found |= dict.fromkeys(new) | {str(r[self._key]): r for r in self._store.by_id(self._table, new)}

    def __getitem__(self, one: str) -> dict[str, Any]:
        self.read([one])
        if (row := self._found[one]) is None:
            raise KeyError(one)
        return row

    def in_hand(self) -> Collection[str]:
        """The ids that were asked for so far."""
        return self._found.keys()

    def __iter__(self) -> Iterator[str]:
        raise TypeError("a question reads the rows it needs, not all of them")

    def __len__(self) -> int:
        raise TypeError("a question reads the rows it needs, not all of them")


def _path_between(store: KnowledgeStore, a_ids: list[str], b_ids: set[str], max_hops: int, refuted: Collection[str]) -> list[dict[str, Any]]:
    """The shortest path; the relations are read step by step from `a_ids`, until one of `b_ids` is reached."""
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    reached, ring = set(a_ids), set(a_ids)
    for _ in range(max_hops):
        if not ring or reached & b_ids:
            break
        new = [e for e in store.neighbours(sorted(ring), depth=1)[1] if row_key_for_row("edge", e) not in refuted]
        edges |= {(e["src"], e["rel"], e["dst"]): e for e in new}
        ring = {end for e in new for end in (e["src"], e["dst"])} - reached
        reached |= ring
    return _shortest_path([edges[key] for key in sorted(edges)], a_ids, b_ids, max_hops)


class Links:
    """Which passages and rows belong together, read from the store for those that are asked for.

    Dicts and not sets: these are walked, and a set has another order in every run. A link that review refuted does not come back because the text names the row.
    """

    def __init__(self, store: KnowledgeStore, refuted: Collection[str]) -> None:
        self._store, self._refuted = store, refuted
        self._read: dict[str, dict[str, dict[str, None]]] = {"chunk_id": {}, "node_id": {}}

    def rows_of(self, passages: Collection[str]) -> dict[str, dict[str, None]]:
        return self._of("chunk_id", passages)

    def passages_of(self, rows: Collection[str]) -> dict[str, dict[str, None]]:
        return self._of("node_id", rows)

    def _of(self, end: str, ids: Collection[str]) -> dict[str, dict[str, None]]:
        known = self._read[end]
        if new := {i for i in ids if i not in known}:
            known.update((i, {}) for i in new)
            for passage, row, recorded in self._store.links_of(end, new):
                if recorded or row_key_for_row("chunk_node", {"chunk_id": passage, "node_id": row}) not in self._refuted:
                    here, there = (passage, row) if end == "chunk_id" else (row, passage)
                    known[here][there] = None
        return {i: known[i] for i in ids}


def _reads_in_one_go(search: Callable[..., QueryOutcome]) -> Callable[..., QueryOutcome]:
    @functools.wraps(search)
    def run(*, store: KnowledgeStore, **given: Any) -> QueryOutcome:
        reading = getattr(store, "reading", None)
        try:
            if reading is None:
                return search(store=store, **given)
            with reading():
                return search(store=store, **given)
        except FilterError as exc:
            asked = given["plan"].question if given.get("plan") else given.get("question")
            return QueryOutcome(ok=False, exit_code=2, question=str(asked or ""), errors=[str(exc)])

    return run


@_reads_in_one_go
def execute_query(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str,
    dump_dir: str,
    question: str | None = None,
    plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
    check_store_fresh: bool = True,
    item_labels: dict[str, str] | None = None,
    superseded: Mapping[tuple[str, int], str] | None = None,
    with_dates: bool = False,
    dates_of: Callable[[Collection[str], datetime], dict[str, RecordDate]] | None = None,
    drift: Mapping[Cited, str] | None = None,
    refuted: Collection[str] = (),
    by_person: Collection[str] = (),
    addresses: Collection[Address] = (),
    decisions: Mapping[str, Standing],
    known_fields: bool = True,
    where: Where = Where(),
    page: Page | None = None,
) -> QueryOutcome:
    """`refuted` rows that the store still holds are marked, come last and join no path.

    `decisions` is how every decision of the base stands (`decision.standing`): one question cannot work that out
    without reading all rows, so who made the store hands it over.

    With `known_fields`, a plan that names a field which no row in hand has fails. Every search of the
    plan finds only rows that `where` leaves; what it adds as their neighbours may be others. A passage
    comes out only if it meets the conditions of the search behind it.
    """
    if check_store_fresh:
        expected_fp = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
        actual_fp = store.fingerprint()
        if actual_fp is None or actual_fp != expected_fp:
            return QueryOutcome(
                ok=False,
                exit_code=1,
                question=question or (plan.question if plan else ""),
                errors=["store is missing or stale; run build.py first"],
            )

    listing = plan is None and not (question or "").strip() and bool(where)  # without a question: all that the filter leaves
    active_plan = plan or (list_plan() if listing else default_plan(question or ""))
    page = page or (Page() if where and plan is None else None)
    if listing and page and not page.by:
        page = replace(page, by=TIMES["updated"], desc=True)
    if page and plan is not None:
        raise FilterError("--sort, --limit and --after work without --plan: a plan has its own Sort step and limit")
    sources = own_sources(store.load_all(without=all_but("source")).table("source"))
    node_by_id, chunk_by_id = ById(store, "node"), ById(store, "chunk")
    ev_by_key = CitedEvidence(store)
    src_map = {s["name"]: resolve_source(s, kb_dir, fs) for s in sources}
    links = Links(store, refuted)

    # Auto-prune cache if fetch stamp is newer than last prune.
    if cache is not None:
        stamp = load_fetch_stamp(fs, kb_dir, clock.now())
        if stamp:
            newest = max(stamp.values())
            last_p = cache.last_pruned()
            if last_p is None or newest > last_p:
                def _is_servable(src_name: str, kind: str, anchor_json: str) -> bool:
                    src = src_map.get(src_name)
                    ad = evidence_adapters.get(kind)
                    if src is None or ad is None:
                        return False
                    try:
                        anc = Anchor(kind=kind, data=json.loads(anchor_json))
                    except ValueError:
                        return False
                    return ad.is_servable(src, anc, as_of=None)

                cache.prune(_is_servable)
                cache.mark_pruned(newest)

    def evidence_kind(source: str) -> str:
        kind = str(src_map[source].kind) if source in src_map else ""
        return pack.evidence_kinds[kind].adapter if kind in pack.evidence_kinds else kind

    env: dict[str, Any] = {}
    searched: list[str] = []
    named_words: list[Named] = []
    concept_rows: list[Rows] = []  # what was read for each text that was searched for
    known = decisions
    best: list[str] = []  # the best row in force of each search
    leads: dict[str, tuple[float, list[str]]] = {}  # row that only unreviewed everyday words lead to -> its fit, the words
    weak: dict[str, list[str]] = {}  # row or chunk that holds too little to be an answer -> the words it holds
    answers: set[str] = set()  # what some search of this plan found to hold enough of its question
    same_heading: dict[str, list[str]] = {}  # passage found by its heading alone -> the others below that heading
    nowhere: list[str] = []  # words of the question that look like a name and that the KB does not have
    parts: dict[str, tuple[list[str], list[str]]] = {}  # weak row or passage -> the words of the question that it holds, and the others
    same_file: dict[str, int] = {}  # the last shown passage of a file -> how many more of that file answer too
    word_places: list[dict[str, Any]] = []  # which words stand where, when nothing holds the question in one place
    only_parts: dict[str, list[str]] = {}  # word of `nowhere` -> its parts, which this KB has in different places
    spelled: dict[str, list[str]] = {}  # name of the question -> how this KB writes it, when that is different
    another: dict[str, str] = {}  # row or passage that writes a name of the question only inside a longer one -> that one
    exactly: set[str] = set()  # those that write it by itself
    numbers_asked: dict[str, Name] = {}
    linked_by: dict[str, set[str]] = {}  # passage -> the rows that brought it in
    left_out: set[str] = set()  # matches that are not shown
    called: set[str] = set()  # rows that are called just what the question names
    called_left_out: set[str] = set()
    called_as: dict[str, str] = {}  # each of them, the best first -> how the question writes it
    edges_left_out = edges_of_others = 0
    no_place: set[str] = set()  # those of them that hold enough of the question

    dated: dict[str, dict[str, str]] = {}

    read_of: dict[str, set[str]] = {}

    def moment(name: str, nid: str) -> str | None:
        """A time of a row; read together with those of the other rows in hand."""
        read, found = read_of.setdefault(name, set()), dated.setdefault(name, {})
        if nid not in read:
            new = {nid, *node_by_id.in_hand()} - read
            found.update(store.values(name, new))
            read.update(new)
        return found.get(nid)

    def under(names: Collection[str]) -> dict[str, dict[str, Any]]:
        found = {str(n["id"]): n for n in store.under_names(names)}
        node_by_id.read(found)
        return found

    def words_of_row(nid: str) -> list[str]:
        return [str(t["term"]) for t in store.terms_of(OWN_WORDS + nid) if t["confidence"] != "confirmed"]

    def value(row: dict[str, Any], name: str) -> Any:
        """A field as it stands now: a plan that asks for valid decisions must not get replaced ones."""
        if name in STEP_TIMES and "attrs_json" in row:
            return moment(STEP_TIMES[name], str(row.get("id")))
        item = known.get(str(row.get("id")))
        return (not_in_force(item) or item["state"]) if item and name == "state" else fields_of(row).get(name)

    def recorded(row: dict[str, Any], name: str) -> Any:
        """Like `value`, and nothing for a decision whose state nobody recorded."""
        if name in TIMES.values():
            return moment(name, str(row.get("id")))
        found = value(row, name)
        return None if name == "state" and found == NOT_RECORDED else found

    if where and not any(s.op == "Seed" for s in active_plan.steps):
        raise FilterError("a filter works on a search, and this plan has no Seed step")
    if where and not hasattr(store, "matching"):
        raise FilterError("the store of this KB cannot filter")
    if wrong := [s for s in where.sources if s not in src_map]:
        raise FilterError(f"unknown source {', '.join(map(repr, wrong))}; there are: {', '.join(map(in_text, sorted(src_map))) or 'none'}")
    done: list[Filtered] = []

    def held(nid: str) -> Any:
        """The value that rows are sorted by; true and false as the numbers a store makes of them."""
        if page and page.by in TIMES.values():
            return moment(page.by, nid)
        given = attrs_of(node_by_id[nid]).get(page.by) if page and page.by else None
        return int(given) if isinstance(given, bool) else given

    start: tuple[Any, str] | None = None
    if page and page.after:
        if page.after not in node_by_id:
            raise FilterError(f"--after {page.after!r}: there is no such row any more; start again without --after")
        start = held(page.after), page.after

    def in_order(
        items: list[dict[str, Any]], types: list[str] | None = None, allowed: Collection[str] | None = None, apart: Collection[str] = ()
    ) -> list[dict[str, Any]]:
        """What holds first, then what is open, then what was replaced; with the successors the store has.

        A weak row never comes before one that is an answer. A decision that is added counts like the
        row that led to it: a better row may lead to one that is weak by itself. What a search found
        out about a row is never made worse here.
        """
        if not any(n["id"] in known for n in items):
            return items
        given = {n["id"]: n for n in items}
        near, todo = set(), [i for i in given if i in known]  # the decisions that may be added, and what they lead to
        while todo:
            if (one := todo.pop()) not in near:
                near.add(one)
                todo += [i for i in (*known[one]["conflicts_with"], known[one]["replaced_by"]) if i in known]
        node_by_id.read(near)
        there = {i for i in near if i in node_by_id and format_row_key("node", (i,)) not in refuted and i not in apart
                 and (not types or node_by_id[i]["type"] in types) and (allowed is None or i in allowed)}
        out: list[str] = []
        for faint in (False, True):
            group = [i for i in given if (i in weak) is faint and i not in out]
            listed = arranged(group, known, there - set(out))
            for new in listed:
                if new in group:
                    continue
                if not faint:
                    answers.add(new)
                    weak.pop(new, None)
                elif new not in answers:
                    weak.setdefault(new, [])
            out += listed
        left_out.difference_update(out)
        return [given.get(i) or dict(node_by_id[i], score=0.0) for i in out]

    def decision_of(nid: str) -> Standing | None:
        return known.get(nid)

    def is_in_force(nid: str) -> bool:
        """Neither refuted nor resting on evidence that a newer version replaced."""
        key = format_row_key("node", (nid,))
        if key in refuted:
            return False
        for ev in ev_by_key.get(key, []):
            if superseded is not None:
                if (key, int(ev["seq"])) in superseded:
                    return False
                continue
            spec = pack.evidence_kinds.get(ev["kind"])
            name = spec.adapter if spec else ev["kind"]
            adapter, source = evidence_adapters.get(name), src_map.get(ev["source"])
            if adapter is not None and source is not None:
                place, version = Locator(kind=name, data=json.loads(ev["locator_json"])), Anchor(kind=name, data=json.loads(ev["anchor_json"]))
                if adapter.is_current(source, place, version).status == DriftStatus.SUPERSEDED:
                    return False
        return True

    def open_among(ids: Collection[str]) -> list[str]:
        """The open decisions among these ids."""
        return sorted(i for i in ids if is_open(known.get(i)))

    def to_undecided(edge: dict[str, Any]) -> dict[str, Any]:
        ends = open_among({edge["src"], edge["dst"]})
        return dict(edge, undecided=ends) if ends else edge

    row_budget = pack.max_rows
    citations: list[str] = []
    seen_cites: set[str] = set()

    def add_cite(c: str) -> None:
        if c and c not in seen_cites:
            seen_cites.add(c)
            citations.append(c)

    # Nothing is read from a folder that is away, and its facts are said to be unchecked: its age stops no question.
    away = folders_away(fs, sources, kb_dir, lambda table: store.sources_read() if table == "chunk" else ())

    def _check_fresh(src_names: list[str]) -> str | None:
        src_names = [name for name in src_names if name not in away]
        if not src_names:
            return None
        stamp = load_fetch_stamp(fs, kb_dir, clock.now())
        fresh = require_fresh_fetch(sorted(set(src_names)), stamp, clock.now())
        return None if fresh.ok else fresh.message

    # Pre-check freshness if any step is Source or Drift.
    if any(s.op in ("Source", "Drift") for s in active_plan.steps):
        all_src_names = [s["name"] for s in sources]
        if all_src_names:
            err = _check_fresh(all_src_names)
            if err:
                return QueryOutcome(
                    ok=False,
                    exit_code=4,
                    question=active_plan.question,
                    errors=[err],
                )

    def cited_by(rows: Iterable[str]) -> set[tuple[str, str]]:
        """(source, place) of everything that these rows rest on."""
        keys = [format_row_key("node", (i,)) for i in rows]
        ev_by_key.read(keys)
        return {(str(ev["source"]), str(ev["locator_json"])) for key in keys for ev in ev_by_key.get(key, [])}

    def sifted(found: Sequence[dict[str, Any]], asked: _Asked, at_hand: Collection[str] = ()) -> tuple[list[dict[str, Any]], set[str]]:
        """(the passages of `found` that meet the conditions, in their order; the ids of those of which that cannot be told).

        The rest do not meet them. The source is the passage's own. Everything else only a row has: a row that meets all of it
        and is linked to the passage, or, of the rows `at_hand`, cites it. A date a passage has too: where nothing else is
        asked, that of its text judges a passage that no such row holds.
        """
        only = asked.where
        if not only:
            return list(found), set()
        own = [c for c in found if not only.sources or c["source"] in only.sources]
        rows_of = links.rows_of([c["chunk_id"] for c in own])
        node_by_id.read(nid for linked in rows_of.values() for nid in linked if nid in asked.rows)
        cited = cited_by(nid for nid in at_hand if asked.may(nid))
        meet = {c["chunk_id"] for c in own if (c["source"], c["locator_json"]) in cited or any(map(asked.may, rows_of[c["chunk_id"]]))}
        others = [c for c in own if c["chunk_id"] not in meet]
        blank: set[str] = set()
        dated: dict[str, list[str]] = {}  # passage that its date lets through -> the dates that nobody knows of it
        if not only.fits_passages:
            blank = {c["chunk_id"] for c in others}
        else:
            when: dict[Cited, SourceDate] = {}
            for n, c in enumerate(others):
                if only.times and n in (0, AT_FIRST):  # two steps and no more: each asks git again for every file that it touches
                    if len(meet) + len(dated) >= row_budget:
                        break
                    step_of = (chunk_as_cited(one, src_map) for one in (others[:AT_FIRST] if n == 0 else others[AT_FIRST:]))
                    when = date_citations(step_of, pack, src_map, evidence_adapters, clock.now(), {} if drift is None else drift)
                date = when.get((c["chunk_id"], 0))
                yes, unknown = only.by_date(as_text(datetime.fromisoformat(date.at)) if date and date.at and date.meaning != IN_FORCE else None)
                if yes:
                    dated[c["chunk_id"]] = [name.removeprefix("@") for name in unknown]
                elif unknown:
                    blank.add(c["chunk_id"])
        kept = [c if not dated.get(c["chunk_id"]) else {**c, "unknown": dated[c["chunk_id"]]} for c in own if c["chunk_id"] in meet or c["chunk_id"] in dated]
        return kept, blank

    def best_of(terms: list[str], most: int, asked: _Asked, at_hand: Collection[str], of_source: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The best `most` passages for these words that meet the conditions; of those, `most` of all, the ones left out are noted."""
        found = store.search_chunks(terms, limit=-1 if asked.where else most, **of_source)
        meet, blank = sifted(found, asked, at_hand)
        asked.left.update(blank & {c["chunk_id"] for c in found[:most]})
        return meet[:most]

    searches: list[_Asked] = []  # those of them with a filter, one for each entry of `done`
    asked_of: dict[str, _Asked] = {}  # result of a step -> what the search behind it asked
    latest = _Asked(where, (), lambda nid: False)  # for a step behind no search: no row is known to meet anything

    for step in active_plan.steps:
        op = step.op
        args = step.args
        if behind_it := asked_of.get(str(args.get("var") or args.get("a") or "")):
            asked_of[step.out] = behind_it

        if op == "Seed":
            text = str(args.get("text", active_plan.question))
            types = [str(t) for t in args["types"]] if args.get("types") else None
            limit = page.limit if page else min(int(args.get("limit", 10)), row_budget)
            if use_alignment:
                concept_rows.append(store.concepts_in(text))
            words = expand(text, concept_rows[-1], store.term_rules) if use_alignment else Expansion(tokenize_question(text))
            given = args.get("where") or []
            if not isinstance(given, list):
                raise FilterError(f"Seed {step.out!r}: `where` is a list of conditions, such as [\"decided_on >= 2026-12-01\"]")
            only = replace(where, conditions=(*where.conditions, *(parse_condition(str(c), pack, types or where.types, where.calendar) for c in given)))
            allowed: set[str] | None = None
            filters: dict[str, Any] = {}
            free = bool(only) and only.fits_passages  # the filter says something about passages too
            of_passages = Where(sources=only.sources, passages=True)
            if only:
                asked, dated_by = only.said(), only
                if not hasattr(store, "matching"):
                    raise FilterError("the store of this KB cannot filter")
                by_state = [c for c in only.conditions if c.field == "state"]
                # only a question about states is about every decision
                about = (known.every() if isinstance(known, Found) else known) if by_state or only.states or only.in_force else {}
                holds = [i for i, item in about.items() if not not_in_force(item)]
                types_asked = (*(types or ()), *only.types)
                if not only.types:  # what the tools note for themselves is found only by its type
                    only = replace(only, types=tuple(k for k, spec in pack.node_types.items() if spec.writer != "tool-only"))
                states = {i: str(item["state"]) for i, item in about.items()}
                with_state: dict[str, dict[str, Any]] = {}
                if by_state:  # the rows that have a state, and those that could have one
                    may_have = {*about, *store.values("state"), *(store.matching(Where(types=by_state[0].types)) if only.include_unknown else ())}
                    node_by_id.read(may_have)
                    with_state = {i: node_by_id[i] for i in may_have if i in node_by_id}
                filters = {"where": settled(only, with_state, states, holds, recorded)}
                allowed = store.matching(filters["where"])
                missing = {k.removeprefix("@"): n for k, n in store.unknown(filters["where"]).items()}
                if by_state:
                    rest = replace(only, conditions=tuple(c for c in only.conditions if c.field != "state"))
                    left = store.matching(settled(rest, with_state, states, holds, recorded))
                    node_by_id.read(left)
                    missing["state"] = sum(node_by_id[i]["type"] in by_state[0].types and recorded(node_by_id[i], "state") is None for i in left)
                order_said = page.by.removeprefix("@") + " desc" * page.desc if page and page.by else "id" if listing else "rank"
                done.append(Filtered(asked, len(allowed), missing, only.include_unknown, order_said,
                                     short=unread_libraries(store, types_asked, only.sources)))

            def may(nid: str, types: list[str] | None = types, allowed: set[str] | None = allowed) -> bool:
                return (allowed is None or nid in allowed) and nid in node_by_id and (not types or node_by_id[nid]["type"] in types)

            asked_of[step.out] = latest = _Asked(dated_by if only else Where(), allowed or (), may)
            if only:
                searches.append(latest)
            if listing:
                listed = store.list_nodes(filters["where"], page, start)
                more = len(listed) > page.limit
                listed = listed[: page.limit]
                done[-1] = replace(done[-1], next=listed[-1] if more else "")
                if free and not listed:  # no rows, and perhaps text: that is not "nothing"
                    done[-1] = replace(done[-1], texts=any(not only.sources or s["source"] in only.sources for s in store.sources_read()))
                answers.update(listed)
                node_by_id.read(listed)
                env[step.out] = {"kind": "nodes", "items": [dict(node_by_id[nid], score=0.0) for nid in listed], "chunk_hits": []}
                continue
            sorting = {"page": page, "start": start} if page and page.by else {}
            ends: list[str] = []  # where a sorted search stopped at its limit: what comes behind is not known yet

            if allowed is None:
                chunk_hits = store.search_chunks([*words.typed, *words.added], limit=row_budget)
                withheld: list[dict[str, Any]] = []  # passages that match the question and that the filter cannot judge
            else:
                own = store.search_chunks([*words.typed, *words.added], limit=-1, where=of_passages)  # no bound: the only one that fits may rank last
                meet, blank = sifted(own, latest)
                chunk_hits = meet[:row_budget]
                withheld = [c for c in own if c["chunk_id"] in blank]
            named_words += words.named
            searched.append(text)

            # A name in one piece is one word: what holds its parts here and there does not hold it.
            in_one_piece = exact_names(text) if use_alignment and hasattr(store, "holding") else []
            if use_alignment and hasattr(store, "holding"):
                in_one_piece = sorted([*in_one_piece, *asked_numbers(text, in_one_piece)], key=lambda n: n.start)
            joined = together(rest_of(text, in_one_piece)) if use_alignment and hasattr(store, "holding") else []
            two_ways = either_or(text) if use_alignment and hasattr(store, "holding") else []
            lookups = [*(([n.parts], n.in_text) for n in in_one_piece), *((cuts(n.typed), n.in_text) for n in joined), *(([n.parts], n.in_text) for n in two_ways)]
            looked_up = store.holding(lookups) if lookups else []  # all in one go: it reads the path of every passage
            names_held = [one for one, _ in zip(looked_up, in_one_piece)]
            joined_held, two_held = looked_up[len(in_one_piece): len(in_one_piece) + len(joined)], looked_up[len(in_one_piece) + len(joined):]
            has_name: dict[str, dict[str, str]] = {name.typed.lower(): {i: way for i, way in held.items() if not name.is_other(way)} for name, held in zip(in_one_piece, names_held)}
            near = {i: way for name, held in zip(in_one_piece, names_held) for i, way in held.items() if name.is_other(way)}
            numbers_asked.update({n.key: n for n in in_one_piece if n.is_number})
            for typed_name, holds_it in has_name.items():  # an id is in no search index, so `shop.orders` is looked up here
                holds_it.update({nid: typed_name for nid, node in under(keys_of_name(typed_name)).items() if nid not in holds_it and may(nid) and is_called(nid, str(node["label"]), typed_name)})
            exactly.update(*has_name.values())
            near = {i: way for i, way in near.items() if not any(i in held for held in has_name.values())}
            another.update(near)
            in_pieces: dict[str, tuple[str, ...]] = {}  # a Korean word written together -> its parts, when they stand here only one without the other
            if joined:
                as_typed = store.holders([w for n in joined for w in (n.typed, n.typed[:-1])], [])[1]
                for name, side_by_side in zip(joined, joined_held):
                    # The last syllable of a longer one may be an ending that is not known.
                    if any(as_typed.get(w, (0,))[0] for w in {name.typed, name.typed[: max(4, len(name.typed) - 1)]}) or any(joined_to(name, group.words) for group in words.means):
                        continue
                    if side_by_side:
                        in_one_piece, has_name[name.key] = sorted([*in_one_piece, name], key=lambda n: n.start), side_by_side
                        continue
                    pairs = [cut for cut in cuts(name.typed) if len(cut) == 2]
                    has_part = store.holders(sorted({part for pair in pairs for part in pair}), [])[1]
                    if pair := next((pair for pair in pairs if all(has_part.get(part, (0,))[0] for part in pair)), None):
                        in_pieces[name.typed] = pair
            lost = [n for n in in_one_piece if not has_name[n.key] and not any(joined_to(n, group.words) for group in words.means)]
            kept: dict[str, Name] = {n.key: n for n in in_one_piece if n not in lost}
            nowhere += [n.typed for n in lost if n.typed not in nowhere]
            for key in kept:
                if (ways_of := sorted(set(has_name[key].values()))) and key not in {w.lower() for w in ways_of}:
                    spelled[kept[key].typed] = ways_of[:3]
            pairs_as_typed = [(n, set(held)) for n, held in zip(two_ways, two_held) if held]
            if not only or free and not only.times:  # by a path alone, or behind the limit of the search
                there = {c["chunk_id"] for c in chunk_hits}
                named_here = dict.fromkeys(i for of_one in (*(has_name[key] for key in kept), *(ids for _, ids in pairs_as_typed), near) for i in sorted(of_one))
                brought = store.chunks([i for i in named_here if i not in there]) if named_here else []
                chunk_hits += sifted(brought, latest)[0][:row_budget]

            gone = [n for n in lost if n.is_number]  # its parts say nothing: `AB-99` is not asked by `AB`
            heard = rest_of(text, gone)
            subject = words_with(heard, list(kept.values())) if kept else content_words(heard)
            numbers = [key for key, name in kept.items() if key in subject and name.is_number]
            plain = [w for w in subject if w not in kept]
            names, nameless = telling(subject), len(lost) > len(gone) or bool(gone) and not numbers
            if names and names != subject and hasattr(store, "holders"):
                known_names = [w for w in names if w not in kept]
                if any(w in kept for w in names) or any(n for n, _ in store.holders(known_names, [])[1].values()) or any(standing_for(known_names, group.words) for group in words.means):
                    subject, plain = names, known_names
                else:  # the KB knows nothing of what the question names: a row that holds the rest is no answer
                    nameless = True
            if use_alignment and hasattr(store, "holders") and (asks := {w: forms(w) for w in names_in(rest_of(text, in_one_piece))}):
                counts = store.holders(sorted({f for of_one in asks.values() for f in of_one}), [])[1]
                covered = {w for group in words.means for w in standing_for(list(asks), group.words)}
                nowhere += [w for w, of_one in asks.items() if w not in covered and w not in nowhere and (w in in_pieces or not any(counts.get(f, (0,))[0] for f in of_one))]
                only_parts |= {w: list(pair) for w, pair in in_pieces.items() if w in nowhere}
            holding: dict[str, dict[str, float]] = {}  # row or passage -> the words of the question that it holds

            def fit(ids: Collection[str], named: Collection[str] = (), said: bool = False) -> tuple[dict[str, float], dict[str, list[str]]]:
                """Which rows and chunks hold enough of the question, themselves or by the concepts it names, and the weak ones."""
                if not hasattr(store, "holders"):
                    return dict.fromkeys(ids, 1.0), {}
                linked = {c for found in links.passages_of(ids).values() for c in found}
                asked = sorted({*ids, *linked})

                def with_rows(holding: Collection[str]) -> set[str]:
                    return {*holding, *(n for found in links.rows_of(holding).values() for n in found)}

                strong, weak = weigh(ids, named, said, asked, with_rows, whole=True)
                if any(len(w) == 1 for w in subject):
                    # `비` in `배송비` may still be what was meant, so such a row is shown, but as a weak one.
                    loose, faint = weigh(ids, named, said, asked, with_rows, whole=False)
                    weak = {i: words for i, words in {**dict.fromkeys(loose, []), **faint, **weak}.items() if i not in strong}
                    strong = {i: loose.get(i, much) for i, much in strong.items()}  # only the mark changes, not the order
                return strong, weak

            def weigh(
                ids: Collection[str], named: Collection[str], said: bool, asked: list[str], with_rows: Callable[[Collection[str]], set[str]], whole: bool
            ) -> tuple[dict[str, float], dict[str, list[str]]]:
                total, held = store.holders(plain, asked, said, whole)
                ways: dict[str, list[tuple[int, Collection[str]]]] = {w: [(n, with_rows(keys))] for w, (n, keys) in held.items()}
                for key in kept:
                    if key in subject and has_name[key]:
                        typed = {i for i, way in has_name[key].items() if key in way.lower()}  # fewer, so it counts more
                        ways[key] = [(len(of_way), with_rows(of_way & {*asked})) for of_way in (typed, {*has_name[key]}) if of_way]
                for name, here in pairs_as_typed:
                    for word in {*content_words(name.typed)} & {*plain}:
                        ways.setdefault(word, []).append((len(here), with_rows(here & {*asked})))
                for group in words.means:
                    parts = store.holders(sorted({w for phrase in group.phrases for w in phrase}), asked, whole=whole)[1]
                    keys = set(group.nodes)
                    for phrase in group.phrases:
                        keys |= with_rows(set.intersection(*(parts.get(w, (0, set()))[1] for w in phrase)))
                    for word in (*standing_for(plain, group.words), *(key for key, name in kept.items() if key in subject and joined_to(name, group.words))):
                        ways.setdefault(word, []).append((len(keys), keys))
                if said:
                    for nid, phrases in words.said.items():
                        for word in (w for phrase in phrases for w in standing_for(plain, phrase)):
                            ways.setdefault(word, []).append((max(1, held.get(word, (0, ()))[0]), {nid}))  # no rarer than the word is
                if not said:
                    for key, mine in held_words(subject, total, ways).items():
                        holding.setdefault(key, mine)
                strong, weak = judge_each(numbers, subject, total, ways, ids, named, both=not said)
                if nameless and not said:
                    strong, weak = {}, {**{i: list(holding.get(i, ())) for i in strong}, **weak}
                return strong, weak

            def word_scores(terms: list[str]) -> dict[str, float]:
                """Rows found by their own words, or by a chunk that is linked to them."""
                hits = store.search_nodes(terms, types=types, limit=row_budget, **filters, **sorting)
                if sorting and len(hits) == row_budget:
                    ends.append(str(hits[-1]["id"]))
                found = {str(n["id"]): float(n["score"]) for n in hits}
                passages = store.search_chunks(terms, limit=limit, **filters)
                rows_of = links.rows_of([hit["chunk_id"] for hit in passages])
                node_by_id.read(nid for linked in rows_of.values() for nid in linked)
                for hit in passages:
                    for nid in rows_of[hit["chunk_id"]]:
                        if may(nid):
                            found[nid] = max(found.get(nid, 0.0), float(hit["score"]) * 0.8)
                return found

            node_by_id.read(words.nodes)
            named = {nid: weight for nid, weight in words.nodes.items() if may(nid)}
            typed, added = word_scores(words.typed), word_scores(words.added) if words.added else {}
            pairs = letter_pairs(words.typed) if use_alignment else []

            def alike(search: Callable[..., list[dict[str, Any]]]) -> dict[str, float]:
                return {str(n["id"]): float(n["score"]) for n in search(pairs, types=types, limit=row_budget, **filters)} if pairs else {}

            # A search takes the best rows only, and a long row that is called just so may stand behind hundreds of short ones with the same words.
            # Of a longer name that was typed, what could be read is not the thing asked for.
            whole = {name.typed.lower() for name in in_one_piece if not name.cut}
            alone_asked = text.strip(" \t\n?!.,\"'`").lower()
            may_be_called = under({alone_asked}.union(*(keys_of_name(key) for key in (alone_asked, *kept)))) if alone_asked or kept else {}
            called_so = {nid for nid, node in may_be_called.items() if may(nid) and (
                use_alignment and alone_asked in (str(node["label"]).lower(), nid.lower()) or any(is_called(nid, str(node["label"]), key) for key in kept if key in whole))}
            # `order` in a sentence may be the table or just the word: beside the word of its type it is the table, and else such a row is
            # looked at and stands where it fits.
            words_alone = rest_of(text, [name for name in in_one_piece if name.goes_beyond_words])
            everyday = {w.lower() for w in content_words(words_alone)} if use_alignment else set()
            just_so = under(everyday)

            def kind_words(kind: str) -> tuple[str, ...]:
                label = pack.node_types[kind].label_ko if kind in pack.node_types else ""
                return (kind, label, *(TABLE_WORDS if kind == "table" else ()))

            called_so |= {nid for nid, node in just_so.items() if str(node["label"]).lower() in everyday and may(nid) and beside_its_type(
                words_alone, str(node["label"]), kind_words(str(node["type"])))}
            # A table with such a name, which its label does not say alone: only beside the word of its kind, or asked by the word alone.
            tables = {nid: word for word in everyday for nid, node in just_so.items() if node["type"] == "table" and may(nid)
                      and is_called(nid, str(node["label"]), word)
                      and (word == alone_asked or beside_its_type(words_alone, word, kind_words("table")))}
            called_so |= set(tables)
            if len(whole_id := {nid for nid in called_so if nid.lower() == alone_asked}) == 1 and any(sign in alone_asked for sign in "./:#"):
                called_so = whole_id  # who asks for one of several by its full id wants that one
            called |= called_so
            typed.update(dict.fromkeys(called_so, max(typed.values(), default=1.0)))
            for nid in [i for i, node in just_so.items() if may(i) and str(node["label"]).lower() in everyday][:limit]:
                typed.setdefault(nid, min(typed.values(), default=1.0))
            if withheld:  # what a row that was found cites meets the conditions all the same
                cited = cited_by(nid for nid in {*typed, *added, *named, *called_so} if may(nid))
                chunk_hits += [c for c in withheld if (c["source"], c["locator_json"]) in cited]
                withheld = [c for c in withheld if (c["source"], c["locator_json"]) not in cited]
            if (free or not only) and not (types or where.types or sorting):
                # A document is drawn from its passages, and each of them is found by its title too: a row whose own words were found
                # takes no place from them. It has one when it is asked for by its name or type, or when only a keyword leads to it.
                node_by_id.read({*typed, *added})
                as_a_whole = {i for i in {*typed, *added} - called_so if i in node_by_id and node_by_id[i]["type"] == DOCUMENT}
                typed, added, named = ({i: score for i, score in found.items() if i not in as_a_whole} for found in (typed, added, named))
            unjudged = {c["chunk_id"] for c in withheld}
            offered = {*typed, *added, *named, *(c["chunk_id"] for c in chunk_hits)}
            by_added = {c["chunk_id"] for c in store.search_chunks(words.added, limit=limit, **filters)} if words.added else set()
            if free and words.added:
                by_added |= {c["chunk_id"] for c in store.search_chunks(words.added, limit=limit, where=of_passages)} & offered
            strong, faint = fit(offered, {*named, *added, *by_added})
            if far := offered & near.keys():  # what writes a longer name is shown, never as the answer
                strong = {i: much for i, much in strong.items() if i not in far}
                faint = {**faint, **{i: list(holding.get(i, ())) for i in far}}
            keep = {*strong, *faint}
            answering = strong
            halves = None
            if called_so:  # then a row or passage without the name is no answer, whatever else it holds
                node_by_id.read(strong)

                def says_it(i: str) -> bool:
                    """A passage by what it holds; a row by its own words, not by those of a passage that names many rows."""
                    if (node := node_by_id.get(i)) is None:
                        return any(key in kept for key in holding.get(i, ()))
                    own = f"{i}\n{node['label']}\n{node['summary']}".lower()
                    return any(key.lower() in own for key in kept)

                without = {i for i in strong if kept and i not in called_so and i not in named and not says_it(i)}
                firmest = max(strong.values(), default=1.0)
                strong = {**{i: much for i, much in strong.items() if i not in without}, **dict.fromkeys(called_so, firmest)}
                faint = {**{i: held for i, held in faint.items() if i not in called_so}, **{i: list(holding.get(i, ())) for i in without}}
                answering = strong
                keep |= called_so  # an everyday word beside the word of its type may hold too little of the rest
            elif use_alignment and kept and (halves := two_sides(kept, telling(subject), holding, sorted(offered))):
                # Nothing holds the name and the rest together: both are shown, marked, and neither shuts the other out.
                weigh_of = {i: sum(holding[i].values()) for side in halves for i in side}
                answering, strong, faint = {}, weigh_of, {i: list(holding.get(i, ())) for i in {*keep, *weigh_of} if i not in weigh_of}
                keep = {*strong, *faint}
            if unjudged:
                latest.left.update(*fit(unjudged))
            chunk_hits = [c for c in chunk_hits if c["chunk_id"] in keep]
            looks_alike = alike(store.search_nodes)
            node_by_id.read({*typed, *added, *named, *looks_alike})
            confirmed = {nid for nid in {*typed, *added, *named, *looks_alike} if nid in node_by_id and node_by_id[nid]["confidence"] == "confirmed"}
            scored = {nid: score for nid, score in rank(typed, added, named, confirmed, looks_alike).items() if nid in keep}
            if use_alignment:
                most = max(strong.values(), default=0.0) or 1.0
                scored = {nid: score * strong.get(nid, sum(holding.get(nid, {}).values()) if len(subject) >= LONGER else most) / most for nid, score in scored.items()}
            if use_alignment and hasattr(store, "search_said"):
                # Unreviewed words change nothing of the answer; the rows they lead to are kept apart.
                hits = {str(n["id"]): float(n["score"]) for n in store.search_said(words.typed, types=types, limit=row_budget, **filters)}
                whole = {nid: 1.0 for nid in words.said if may(nid)}
                led = fit({*hits, *whole}, said=True)[0]
                for nid, score in rank(hits, {}, whole, alike=alike(store.search_said)).items():
                    if nid in led and nid not in strong and score * led[nid] > leads.get(nid, (0.0, []))[0]:
                        leads[nid] = score * led[nid], said_words(subject, words_of_row(nid)) or words.said.get(nid, [])
            answers.update(answering)
            weak.update(faint)
            if halves:
                weak.update({i: list(holding.get(i, ())) for i in strong})
            for key in answers:  # one search of the plan is enough
                weak.pop(key, None)
            order = sorted((nid for nid in scored if nid in node_by_id), key=lambda nid: (nid in near, nid not in called_so, nid not in strong, -scored[nid], nid))
            for nid in (i for i in order if i in called_so):
                called_as[nid] = next((kept[key].typed for key in kept if is_called(nid, str(node_by_id[nid]["label"]), key)), tables.get(nid) or str(node_by_id[nid]["label"]))
            shown = [nid for nid in order if nid in strong]
            sides = faint if len(subject) < LONGER else {}
            shown += all_sides([nid for nid in order if nid not in strong], sides, max(0, WEAK_ROWS - len(shown)))
            chunk_hits, below = one_for_each_heading(best_first(chunk_hits, strong, {i: sum(mine.values()) for i, mine in holding.items()} if len(subject) >= LONGER else {}))
            same_heading.update(below)
            in_order_all = chunk_hits = spread(chunk_hits, strong, holding, limit, halves[0] if halves else ())
            by_id = {c["chunk_id"]: c for c in chunk_hits}
            firm = [i for i in by_id if i in strong][:limit]
            if len(subject) >= LONGER:  # these are often the right ones in other words
                firm += [i for i in by_id if i not in strong][: limit - len(firm)]
            chunk_hits = sorted((by_id[i] for i in firm or all_sides(list(by_id), sides, WEAK_ROWS)), key=lambda c: c["chunk_id"] in near)
            if shown and (free or not only):  # who filters by what only a row has asks for rows. The text of the first rows is shown; a weak one does not take a passage along that answers
                cited = {(str(ev["source"]), str(ev["locator_json"])) for nid in shown[:5] if nid in strong for ev in ev_by_key.get(format_row_key("node", (nid,)), [])}
                documents = [by_id[i] for i in by_id if evidence_kind(by_id[i]["source"]) != "code"]
                chunk_hits = beside_rows(documents, strong, cited, limit)
            if halves:
                word_places += [{"words": [w for w in subject if (w in kept) == mine], "in": _places(side, by_id, node_by_id, scored)} for mine, side in ((True, halves[0]), (False, halves[1]))]
            elif chunk_hits and not shown and hasattr(store, "holders"):
                word_places += in_different_places(chunk_hits[0], in_order_all, holding)
            for key in keep:
                mine = holding.get(key, {})
                parts.setdefault(key, ([w for w in subject if w in mine], [*(w for w in subject if w not in mine), *(n.typed for n in lost)]))
            seen_here = {i for c in chunk_hits for i in (c["chunk_id"], *same_heading.get(c["chunk_id"], ()))} | {c for found in links.passages_of(shown[:limit]).values() for c in found}
            same_file.update(more_in_file(chunk_hits, in_order_all, strong, seen_here))
            left_out |= offered - set(shown) - seen_here
            if not page:
                called_left_out |= called_so - set(shown[:limit])
            no_place |= {i for i in strong if i in by_id} - seen_here
            others: set[str] = set()  # they have a place on another page
            if page:
                following = ""
                if sorting:
                    marks_of = [i for i in (page.after, *ends) if i]
                    line = page.order({*shown, *marks_of}, held)
                    line = line[line.index(page.after) + 1:] if page.after else line
                    stop = min((line.index(i) + 1 for i in ends), default=len(line))
                    following = line[stop - 1] if ends else ""
                    here = [nid for nid in line[:stop] if nid in shown and nid != page.after]
                else:
                    if page.after and page.after not in shown:
                        raise FilterError(f"--after {page.after!r}: this search did not show that row; start again without --after")
                    here = shown[shown.index(page.after) + 1:] if page.after else shown
                if len(here) > limit:
                    following = here[limit - 1]
                others = set(shown) - set(here[:limit])
                shown = here
                chunk_hits = [] if page.after else chunk_hits
                if done:
                    done[-1] = replace(done[-1], next=following)
            ranked = [dict(node_by_id[nid], score=round(scored[nid], 6)) for nid in shown[:limit]]
            # What is in force comes before what is superseded or refuted.
            in_force: list[dict[str, Any]] = []
            superseded_rows: list[dict[str, Any]] = []
            for n in ranked:
                (in_force if is_in_force(n["id"]) else superseded_rows).append(n)
            best += [str(n["id"]) for n in in_force[:1]]
            if not sorting:
                in_force = in_order(in_force, types, allowed, others)
                taken = {n["id"] for n in in_force}
                ranked = in_force + [n for n in superseded_rows if n["id"] not in taken]
            env[step.out] = {"kind": "nodes", "items": ranked, "chunk_hits": chunk_hits}

        elif op == "Expand":
            var_data = env[str(args["var"])]
            seed_ids = [r["id"] for r in var_data.get("items", []) if "id" in r]
            rel = str(args["rel"]) if args.get("rel") else None
            direction = str(args.get("dir", "both"))
            depth = min(int(args.get("depth", 1)), 2)
            nodes, edges = store.neighbours(seed_ids, rel=rel, direction=direction, depth=depth)
            if faint := {i for i in seed_ids if i in weak}:  # what is only beside weak rows is no better than they are
                sound = [i for i in seed_ids if i not in faint]
                near_by = min(depth, 1) if called.intersection(sound) else depth  # two steps from a named row stands much that it has nothing to do with
                apart = {n["id"] for n in store.neighbours(sound, rel=rel, direction=direction, depth=near_by)[0]} if sound else set()
                weak.update({n["id"]: [] for n in nodes if n["id"] not in apart})
            if written := [i for i in seed_ids if i in exactly and i not in weak] if numbers_asked else []:  # asked by a number: two steps away is another one's
                beside = {*written, *(n["id"] for n in store.neighbours(written, rel=rel, direction=direction, depth=min(depth, 1))[0])}
                weak.update({n["id"]: [] for n in nodes if n["id"] not in beside})
            if first := called.intersection(seed_ids):  # its own relations are not cut off by those of other rows
                edges.sort(key=lambda e: not first & {e["src"], e["dst"]})
                near = {i for e in edges if first & {e["src"], e["dst"]} for i in (e["src"], e["dst"])}
                nodes.sort(key=lambda n: (n["id"] not in first, n["id"] not in near))
            edges_left_out += max(0, len(edges) - row_budget)
            edges_of_others += max(0, len(edges) - max(row_budget, sum(1 for e in edges if first & {e["src"], e["dst"]})))
            out_graph: dict[str, Any] = {
                "kind": "graph",
                "items": in_order(nodes[:row_budget]),
                "edges": edges[:row_budget],
            }
            out_graph["chunk_hits"] = [ch for ch in var_data.get("chunk_hits", []) if not seed_ids or ch.get("beside")]
            env[step.out] = out_graph

        elif op == "Path":
            a_ref = str(args["a"])
            b_ref = str(args["b"])
            if a_ref in env:
                a_ids = [r["id"] for r in env[a_ref].get("items", []) if "id" in r]
            else:
                a_ids = [a_ref] if a_ref in node_by_id else []
            if b_ref in env:
                b_ids = {r["id"] for r in env[b_ref].get("items", []) if "id" in r}
            else:
                b_ids = {b_ref} if b_ref in node_by_id else set()
            max_hops = min(int(args.get("max", 4)), 4)
            path_edges = _path_between(store, a_ids, b_ids, max_hops, refuted)
            env[step.out] = {"kind": "edges", "items": path_edges[:row_budget]}

        elif op == "Chunks":
            var_data = env[str(args["var"])]
            asked_here = asked_of.get(str(args["var"]), latest)
            # A row of the source asked for is linked to every passage that names it, also to those of other sources.
            of_source: dict[str, Any] = {"where": Where(sources=where.sources, passages=True)} if where.sources else {}
            collected: dict[str, dict[str, Any]] = {ch["chunk_id"]: ch for ch in var_data.get("chunk_hits", []) if ch.get("beside")}
            at_hand = [str(item["id"]) for item in var_data.get("items", []) if item.get("id")]
            passages_of = links.passages_of(at_hand)
            chunk_by_id.read(cid for found in passages_of.values() for cid in found)
            linked: dict[str, dict[str, Any]] = {}
            for nid in at_hand:
                for cid in passages_of[nid]:
                    linked_by.setdefault(cid, set()).add(nid)
                    if (ch := chunk_by_id.get(cid)) is not None:
                        linked[cid] = ch
            meet, blank = sifted(list(linked.values()), asked_here, at_hand)
            asked_here.left.update(blank)
            for ch in meet:
                collected.setdefault(ch["chunk_id"], ch)
            if not collected:
                labels = [str(r.get("label", "")) for r in var_data.get("items", []) if r.get("label")]
                if labels:
                    for ch in best_of(labels, 10, asked_here, at_hand, of_source):
                        collected.setdefault(ch["chunk_id"], ch)
            # Also include direct chunk hits from Seed when present.
            for ch in var_data.get("chunk_hits", []):
                collected.setdefault(ch["chunk_id"], ch)
            # Docs-only fallback: when there are no node seeds or linked chunks,
            # search chunks directly using the plan question.
            if not collected and active_plan.question.strip() and active_plan.question not in searched:
                q_terms, _ = expand_terms(
                    active_plan.question, store.concepts_in(active_plan.question), store.term_rules, use_alignment=use_alignment
                )
                q_limit = min(int(args.get("limit", 10)), row_budget)
                for ch in best_of(q_terms, q_limit, asked_here, at_hand, of_source):
                    collected.setdefault(ch["chunk_id"], ch)
            env[step.out] = {
                "kind": "chunks",
                "items": list(collected.values())[:row_budget],
            }

        elif op in ("Filter", "Sort", "Count"):
            var_data = env[str(argument(op, step.out, args, "var"))]
            items = var_data.get("items", [])
            named_step = f"{op} {step.out!r}"
            field_name = str(args.get("by") or "") if op == "Count" else str(argument(op, step.out, args, "field"))
            of_time = field_name in STEP_TIMES and any("attrs_json" in r for r in items)
            if field_name and known_fields and not of_time:
                check_field(named_step, items, field_name, value, pack)
            if op == "Filter":
                cmp_op, target = str(argument(op, step.out, args, "op")), argument(op, step.out, args, "value")
                fits = in_time(named_step, where.calendar, field_name, cmp_op, target) if of_time else None
                items = [r for r in items if (fits(value(r, field_name)) if fits else matches(named_step, r, field_name, value(r, field_name), cmp_op, target, declared_for(r, field_name, pack)))]
                env[step.out] = {"kind": var_data.get("kind", "items"), "items": items[:row_budget]}
            elif op == "Sort":
                items = in_order_of(named_step, items, field_name, value, bool(args.get("desc", False)))
                env[step.out] = {"kind": var_data.get("kind", "items"), "items": items[:row_budget]}
            elif field_name:
                counts: dict[str, int] = defaultdict(int)
                for r in items:
                    counts[str(value(r, field_name))] += 1
                env[step.out] = {"kind": "counts", "items": [{"group": k, "count": v} for k, v in sorted(counts.items())]}
            else:
                env[step.out] = {"kind": "counts", "items": [{"count": len(items)}]}

        elif op == "Source":
            var_data = env[str(args["var"])]
            limit = min(int(args.get("context", 5)), row_budget)
            snippets: list[dict[str, Any]] = []
            ev_by_key.read_for([dict(var_data, items=var_data.get("items", [])[:limit], edges=())])
            for item in var_data.get("items", [])[:limit]:
                if "id" in item:
                    rk = format_row_key("node", (item["id"],))
                    evs = ev_by_key.get(rk, [])
                    for ev in evs[:limit]:
                        kind_spec = pack.evidence_kinds.get(ev["kind"])
                        ad_name = kind_spec.adapter if kind_spec else ev["kind"]
                        ad = evidence_adapters.get(ad_name)
                        src = src_map.get(ev["source"])
                        if ad is None or src is None:
                            continue
                        loc = Locator(kind=ad_name, data=json.loads(ev["locator_json"]))
                        anc = Anchor(kind=ad_name, data=json.loads(ev["anchor_json"]))
                        cite_text = ""
                        read_error = ""
                        cache_key = f"{src.name}|{ad_name}|{anc.anchor_id()}|{anc.data.get('blob_sha', '')}|{loc.key()}"
                        pol = ad.cache_policy(src, loc)
                        loc_path = str(
                            loc.data.get("path")
                            or loc.data.get("doc_id")
                            or loc.data.get("file")
                            or loc.data.get("url")
                            or ""
                        )
                        if cache is not None and pol.allowed:
                            cached = cache.get(cache_key, loc_path)
                            if cached is not None:
                                cite_text = cached
                        if not cite_text:
                            try:
                                full_text, cite_text = ad.read_full(src, loc, anc)
                                # What the original does not say any more is shown, but not kept: it may have been a password.
                                if cache is not None and pol.allowed and ad.is_current(src, loc, anc).status == DriftStatus.SAME:
                                    cache.put(
                                        cache_key,
                                        loc_path,
                                        cite_text,
                                        {
                                            "source": src.name,
                                            "kind": ad_name,
                                            "anchor_json": anc.to_json(),
                                            "locator_path": loc_path,
                                        },
                                        full_text=full_text,
                                    )
                            except Exception as exc:  # noqa: BLE001
                                read_error = str(exc)
                                cite_text = ""
                        _, cite = _format_evidence_entry(ev, pack, src_map, evidence_adapters, superseded)
                        add_cite(cite)
                        snippets.append(
                            {
                                "id": item["id"],
                                "row_key": rk,
                                "seq": int(ev["seq"]),
                                "label": item.get("label", ""),
                                "confidence": item.get("confidence", "heuristic"),
                                "citation": cite,
                                "text": cite_text,
                                "read_error": read_error,
                            }
                        )
            # Passages: beside rows those that answer too, without any row all that were found.
            passages = [ch for ch in var_data.get("chunk_hits", []) if ch.get("beside")]
            if not snippets:
                passages = ([it for it in var_data.get("items", []) if "chunk_id" in it] or list(var_data.get("chunk_hits", [])))[:limit]
            if passages:
                for ch in passages:
                    src_name = str(ch.get("source", ""))
                    src = src_map.get(src_name)
                    cite = str(ch["chunk_id"])
                    if src is not None:
                        kind_spec = pack.evidence_kinds.get(src.kind)
                        ad_name = kind_spec.adapter if kind_spec else src.kind
                        ad = evidence_adapters.get(ad_name)
                        if ad is not None:
                            loc = Locator(kind=ad_name, data=json.loads(ch["locator_json"]))
                            anc = Anchor(kind=ad_name, data=json.loads(ch["anchor_json"]))
                            cite = ad.format(loc, anc)
                    add_cite(cite)
                    snippets.append(
                        {
                            "id": ch["chunk_id"],
                            "label": src_name,
                            "confidence": "heuristic",
                            "citation": cite,
                            "text": str(ch.get("text", "")),
                        }
                    )
            env[step.out] = {"kind": "sources", "items": snippets}

        elif op == "Drift":
            var_data = env[str(args["var"])]
            drifts: list[dict[str, Any]] = []
            ev_by_key.read_for([dict(var_data, edges=())])
            for item in var_data.get("items", []):
                if "id" not in item:
                    continue
                rk = format_row_key("node", (item["id"],))
                for ev in ev_by_key.get(rk, []):
                    kind_spec = pack.evidence_kinds.get(ev["kind"])
                    ad_name = kind_spec.adapter if kind_spec else ev["kind"]
                    ad = evidence_adapters.get(ad_name)
                    src = src_map.get(ev["source"])
                    if ad is None or src is None:
                        continue
                    loc = Locator(kind=ad_name, data=json.loads(ev["locator_json"]))
                    anc = Anchor(kind=ad_name, data=json.loads(ev["anchor_json"]))
                    d = ad.is_current(src, loc, anc)
                    cite = ad.format(loc, anc)
                    new_cite = (
                        ad.format(d.new_locator or loc, d.new_anchor)
                        if d.new_anchor is not None
                        else ""
                    )
                    drifts.append(
                        {
                            "row_key": rk,
                            "citation": cite,
                            "status": d.status.value,
                            "detail": d.detail,
                            "new_anchor": new_cite,
                        }
                    )
            env[step.out] = {"kind": "drifts", "items": drifts}

        elif op == "Output":
            out_vars = [str(v) for v in args.get("vars", [])]
            bundle = {v: env[v] for v in out_vars if v in env}
            env[step.out] = {"kind": "bundle", "bundle": bundle}

    def found_how(key: str) -> dict[str, Any]:
        """Which words of the question a row holds and which not, and how many more its heading alone brought."""
        out: dict[str, Any] = {"same_heading": len(same_heading[key])} if key in same_heading else {}
        out |= {"same_file": same_file[key]} if key in same_file else {}
        holds, lacks = parts.get(key, ([], []))
        return {**out, "holds": holds, "lacks": lacks} if holds and lacks else out

    for data in env.values():
        if data.get("kind") in ("nodes", "graph"):
            data["items"] = [
                dict(n, found_by=[], weak=n["id"] in weak, decision=decision_of(n["id"]), unknown=[
                    c.field.removeprefix("@") for c in where.conditions if where.include_unknown and n["type"] in c.types and recorded(n, c.field) is None], **found_how(n["id"]))
                for n in data["items"]
            ]
            if "edges" in data:
                data["edges"] = [to_undecided(e) for e in data["edges"]]
        elif data.get("kind") == "edges":
            data["items"] = [to_undecided(e) for e in data["items"]]
        elif data.get("kind") == "chunks":
            data["items"] = [dict(c, **found_how(c["chunk_id"]), weak=c["chunk_id"] in weak or not c.get("beside") and bool(by := linked_by.get(c["chunk_id"])) and by <= weak.keys(),
                                  undecided=open_among(linked_by.get(c["chunk_id"], set()))) for c in data["items"]]
        elif data.get("kind") == "sources":
            data["items"] = [dict(s, **found_how(s["id"]), weak=s["id"] in weak, decision=decision_of(s["id"]),
                                  undecided=open_among(linked_by.get(s["id"], set()))) for s in data["items"]]

    for data in env.values():
        if data.get("kind") in ("nodes", "graph", "chunks", "sources"):
            for item in data["items"]:
                key, text = str(item.get("chunk_id") or item.get("id")), str(item.get("text") or item.get("label") or "")
                if key not in exactly and (other := another.get(key) or next(filter(None, (n.other_number(text) for n in numbers_asked.values())), "")):
                    item.update(weak=True, another=other)

    # Collect citations from primary node/chunk results as well.
    ev_by_key.read_for(env.values())
    for vdata in env.values():
        if vdata.get("kind") in ("nodes", "graph"):
            for item in vdata.get("items", []):
                if "id" in item:
                    rk = format_row_key("node", (item["id"],))
                    for ev in ev_by_key.get(rk, []):
                        _, cite = _format_evidence_entry(ev, pack, src_map, evidence_adapters, superseded)
                        add_cite(cite)
        elif vdata.get("kind") == "chunks":
            for ch in vdata.get("items", []):
                src_name = ch["source"]
                src = src_map.get(src_name)
                if src is None:
                    continue
                kind_spec = pack.evidence_kinds.get(src.kind)
                ad_name = kind_spec.adapter if kind_spec else src.kind
                ad = evidence_adapters.get(ad_name)
                if ad is None:
                    continue
                loc = Locator(kind=ad_name, data=json.loads(ch["locator_json"]))
                anc = Anchor(kind=ad_name, data=json.loads(ch["anchor_json"]))
                cite = ad.format(loc, anc)
                if superseded is not None:
                    if new_cite := superseded.get((str(ch["chunk_id"]), 0)):
                        cite = f"{cite} [superseded -> {new_cite}]"
                else:
                    drift = ad.is_current(src, loc, anc)
                    if drift.status == DriftStatus.SUPERSEDED and drift.new_anchor is not None:
                        cite = f"{cite} [superseded -> {ad.format(loc, drift.new_anchor)}]"
                add_cite(cite)

    # A passage that a later step shows was not left out.
    shown_passages = {c["chunk_id"] for data in env.values() for c in (*data.get("chunk_hits", ()), *data.get("items", ())) if "chunk_id" in c}
    done = [replace(one, passages=len(asked.left - shown_passages)) for one, asked in zip(done, searches)]

    # Render human-readable evidence output.
    lines: list[str] = [f"Q: {active_plan.question}"]
    for one in done:
        lines.append(f"filter: {in_text(one.said)} (rows matched: {one.matched})")
        lines += [f"  {n} row(s) have no {name}: {'listed too, marked' if one.unknown_shown else 'left out, --include-unknown lists them'}" for name, n in one.unknown.items() if n]
        if one.passages:
            lines.append(f"  {one.passages} passage(s) of the originals {'have no date that is known' if listing else 'match the question and cannot be judged by this filter: left out, ask without it to see them'}")
        if one.texts:
            lines.append("  the originals have passages too, which are judged by the filter only with words: ask with words to see them")
        if one.short:
            lines.append(f"  may be short: no reader knows {', '.join(one.short[:3])}{f' and {len(one.short) - 3} more' if len(one.short) > 3 else ''}")
        if one.next:
            lines.append(f"  next: {option_in_text('--after', one.next, NEXT_IN_JSON)}")
    seeds = [env[s.out] for s in active_plan.steps if s.op == "Seed"]
    result, near = FOUND, []
    empty = seeds and not any(d["items"] or d["chunk_hits"] for d in seeds)
    if empty and any(one.passages or one.texts for one in done):  # not "nothing": what matches was not judged
        result = WEAK
        lines.append("RESULT weak: no row matches the filter, but there are passages of the originals, see above")
    elif empty:
        result, near = NOTHING, mask_tree(nearest(" ".join(searched), store.sharing))
        lines.append("RESULT nothing: no recorded row or passage holds enough of this question" if not done else "RESULT nothing: no row that the filter leaves holds enough of this question" if not listing else "RESULT nothing: no row matches the filter")
        if not listing:
            lines.append(f"  known words that look alike: {', '.join(map(in_text, near))}; ask again with one of them" if near
                         else "  no known word looks alike")
    elif seeds and not any(key not in weak for d in seeds for key in (*(n["id"] for n in d["items"]), *(c["chunk_id"] for c in d["chunk_hits"]))):
        result = WEAK
        lines.append("RESULT weak: no row holds enough of this question; these hold only a part of it and may be about something else")
    elif any(is_open(known.get(one)) and one not in weak for one in best):
        result = UNDECIDED
        lines.append("RESULT undecided: this is recorded, and what it asks is not decided yet")
    if word_places:
        where_each = (f"{in_text(', '.join(one['words']))} in {in_text(', '.join(one['in']))}" for one in word_places)
        lines.append("no place holds all of it: " + "; ".join(where_each))
    lines += [f"{in_text(name)} is written {in_text(', '.join(found))} here" for name, found in spelled.items()]
    if no_place:
        lines.append(f"left out: {len(no_place)} more match(es) for which there was no place; --limit shows more")
    if called_left_out:
        lines.append(f"left out: {len(called_left_out)} more row(s) of the very name asked for; --limit shows more")
    direct = store.neighbours(list(called_as))[1] if called_as and plan is None else []  # `relations_uc` lists them all
    if direct and edges_of_others:
        lines.append(f"left out: {edges_of_others} more relation(s) of other rows")
    elif edges_left_out and not direct:
        lines.append(f"left out: {edges_left_out} more relation(s)")
    if too_little := len(left_out - no_place):
        lines.append(f"left out: {too_little} weaker match(es) that hold too little of the question")
    widened = _widened(named_words, concept_rows)
    if nowhere:
        parts_of = {w: f" (only in parts: {', '.join(found)})" for w, found in only_parts.items()}
        lines.append(f"not in this knowledge base: {', '.join(w + parts_of.get(w, '') for w in nowhere)}")
    lines.extend(f"searched {in_text(w)}" for w in widened)
    def mark_of(key: str) -> str | None:
        """What stands beside a row: how its decision stands, then what is wrong with its evidence or review."""
        said = "" if item_labels is None else item_labels.get(key, "")
        table, _, one = key.partition(":")
        return (describe_decision(known.get(one)) if table == "node" else "") + said or None

    marks = Made(mark_of)
    last_var = active_plan.steps[-1].out
    last_data = env.get(last_var, {})
    bundle = last_data.get("bundle", {last_var: last_data})
    bundle = graded(mask_tree(bundle), refuted, by_person, addresses, ev_by_key)
    # Behind the answer, which is complete by now: where unreviewed everyday words lead. A plan that filters asked for other rows.
    shown_ids = {n["id"] for d in seeds for n in d["items"]}
    behind = [] if any(s.op == "Filter" for s in active_plan.steps) else sorted(
        (nid for nid in leads if nid in node_by_id and nid not in shown_ids and format_row_key("node", (nid,)) not in refuted),
        key=lambda nid: (not is_in_force(nid) or place(known.get(nid)) > 1, -leads[nid][0], nid),
    )
    in_answer = {n["id"] for d in bundle.values() if d.get("kind") in ("nodes", "graph") for n in d["items"]}  # there beside another row
    led_rows = graded(mask_tree({"leads": {"kind": "nodes", "items": [
        dict(node_by_id[nid], found_by=leads[nid][1], weak=False, decision=decision_of(nid), in_answer=nid in in_answer) for nid in behind[:LEADS]
    ]}}), refuted, by_person, addresses, ev_by_key)["leads"]["items"]
    listed_nodes = [n for v in (*bundle.values(), {"kind": "nodes", "items": led_rows}) if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])]
    listed_edges = [e for v in bundle.values() for e in (v.get("items", []) if v.get("kind") == "edges" else v.get("edges", []))]
    may_be_several = [*called_as, *(str(n["id"]) for n in listed_nodes), *(str(e["dst"]) for e in (*listed_edges, *direct))]
    ev_by_key.read(format_row_key("node", (i,)) for i in may_be_several)
    several, several_unread = names_with_several(
        may_be_several,
        node_by_id, pack, src_map, evidence_adapters, ev_by_key)
    for item, end in (*((n, "id") for n in listed_nodes), *((e, "dst") for e in listed_edges)):
        if item[end] in several:
            item[SEVERAL] = several[item[end]]
    if several_unread:
        lines.append(f"not checked in {several_unread} file(s): whether a name has several definitions there; no parser (extra `map`), or the file is too large or too deeply nested")
    dates: dict[Cited, SourceDate] = {}
    stated: dict[Cited, str] = {}
    written: dict[str, RecordDate] = {}
    if with_dates:
        shown: list[Mapping[str, Any]] = []
        dated = [*bundle.values(), {"kind": "nodes", "items": led_rows}]
        for vdata in dated:
            items = vdata.get("items", [])
            if vdata.get("kind") in ("nodes", "graph"):
                shown += [ev for n in items[:20] for ev in ev_by_key.get(format_row_key("node", (n["id"],)), [])]
            elif vdata.get("kind") == "sources":
                shown += [ev for s in items if s.get("row_key") for ev in ev_by_key.get(s["row_key"], []) if ev["seq"] == s["seq"]]
                shown += [chunk_as_cited(chunk_by_id[s["id"]], src_map) for s in items if s["id"] in chunk_by_id]
            elif vdata.get("kind") == "chunks":
                shown += [chunk_as_cited(ch, src_map) for ch in items[:10]]
        stated = stated_links(shown, store.passages_in(documents_of(shown)), {} if drift is None else drift)
        dates = date_citations(shown, pack, src_map, evidence_adapters, clock.now(), {} if drift is None else drift)
        listed = [format_row_key("node", (n["id"],)) for v in dated if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])[:20]]
        written = dates_of(listed, clock.now()) if dates_of else codec.record_dates(dump_dir, listed, clock.now())

    def written_at(key: str) -> str:
        return f"; {describe_record(written[key])}" if key in written else ""

    def when(key: str, seq: int) -> str:
        return f" · {describe(dates[key, seq], clock.now())}" if (key, seq) in dates else ""

    said: set[str] = set()

    names = repository_names(sources)

    def origin_of(source: str, anchor_json: str) -> str | None:
        """Where a piece of code was read from; None for what is no code."""
        kind = src_map[source].kind if source in src_map else ""
        spec = pack.evidence_kinds.get(kind)
        return mask_values(read_from(source, json.loads(anchor_json), names)) if (spec.adapter if spec else kind) == "code" else None

    def origin_of_excerpt(s: Mapping[str, Any]) -> str | None:
        if s["id"] in chunk_by_id:
            return origin_of(chunk_by_id[s["id"]]["source"], chunk_by_id[s["id"]]["anchor_json"])
        return next((origin_of(ev["source"], ev["anchor_json"]) for ev in ev_by_key.get(s.get("row_key"), []) if ev["seq"] == s["seq"]), None)

    printed: list[str | None] = []  # of each piece of evidence below
    for vdata in (*bundle.values(), {"kind": "nodes", "items": led_rows}):
        kind, items = vdata.get("kind"), vdata.get("items", [])
        if kind in ("nodes", "graph"):
            printed += [origin_of(ev["source"], ev["anchor_json"]) for n in items[:20] for ev in ev_by_key.get(format_row_key("node", (n["id"],)), [])]
        elif kind == "chunks":
            printed += [origin_of(ch["source"], ch["anchor_json"]) for ch in items[:10]]
        elif kind == "sources":
            printed += map(origin_of_excerpt, items)
    origins = set(printed) - {None}
    everywhere = origins.pop() if len(origins) == 1 else ""  # then it is said once
    if everywhere:
        lines.append(f"code read from {in_text(everywhere)}")

    def at_origin(origin: str | None, cite: str) -> str:
        return cite if everywhere or not origin else f"{origin} {cite}"

    def node_line(n: dict[str, Any]) -> str:
        rk = format_row_key("node", (n["id"],))
        cites = [at_origin(origin_of(ev["source"], ev["anchor_json"]), _format_evidence_entry(ev, pack, src_map, evidence_adapters, superseded)[1]) + when(rk, int(ev["seq"])) for ev in ev_by_key.get(rk, [])]
        return f"  - {grade_badge(n)} {in_text(n['id'])} ({in_text(n['type'])}): {in_text(n['label'])} — {', '.join(map(in_text, cites)) or '미확인'}{written_at(rk)}{inert(_marks(n, said) + marks.get(rk, ''))}"

    body_at = len(lines)
    for vname, vdata in bundle.items():
        kind = vdata.get("kind")
        items = vdata.get("items", [])
        if direct and kind == "graph":
            lines.append(f"[{vname}] {len(items)} node(s) in all: those related to what was named are listed above")
        elif kind in ("nodes", "graph"):
            lines.append(f"[{vname}] {len(items)} node(s)")
            # What holds, what is open, what is no longer in force: among the answers and among the weak rows each.
            parts: dict[tuple[bool, int], list[dict[str, Any]]] = defaultdict(list)
            for n in items[:20]:
                parts[bool(n.get("weak")), place(known.get(n["id"]))].append(n)
            under_open = apart_from_name = False
            for (faint, stands), group in sorted(parts.items(), key=lambda part: part[0]):
                if faint and direct and not apart_from_name:
                    lines.append("  these only share words with the question:")
                    apart_from_name = True
                if stands == 1:
                    lines.append(f"  not decided yet: {len(group)}, no basis for a statement of fact")
                elif under_open:  # so that nobody reads these as open
                    lines.append(f"  {'no longer in force' if stands > 1 else 'decided or no decision, but only a part of the question'}: {len(group)}")
                under_open = stands == 1
                lines += [node_line(n) for n in group]
        elif kind == "sources":
            lines.append(f"[{vname}] {len(items)} source excerpt(s)")
            for s in items:
                key = s.get("row_key") or s["id"]
                lines.append(f"  - {grade_badge(s)} {in_text(at_origin(origin_of_excerpt(s), s['citation']))}{when(key, s.get('seq', 0))} ({in_text(s['label'])}){inert(_marks(s, said) + marks.get(key, ''))}")
                if s.get("read_error"):
                    lines.append(f"      <read error: {in_text(s['read_error'])}>")
                else:
                    lines.extend(quotation(str(s["text"]), 4, "      "))
        elif kind == "chunks":
            lines.append(f"[{vname}] {len(items)} chunk(s){', text of the sources and no reviewed rows' if any(c.get('beside') for c in items) else ''}")
            for ch in items[:10]:
                src = src_map.get(ch["source"])
                cite = ch["chunk_id"]
                if src is not None:
                    kind_spec = pack.evidence_kinds.get(src.kind)
                    ad_name = kind_spec.adapter if kind_spec else src.kind
                    ad = evidence_adapters.get(ad_name)
                    if ad is not None:
                        loc = Locator(kind=ad_name, data=json.loads(ch["locator_json"]))
                        anc = Anchor(kind=ad_name, data=json.loads(ch["anchor_json"]))
                        cite = ad.format(loc, anc)
                first_line = str(ch["text"]).splitlines()[0] if ch["text"] else ""
                lines.append(f"  - {in_text(at_origin(origin_of(ch['source'], ch['anchor_json']), cite))}{when(ch['chunk_id'], 0)}{inert(marks.get(ch['chunk_id'], '') + _marks(ch, said))}: {in_text(first_line[:100])}")
        elif kind == "drifts":
            lines.append(f"[{vname}] {len(items)} drift check(s)")
            for d in items:
                extra = f" -> {in_text(d['new_anchor'])}" if d["new_anchor"] else ""
                lines.append(f"  - {d['status']} {in_text(d['citation'])}{extra} ({in_text(d['detail'])})")
        elif kind == "edges":
            lines.append(f"[{vname}] {len(items)} path edge(s)")
            for e in items:
                mark = marks.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}", "")
                lines.append(f"  - {in_text(e['src'])} --{in_text(e['rel'])}--> {in_text(e['dst'])}{f' [{e[SEVERAL]}]' if e.get(SEVERAL) else ''} {grade_badge(e)}{inert(address_note(e) + stands_beside(e, known) + mark + _marks(e))}")
        elif kind == "counts":
            lines.append(f"[{vname}] counts: {in_text(items)}")

    if led_rows:
        lines.append(f"[leads] {len(led_rows)} of {len(behind)} row(s) that only unreviewed everyday words lead to; no part of the answer unless marked, check what they are about")
        lines.extend(node_line(n) for n in led_rows)
    for url in dict.fromkeys(stated.values()):
        lines.append(f"link given in the document, not checked: {url} (for {', '.join(map(in_text, dict.fromkeys(key for (key, _), of_one in stated.items() if of_one == url)))})")
    if any(d.meaning == CHANGED and d.at for d in dates.values()):
        lines.append("dates: the last commit that changed the cited lines in this repository; copied code may be older")

    return QueryOutcome(
        ok=True,
        exit_code=0,
        question=active_plan.question,
        citations=citations,
        bundle=bundle,
        errors=[],
        rendered_text="\n".join(" ".join(line.splitlines()) for line in lines),  # a name with a line end forges no line
        result=result,
        missing=nowhere,
        widened=widened,
        near=near,
        left_out=len(left_out),
        no_place=len(no_place),
        called_left_out=len(called_left_out),
        edges_left_out=edges_left_out,
        called=called_as,
        several=several,
        body_at=body_at,
        stands=word_places,
        spelled=spelled,
        only_parts=only_parts,
        leads=led_rows,
        leads_left_out=len(behind) - len(led_rows),
        several_unread=several_unread,
        filtered=done,
    )
