"""Everyday words of single rows: what people say when they look for it.

A row gets a concept of its own (`say.<node id>`) with the words as its terms, so they are
reviewed, refuted and merged like every other word. They help a search and are no evidence.
Until a word is confirmed, a row that only it leads to says so; a refuted word leads nowhere.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.review_uc import ReviewItem, review_and_promote_many, review_items
from gungye_wiki.domain.alignment import OWN_WORDS, letter_pairs, squeeze
from gungye_wiki.domain.derived import is_searchable, row_words
from gungye_wiki.domain.grouping import CLUSTER, hand_problem, is_calculated
from gungye_wiki.domain.model import VERDICT_VALUES, Change, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.row_hash import latest_verdicts, row_key_for_row
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker
from gungye_wiki.ports.rows import Change as Unit, Why


@dataclass(frozen=True)
class WordsOutcome:
    ok: bool
    rows: int = 0
    words: int = 0  # new ones
    errors: tuple[str, ...] = ()


WORD_COLUMNS = ("keyword", "word", "verdict", "reason", "evidence", "confirmed")
WORD_STATUSES = ("passed", "refuted", "unresolved", "pending")


def export_words(rows: Rows, status: str | None) -> list[dict[str, str]]:
    """Read the saved words with the verdicts that apply to their current content."""
    verdicts = latest_verdicts(rows)
    exported = []
    for term in sorted(rows.table("term"), key=lambda row: (row["concept"], row["term"])):
        review = verdicts.get(row_key_for_row("term", term), {})
        verdict = str(review.get("verdict", "pending"))
        if verdict == "pass":
            verdict = "passed"
        if status is None or status == verdict:
            exported.append(dict(zip(WORD_COLUMNS, (
                str(term["concept"]), str(term["term"]), verdict, str(review.get("reason", "")),
                str(term["evidence"]), "true" if term["confidence"] == "confirmed" else "false",
            ))))
    return exported


def without_words(rows: Rows, pack: Pack) -> list[dict[str, str]]:
    """Rows a search can offer that have no everyday words yet."""
    have = {str(t["concept"]) for t in rows.table("term")}
    return [
        {"id": n["id"], "type": n["type"], "label": n["label"], "summary": n["summary"]}
        for n in rows.table("node") if is_searchable(n, pack) and OWN_WORDS + n["id"] not in have
    ]


def count_without_words(rows: Rows, pack: Pack) -> dict[str, dict[str, int]]:
    """By type: how many of the rows a search can offer have no everyday words, and how many there are."""
    have = {str(t["concept"]) for t in rows.table("term")}
    without: Counter[str] = Counter()
    offered: Counter[str] = Counter()
    for node in rows.table("node"):
        if is_searchable(node, pack):
            offered[node["type"]] += 1
            if OWN_WORDS + node["id"] not in have:
                without[node["type"]] += 1
    return {"without_words": dict(sorted(without.items())), "of": dict(sorted(offered.items()))}


def _tidy(word: str) -> str:
    return " ".join(word.lower().split())


@dataclass(frozen=True)
class WordsReview:
    """The unreviewed everyday words of one row, and what a reviewer needs to try to refute them."""

    row: dict[str, str]
    words: tuple[dict[str, str], ...]  # row_key, word, row_sha256, reason
    beside: tuple[dict[str, str], ...]  # the other rows that one of the words could mean


def _pending(rows: Rows) -> Iterator[ReviewItem]:
    """Row words and keyword decisions, excluding verdicts on the current content."""
    judged = {key: str(review["row_sha256"]) for key, review in latest_verdicts(rows).items()}
    gone = refuted_rows(rows)
    for item in review_items(rows, "term"):
        if judged.get(item.row_key) == item.row_sha256 or item.row_key in gone:
            continue
        if str(item.row["concept"]).startswith(OWN_WORDS) or str(item.row["evidence"]).startswith(("chosen by ", "made by ")):
            yield item


def _word(item: ReviewItem) -> dict[str, str]:
    return {"row_key": item.row_key, "word": item.row["term"], "row_sha256": item.row_sha256, "reason": item.row["evidence"]}


def waiting_words(rows: Rows, nodes: Collection[str]) -> dict[str, list[dict[str, str]]]:
    """The everyday words of these rows that nobody has judged yet, as a reviewer gets them; rows without one are left out."""
    return _waiting(rows, nodes, None)


def _waiting(
    rows: Rows, nodes: Collection[str], keywords: dict[str, list[dict[str, str]]] | None,
) -> dict[str, list[dict[str, str]]]:
    wanted = set(nodes)
    found: dict[str, list[dict[str, str]]] = {}
    for item in _pending(rows):
        concept = str(item.row["concept"])
        node = concept.removeprefix(OWN_WORDS)
        if concept.startswith(OWN_WORDS):
            if node in wanted:
                found.setdefault(node, []).append(_word(item))
        elif keywords is not None:
            keywords.setdefault(concept, []).append(_word(item))
    return found


def next_words_review(rows: Rows, pack: Pack, node_id: str = "") -> WordsReview | None:
    """The next row (or this one) with words that nobody has judged yet."""
    nodes = {n["id"]: n for n in rows.table("node") if is_searchable(n, pack)}
    keywords: dict[str, list[dict[str, str]]] = {}
    open_words = _waiting(rows, [node for node in nodes if node_id in ("", node)], None if node_id else keywords)
    if not open_words:
        if not keywords:
            return None
        key = min(keywords)
        label = rows.by_key("concept")[(key,)]["phrase"]
        return WordsReview({"id": key, "type": "concept", "label": label, "summary": ""}, tuple(keywords[key]), ())

    def shown(node: str) -> dict[str, str]:
        return {k: nodes[node][k] for k in ("id", "type", "label", "summary")}

    node = min(open_words)
    words = [w["word"] for w in open_words[node]]
    said = row_words(rows, reviewed=True), row_words(rows, reviewed=False)
    pairs = set(letter_pairs(words))
    alike = {
        other: len(pairs & set(letter_pairs([n["label"], n["summary"], *(s.get(other, "") for s in said)])))
        for other, n in nodes.items() if other != node
    }
    best = sorted((o for o, count in alike.items() if count), key=lambda o: (-alike[o], o))[:8]
    return WordsReview(shown(node), tuple(open_words[node]), tuple(shown(o) for o in best))


def add_words(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, given: Mapping[str, Sequence[str]], *,
    reason: str = "", group_search: bool = False,
) -> WordsOutcome:
    """Add words to rows in one write; an unknown row or an empty word writes nothing.

    A word that is a term already, or a word of another row, leads to two things. It needs a
    `reason`, which is kept with it for the reviewer.
    """
    if not given:
        return WordsOutcome(False, errors=("empty input: no row was given words",))
    with codec.change(dump_dir) as unit:
        return _add_in(unit, pack, check_rows, given, reason, group_search)


def word_changes(
    rows: Rows, pack: Pack, given: Mapping[str, Sequence[str]], reason: str, beside: Collection[str] = (), replaced: str = "",
    *, group_search: bool = False,
) -> tuple[list[Change], int, tuple[str, ...]]:
    """What `add_words` writes into `rows`: (the changes, how many words are new, why nothing may be written).

    `beside`: words that another row has as its name; the reason is kept with them like with a shared word.
    `replaced`: the id of the row that the given one replaces; its words are not another row's any more."""
    nodes = {n["id"]: n for n in rows.table("node")}
    errors = [f"no such row: {node}" for node in given if node not in nodes]
    if group_search:
        errors += [
            f"{node}: expected a calculated group" for node in given if node in nodes
            and (nodes[node]["type"] != CLUSTER or not is_calculated(pack, "node", nodes[node]))
        ]
    else:
        errors += [
            f"{node}: {problem}" for node in given
            if node in nodes and (problem := hand_problem(rows, pack, "node_concept", {"node_id": node, "concept": OWN_WORDS + node}))]
    errors += [f"{node}: no words" for node, words in given.items() if not [w for w in words if squeeze(w)]]
    # Compared as a search compares them: written with other spaces it is the same word.
    gone = refuted_rows(rows)
    have = {(str(t["concept"]), squeeze(str(t["term"]))): row_key_for_row("term", t) in gone for t in rows.table("term")}
    errors += [
        f"{node}: {_tidy(w)!r} was refuted by a review for this row" for node, words in given.items() for w in words
        if have.get((OWN_WORDS + node, squeeze(w)))
    ]
    taken: dict[str, set[str]] = {}
    for word, concept in [(t["term"], t["concept"]) for t in rows.table("term")] + [
        (c["phrase"], c["key"]) for c in rows.table("concept") if not c["key"].startswith(OWN_WORDS)
    ] + [(w, OWN_WORDS + node) for node, words in given.items() for w in words]:
        taken.setdefault(squeeze(str(word)), set()).add(str(concept))
    shared = {
        (node, w): others for node, words in given.items() for w in words
        if squeeze(w) and (others := taken[squeeze(w)] - {OWN_WORDS + node, OWN_WORDS + replaced}) and (OWN_WORDS + node, squeeze(w)) not in have
    }
    if not reason.strip():
        errors += [
            f"{node}: {_tidy(w)!r} already belongs to {', '.join(sorted(others))}; choose a word that means only this row, "
            "or say with --reason why both have it" for (node, w), others in shared.items()
        ]
    if errors:
        return [], 0, tuple(errors)
    changes: list[Change] = []
    new = 0
    for node, words in given.items():
        concept = OWN_WORDS + node
        if rows.get("concept", (concept,)) is None:
            changes.append(Change("upsert", "concept", {"key": concept, "phrase": nodes[node]["label"], "confidence": "heuristic"}))
        if rows.get("node_concept", (node, concept)) is None:
            changes.append(Change("upsert", "node_concept", {
                "node_id": node, "concept": concept, "evidence": "", "confidence": "heuristic"}))
        why = {_tidy(w) for w in words if (node, w) in shared or (reason.strip() and squeeze(w) in beside)}
        for same, word in {squeeze(w): _tidy(w) for w in reversed(words) if squeeze(w)}.items():
            if (concept, same) not in have:
                new += 1
                changes.append(Change("upsert", "term", {
                    "term": word, "concept": concept, "origin": "agent",
                    "evidence": f"shared: {reason.strip()}" if word in why else "", "confidence": "heuristic"}))
    return changes, new, ()


def _add_in(
    unit: Unit, pack: Pack, check_rows: RowChecker, given: Mapping[str, Sequence[str]], reason: str, group_search: bool = False,
) -> WordsOutcome:
    rows = unit.everything()
    changes, new, errors = word_changes(rows, pack, given, reason, group_search=group_search)
    if errors:
        return WordsOutcome(False, errors=errors)
    if not new:
        return WordsOutcome(True, len(given), 0)
    updated, result = apply_gateway_changes(rows, changes, pack, check_rows)
    if not result.ok:
        return WordsOutcome(False, errors=(result.error,))
    unit.become(updated, of=unit.mark())
    if refused := unit.keep(Why(whole=True)):
        return WordsOutcome(False, errors=tuple(r.format() for r in refused))
    return WordsOutcome(True, len(given), new)


@locks_dumps
def judge_words(codec: DumpCodec, clock: Clock, dump_dir: str, pack: Pack, check_rows: RowChecker, verdicts: Any) -> list[str]:
    """Record the verdicts of an independent reviewer and confirm the words that passed; returns what was refused.

    All of them are looked at first and written in one dump transaction: a mistake in one writes none.
    """
    if not isinstance(verdicts, list) or not verdicts:
        return ["empty input: a list of verdicts is needed"]

    def check_waiting(rows: Rows) -> list[str]:
        waiting = {i.row_key: i.row_sha256 for i in _pending(rows)}
        found: list[str] = []
        for v in verdicts:
            if not isinstance(v, dict) or not all(isinstance(v.get(k), str) and v[k].strip() for k in ("row_key", "row_sha256", "verdict", "reason")):
                found.append(f"a verdict needs row_key, row_sha256, verdict and reason: {v!r}")
            elif v["verdict"] not in VERDICT_VALUES:
                found.append(f"{v['row_key']}: verdict is one of {', '.join(sorted(VERDICT_VALUES))}")
            elif waiting.pop(v["row_key"], None) != v["row_sha256"]:
                found.append(f"{v['row_key']}: no everyday word with this content waits for a verdict")
        return found

    items = [
        {"row_key": v["row_key"], "verdict": v["verdict"], "reason": v["reason"], "expected_sha256": v["row_sha256"]}
        for v in verdicts if isinstance(v, dict) and all(k in v for k in ("row_key", "row_sha256", "verdict", "reason"))
    ]
    return review_and_promote_many(codec, clock, dump_dir, pack, check_rows, items, precheck=check_waiting)
