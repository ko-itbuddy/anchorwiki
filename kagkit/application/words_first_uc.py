"""`query.py --quick`: the places that the words of a question lead to, with the words that the word tables of the wiki add.

Every read goes through an index, no model takes part, and no calculated groups are needed. With `--global` beside it the
places of the wide search (`wide_uc`) stand in the same list; that search has answered by then and knows nothing of this.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kagkit.application.view_uc import CheckedView
from kagkit.application.wide_uc import Wide, wide_text
from kagkit.domain.alignment import content_words, expand, rank, tokenize_question
from kagkit.domain.pack_schema import Pack
from kagkit.domain.peer_items import BOOKKEEPING
from kagkit.domain.redaction import mask_tree, mask_values
from kagkit.domain.themes import file_of
from kagkit.domain.told import in_text
from kagkit.ports.protocols import KnowledgeStore

MOST_ROWS = 100  # looked up for the words of the question, for the added words, and of the rows the tables name
MOST_WORDS = 30  # in the printed full-text expression
LONG_ENOUGH = 3  # letters of a Latin word that may go on: `is*` would find too much
_ROWS = 3  # shown for each place


@dataclass(frozen=True)
class Quick:
    places: tuple[tuple[str, tuple[str, ...]], ...]  # file, or a row that stands in none -> its rows, best first
    rows: Mapping[str, Mapping[str, Any]]
    status: Mapping[str, str]  # of rows whose original has changed
    added: tuple[str, ...]  # by the word tables
    match: str  # all words as a full-text expression


def search_words(
    view: CheckedView, pack: Pack, question: str, words: Sequence[str], match_expr: Callable[..., str], *, include_stale: bool,
) -> Quick:
    """`words`: more words of the subject. `match_expr` makes the full-text expression of the store."""
    store = view.full if include_stale else view.current
    text = " ".join([question, *words])
    known = expand(text, store.concepts_in(text), store.term_rules)
    typed = list(dict.fromkeys([*(content_words(question) or tokenize_question(question)), *words]))
    types = sorted(set(pack.node_types) - BOOKKEEPING)
    rows: dict[str, Mapping[str, Any]] = {}

    def held(some: Sequence[str]) -> dict[str, float]:
        found = {str(r["id"]): r for r in store.search_nodes(list(some), types=types, limit=MOST_ROWS)} if some else {}
        rows.update(found)
        return {i: float(r["score"]) for i, r in found.items()}

    by_typed, by_added = held(typed), held(known.added)
    fits = rank(by_typed, by_added, {})
    pointed = sorted(known.nodes, key=lambda i: (-known.nodes[i], -fits.get(i, 0.0), i))[:MOST_ROWS]  # many may weigh the same
    rows.update({str(n["id"]): n for n in _by_id(store, [i for i in pointed if i not in rows]) if n["type"] in types})
    score = rank(by_typed, by_added, {i: known.nodes[i] for i in pointed if i in rows}, {i for i, r in rows.items() if r["confidence"] == "confirmed"})
    places: dict[str, list[str]] = {}
    for node_id in sorted(score, key=lambda i: (-score[i], i)):
        places.setdefault(file_of(node_id), []).append(node_id)
    status = {i: view.stale[f"node:{i}"][0]["status"] for i in rows if f"node:{i}" in view.stale}
    return Quick(
        tuple((p, tuple(ids)) for p, ids in places.items()), rows, status, tuple(known.added),
        match_expr([*typed, *known.added][:MOST_WORDS], longer_from=LONG_ENOUGH))


def _by_id(store: KnowledgeStore, ids: list[str]) -> list[dict[str, Any]]:
    return store.neighbours(ids, depth=0)[0] if ids else []


def joined(quick: Quick, wide: Wide) -> list[tuple[str, tuple[str, ...], str]]:
    """The places of both searches as name, rows and who found them; each keeps its own order, and they take turns."""
    first = {p.name: p for p in wide.places}
    second = dict(quick.places)
    order = dict.fromkeys(name for pair in _turns(list(first), list(second)) for name in pair)
    return [(
        name, tuple(dict.fromkeys([*(first[name].rows if name in first else ()), *second.get(name, ())])),
        " and ".join(["sql"] * (name in first and first[name].sql) + ["group"] * (name in first and first[name].wide) + ["words"] * (name in second)),
    ) for name in order]


def _turns(a: list[str], b: list[str]) -> list[list[str]]:
    return [a[n:n + 1] + b[n:n + 1] for n in range(max(len(a), len(b)))]


def quick_text(store: KnowledgeStore, quick: Quick, limit: int, wide: Wide | None = None, note: str = "") -> str:
    """One page of the places; `wide`: what the wide search found, for one list of both; `note`: why it was not asked."""
    places = joined(quick, wide) if wide else [(name, ids, "words") for name, ids in quick.places]
    rows = {**(wide.rows if wide else {}), **quick.rows}
    status = {**(wide.status if wide else {}), **quick.status}

    def row(node_id: str) -> str:
        old = f" [{status[node_id]}]" if node_id in status else ""
        at = _place_of(store, node_id)
        return f"[{rows[node_id]['confidence']}]{old} {in_text(mask_tree(node_id))}" + (f" ({in_text(mask_tree(at))})" if at else "")

    lines = ["[words] added by the word tables of this wiki: " + in_text(mask_values(", ".join(quick.added))) if quick.added
             else "[words] the word tables of this wiki added nothing; the skill `build-terms` fills them"]
    if quick.match and wide is None:
        lines.append("[match] all words, for node_fts MATCH in a SELECT: " + in_text(mask_values(quick.match)))
    lines += [f"[note] {why}" for why in [note, *(wide.notes if wide else ())] if why]
    lines.append(f"[places] {min(limit, len(places))} of {len(places)} place(s); they are no evidence: ask for one by its id before you cite it")
    for n, (name, ids, how) in enumerate(places[:limit], 1):
        lines.append(f"{n}. {in_text(mask_tree(name))} ({how})")
        lines += [f"   - {row(i)}" for i in ids[:_ROWS]]
    if wide:
        said = wide_text(wide).splitlines()
        lines += [line for line in said[next(n for n, line in enumerate(said) if line.startswith("[themes]")):] if not line.startswith("RESULT: ")]
    lines.append("RESULT: " + ("places found" if places else "nothing found"))
    return "\n".join(lines)


def _place_of(store: KnowledgeStore, node_id: str) -> str:
    for one in store.evidence(f"node:{node_id}"):
        place = json.loads(one["locator_json"])
        if where := place.get("path") or place.get("doc_id"):
            return f"{one['source']}:{where}" + (f":{place['line']}" if place.get("line") else "")
    return ""
