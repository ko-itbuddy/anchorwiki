"""`query.py --quick`: the places that the words of a question lead to, with the words that the word tables of the wiki add,
and after them the passages of documents that hold these words.

Every read goes through an index, no model takes part, and no calculated groups are needed. With `--global` beside it the
places of the wide search (`wide_uc`) stand in the same list; that search has answered by then and knows nothing of this.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.findings import read_ahead
from gungye_wiki.application.running_uc import NOTHING_BESIDE, SaidBeside
from gungye_wiki.application.view_uc import CheckedView
from gungye_wiki.application.wide_uc import Wide, search_wide, wide_text
from gungye_wiki.domain.alignment import content_words, expand, rank, tokenize_question
from gungye_wiki.domain.filters import FilterError, Where
from gungye_wiki.domain.grouping import GROUPS
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.node_id import KIND_PREFIX
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.passages import document_of, one_for_each_heading, place_of
from gungye_wiki.domain.peer_items import BOOKKEEPING
from gungye_wiki.domain.redaction import mask_tree, mask_values
from gungye_wiki.domain.signs import without_line
from gungye_wiki.domain.themes import Place, file_of
from gungye_wiki.domain.told import in_text, inert
from gungye_wiki.ports.protocols import KnowledgeStore

MOST_ROWS = 100  # looked up for the words of the question, for the added words, and of the rows the tables name
MOST_WORDS = 30  # in the printed full-text expression
LONG_ENOUGH = 3  # letters of a Latin word that may go on: `is*` would find too much
PASSAGES_BESIDE = 3  # shown after places
PASSAGES_ALONE = 5  # shown when no place was found
ROWS_OF_A_PLACE = 3  # shown for each
_LINE = 120  # letters shown of the line of a passage
_MODULE = KIND_PREFIX["module"] + "."
_ENDINGS = (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("ing", ""), ("ing", "e"))


@dataclass(frozen=True)
class Quick:
    places: tuple[tuple[str, tuple[str, ...]], ...]  # file, or a row that stands in none -> its rows, best first
    rows: Mapping[str, Mapping[str, Any]]
    status: Mapping[str, str]  # of rows whose original has changed
    added: tuple[str, ...]  # by the word tables
    match: str  # all words as a full-text expression
    passages: tuple[Mapping[str, Any], ...] = ()  # best first; `status` has theirs too
    words: tuple[str, ...] = ()  # typed and added


def _with_plain_forms(words: Sequence[str], known: Callable[[Collection[str]], Mapping[str, bool]]) -> list[str]:
    """`refunds` finds `refund` too. `known`: those words that the wiki has, and whether each names a concept.

    A form that it has not is left out. So is one that names no concept when the wiki has the word as it was typed:
    `news` is no `new`."""
    forms = {
        word: [word[: -len(end)] + instead for end, instead in _ENDINGS if word.endswith(end) and len(word) - len(end) >= LONG_ENOUGH]
        for word in words if not (word.isascii() and len(word) == 1)}
    there = known({word for typed, some in forms.items() if some for word in (typed, *some)})
    return list(dict.fromkeys([*forms, *(form for typed, some in forms.items() for form in some if form in there and (there[form] or typed not in there))]))


def _file(place: str) -> str:
    """The row of a whole module stands with the rows of its file."""
    return place.removeprefix(_MODULE) if "/" in place else place


def marked_words(added: Sequence[str], said: Rows) -> tuple[str, ...]:
    """The added words; one that stands only in rows that an agent wrote and nobody reviewed says so."""
    agents = {str(t["term"]).lower() for t in said.table("term") if t["origin"] == "agent" and t["confidence"] != "confirmed"}
    agents -= {str(t["term"]).lower() for t in said.table("term") if t["origin"] != "agent" or t["confidence"] == "confirmed"}
    return tuple(f"{w} (not reviewed)" if w in agents else w for w in added)


def search_words(
    view: CheckedView, pack: Pack, question: str, words: Sequence[str], match_expr: Callable[..., str], *, include_stale: bool,
    where: Where = Where(),
) -> Quick:
    """`words`: more words of the subject. `match_expr` makes the full-text expression of the store."""
    if where.impossible:
        return Quick((), {}, {}, (), "", (), ())
    store = view.full if include_stale else view.current
    typed = _with_plain_forms([*(content_words(question) or tokenize_question(question)), *words], store.known_words)
    text = " ".join([question, *words, *(word for word in typed if word.isascii())])
    said = store.concepts_in(text)
    known = expand(text, said, store.term_rules)
    types = sorted(set(pack.node_types) - BOOKKEEPING)
    if where.types:
        types = [t for t in types if t in where.types]
    allowed_ids = store.matching(where) if (where.sources or where.exclude_sources) else None
    rows: dict[str, Mapping[str, Any]] = {}

    def held(some: Sequence[str]) -> dict[str, float]:
        if not some or not types:
            return {}
        found = {
            str(r["id"]): r for r in store.search_nodes(list(some), types=types, limit=MOST_ROWS, where=where)
            if allowed_ids is None or str(r["id"]) in allowed_ids
        }
        rows.update(found)
        return {i: float(r["score"]) for i, r in found.items()}

    by_typed, by_added = held(typed), held(known.added)
    fits = rank(by_typed, by_added, {})
    pointed = sorted(
        (i for i in known.nodes if allowed_ids is None or i in allowed_ids),
        key=lambda i: (-known.nodes[i], -fits.get(i, 0.0), i),
    )[:MOST_ROWS]  # many may weigh the same
    rows.update({str(n["id"]): n for n in _by_id(store, [i for i in pointed if i not in rows]) if n["type"] in types})
    score = rank(by_typed, by_added, {i: known.nodes[i] for i in pointed if i in rows}, {i for i, r in rows.items() if r["confidence"] == "confirmed"})
    places: dict[str, list[str]] = {}
    for node_id in sorted(score, key=lambda i: (-score[i], i)):
        places.setdefault(_file(file_of(node_id)), []).append(node_id)
    read_ahead(view.stale, (f"node:{i}" for i in rows))
    status = {i: view.stale[f"node:{i}"][0]["status"] for i in rows if f"node:{i}" in view.stale}
    chunk_where = (
        where if (where.categories or where.exclude_categories)
        else Where(sources=where.sources, exclude_sources=where.exclude_sources, passages=True)
    )
    found = one_for_each_heading(store.search_chunks([*typed, *known.added], limit=MOST_ROWS, where=chunk_where))[0]
    read_ahead(view.stale, (c["chunk_id"] for c in found))
    status.update({c["chunk_id"]: view.stale[c["chunk_id"]][0]["status"] for c in found if c["chunk_id"] in view.stale})
    return Quick(
        tuple((p, tuple(ids)) for p, ids in places.items()), rows, status, marked_words(known.added, said),
        match_expr([*typed, *known.added][:MOST_WORDS], longer_from=LONG_ENOUGH),
        tuple(found), (*typed, *known.added))


def _by_id(store: KnowledgeStore, ids: list[str]) -> list[dict[str, Any]]:
    return store.neighbours(ids, depth=0)[0] if ids else []


def joined(quick: Quick, wide: Wide) -> list[tuple[str, tuple[str, ...], str]]:
    """The places of both searches as name, rows and who found them; each keeps its own order, and they take turns.

    The wide search gives its names and ids masked, so both are compared in that form."""
    second = dict(quick.places)
    names = {mask_tree(name): name for name in second}
    ids = {mask_tree(i): i for some in second.values() for i in some}
    first: dict[str, list[Place]] = {}
    for place in wide.places:
        name = _file(place.name)
        first.setdefault(names.get(name, name), []).append(place)
    order = dict.fromkeys(name for pair in _turns(list(first), list(second)) for name in pair)
    return [(
        name, tuple(dict.fromkeys([*(ids.get(i, i) for p in first.get(name, ()) for i in p.rows), *second.get(name, ())])),
        " and ".join(["sql"] * any(p.sql for p in first.get(name, ())) + ["group"] * any(p.wide for p in first.get(name, ())) + ["words"] * (name in second)),
    ) for name in order]


def _turns(a: list[str], b: list[str]) -> list[list[str]]:
    return [a[n:n + 1] + b[n:n + 1] for n in range(max(len(a), len(b)))]


def cited_by(evidence: Iterable[Sequence[Mapping[str, Any]]]) -> tuple[set[tuple[str, str]], set[str]]:
    """What the rows that are shown cite, from the evidence of each: (source, place), and the documents that they stand in."""
    held = list(evidence)
    return {(e["source"], e["locator_json"]) for one in held for e in one}, {without_line(mask_tree(_place_of(one))) for one in held}


def to_show_beside(quick: Quick, cited: Collection[tuple[str, str]], documents: Collection[str], limit: int, places: bool) -> list[Mapping[str, Any]]:
    """The passages that are shown behind the places: of other documents than those the rows stand in."""
    others = [c for c in quick.passages if (c["source"], c["locator_json"]) not in cited
              and mask_tree(f"{c['source']}:{document_of(c['locator_json'])}") not in documents]
    return others[:min(limit, PASSAGES_BESIDE if places else PASSAGES_ALONE)]


def quick_text(
    store: KnowledgeStore, quick: Quick, limit: int, wide: Wide | None = None, note: str = "",
    beside: SaidBeside | None = None,
) -> str:
    """One page of the places; `wide`: what the wide search found, for one list of both; `note`: why it has no part in it.

    `beside`: what is said beside evidence about running branches and ended services.
    """
    places = joined(quick, wide) if wide else [(name, ids, "words") for name, ids in quick.places]
    rows = {**(wide.rows if wide else {}), **quick.rows}
    status = {**(wide.status if wide else {}), **quick.status}

    cited: set[tuple[str, str]] = set()  # by the rows shown: source and place
    documents: set[str] = set()  # that these rows stand in
    listed = [i for _, ids, _ in places[:limit] for i in ids[:ROWS_OF_A_PLACE]]
    read = store.evidence_of({f"node:{i}" for i in listed})
    evidence_of = {i: read[f"node:{i}"] for i in dict.fromkeys(listed)}
    said = beside([ev for found in evidence_of.values() for ev in found], quick.passages) if beside else NOTHING_BESIDE
    shown: list[dict[str, Any]] = []  # evidence of the rows that are printed

    def row(node_id: str) -> str:
        old = f" [{status[node_id]}]" if node_id in status else ""
        evidence = evidence_of[node_id]
        shown.extend(evidence)
        at = _place_of(evidence) or (wide.at.get(node_id, "") if wide else "")
        cited.update((e["source"], e["locator_json"]) for e in evidence)
        documents.add(without_line(mask_tree(at)))
        marks = inert("".join(dict.fromkeys(map(said.of, evidence))))
        return f"[{rows[node_id]['confidence']}]{old} {in_text(mask_tree(node_id))}" + (f" ({in_text(mask_tree(at))})" if at else "") + marks

    lines = ["[words] added by the word tables of this wiki: " + in_text(mask_values(", ".join(quick.added))) if quick.added
             else "[words] the word tables of this wiki added nothing; the skill `build-terms` fills them"]
    if quick.match and wide is None:
        lines.append("[match] all words, for node_fts MATCH in a SELECT: " + in_text(mask_values(quick.match)))
    lines += [f"[note] {in_text(mask_values(why))}" for why in [note, *(wide.notes if wide else ())] if why]
    lines.append(f"[places] {min(limit, len(places))} of {len(places)} place(s); they are no evidence: ask for one by its id before you cite it" if places
                 else "[places] none: no row was found by these words")
    below = sorted(places[:limit], key=lambda place: bool(place[1]) and said.gone(ev for i in place[1][:ROWS_OF_A_PLACE] for ev in evidence_of[i]))  # ended services last
    for n, (name, ids, how) in enumerate(below, 1):
        lines.append(f"{n}. {in_text(mask_tree(name))} ({how})")
        lines += [f"   - {row(i)}" for i in sorted(ids[:ROWS_OF_A_PLACE], key=lambda i: said.gone(evidence_of[i]))]
    if others := sorted(to_show_beside(quick, cited, documents, limit, bool(places)), key=lambda c: said.gone([c])):
        lines.append(f"[passages] {len(others)}{' of other documents' if places else ''}; to cite one, ask without --quick")
        of_passage = [{"row_key": c["chunk_id"], "seq": 0, "source": c["source"]} for c in others]
        shown.extend(of_passage)
        lines += [f"{n}. {_passage(c, quick)}{inert(said.of(ev))}" for n, (c, ev) in enumerate(zip(others, of_passage, strict=True), 1)]
    lines += said.lines(shown, lambda value: in_text(mask_values(value)))
    if wide:
        themes = wide_text(wide).splitlines()
        lines += [line for line in themes[next(n for n, line in enumerate(themes) if line.startswith("[themes]")):] if not line.startswith("RESULT: ")]
    lines.append("RESULT: " + (
        "places found" if places else "passages found" if others
        else "nothing found by these words, which does not mean that this wiki has nothing: go on with other words, "
        + ("" if wide or note else "with --global and a SELECT, ") + "or with the usual search (without --quick)"))
    return "\n".join(lines)


def _passage(hit: Mapping[str, Any], quick: Quick) -> str:
    """Document, line when it is known, and heading, with the line of the text that holds most of the words."""
    place = json.loads(hit["locator_json"])
    where = place_of(hit).split("#", 1) if document_of(hit["locator_json"]) else ["", place_of(hit)]
    at = f"{hit['source']}:{where[0]}".rstrip(":") + (f":{place['line']}" if place.get("line") else "")
    texts = [line.strip() for line in (hit["text"] or "").splitlines() if line.strip()]
    best = max(texts, key=lambda line: (sum(w.lower() in line.lower() for w in quick.words), not line.startswith("#")), default="")
    old = f"[{quick.status[hit['chunk_id']]}] " if hit["chunk_id"] in quick.status else ""
    shown = in_text(mask_values(best))  # before it is cut: half a key is not known as one
    head = f" # {in_text(mask_values(where[1]))}" if len(where) > 1 and where[1] else ""
    return f"{old}{in_text(mask_tree(at))}{head}: {shown[:_LINE]}{'…' if len(shown) > _LINE else ''}"


def _place_of(evidence: Sequence[Mapping[str, Any]]) -> str:
    for one in evidence:
        place = json.loads(one["locator_json"])
        if where := place.get("path") or place.get("doc_id"):
            return f"{one['source']}:{where}" + (f":{place['line']}" if place.get("line") else "")
    return ""


def subject_text(
    view: CheckedView, pack: Pack, grouper: str, question: str, words: Sequence[str], sql: str | None, match: Callable[..., Any],
    *, wide: bool, quick: bool, include_stale: bool, limit: int, beside: SaidBeside | None = None,
    where: Where = Where(),
) -> str | None:
    """What `--global` (`wide`) and `--quick` say of a subject, None when nothing. `match` writes words as the text index asks for them."""
    engine = wide and not (quick and GROUPS not in pack.rels)
    note = "--global was not asked: the pack of this KB has no calculated groups" if wide and not engine else ""
    found = None
    try:
        if engine:
            found = search_wide(view, pack, grouper, question, words, sql, include_stale=include_stale, limit=limit, where=where)
    except FilterError as exc:
        if not quick:
            raise
        note = f"--global gave no answer: {exc}"  # the words have theirs all the same
    if quick:
        return quick_text(view.full, search_words(view, pack, question, words, match, include_stale=include_stale, where=where), limit, found, note, beside)
    return wide_text(found) if found else None
