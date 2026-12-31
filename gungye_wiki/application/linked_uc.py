"""What is written by hand goes in linked: the questions kept with it, asking them of the usual search, and the older
items that already use its words."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from functools import lru_cache
from typing import Any

from gungye_wiki.application.links_uc import OpenOriginals, links_for
from gungye_wiki.application.query_uc import execute_query
from gungye_wiki.domain.alignment import OWN_WORDS, content_words, squeeze
from gungye_wiki.domain.decision import refuted_directly, standing
from gungye_wiki.domain.grouping import without_calculated
from gungye_wiki.domain.links import Link
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan, default_plan
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.peer_items import attributed_evidence
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.refuted import refuted_rows, without_refuted
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.row_uids import Key
from gungye_wiki.ports.protocols import Clock, DumpCodec, EvidenceAdapter, KnowledgeStore, PeerKB, WorkspaceFS

ASKED_MOST = 20  # kept questions that are asked again with one write


def places_found(
    *, fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str, dump_dir: str, rows: Rows, uids: Mapping[Key, int], store: KnowledgeStore, questions: Sequence[str],
) -> list[list[str]]:
    """For each question the ids that the search of `query.py` without options gives, the first one first.
    `store` is filled with `rows`; `uids`, the numbers that the rows are stored under, let it take in only what differs."""
    shown = without_calculated(without_refuted(rows), pack)
    store.rebuild(shown, pack, "linked", uids=uids)
    decisions = standing(shown, pack, refuted=refuted_directly(shown))
    out = []
    for question in questions:
        seed = default_plan(question).steps[0]  # the later steps show what stands around the rows, in the same order
        plan = QueryPlan(question=question, steps=(seed, PlanStep(op="Output", args={"vars": [seed.out]}, out="out")))
        done = execute_query(
            fs=fs, codec=codec, store=store, clock=clock, pack=pack, evidence_adapters=evidence_adapters,
            decisions=decisions, kb_dir=kb_dir, dump_dir=dump_dir, plan=plan,
            use_alignment=True, check_store_fresh=False, superseded={},
        )
        out.append([str(n["id"]) for n in done.bundle[seed.out]["items"]] if done.ok else [])
    return out


def items_by_words(*, rows: Rows, pack: Pack, uids: Mapping[Key, int], store: KnowledgeStore, words: list[str], limit: int) -> list[str]:
    """The ids of the items of `rows` that have one of `words`, the best first. `store` is filled with `rows`, as for `places_found`."""
    store.rebuild(without_calculated(without_refuted(rows), pack), pack, "linked", uids=uids)
    return [str(found["id"]) for found in store.search_nodes(words, limit=limit)]


def as_if_reviewed(rows: Rows, nodes: Collection[str]) -> Rows:
    """The rows as they are once a review has passed the everyday words of these rows."""
    concepts = {OWN_WORDS + node for node in nodes}
    passed = rows.copy()
    passed.set_table("term", [dict(t, confidence="confirmed") if t["concept"] in concepts else t for t in rows.table("term")])
    return passed


def words_nowhere(rows: Rows, node_id: str, question: str) -> list[str]:
    """The words of the question that stand neither in the name or summary of the row nor in its everyday words."""
    node = rows.get("node", (node_id,)) or {}
    said = [str(t["term"]) for t in rows.table("term") if t["concept"] == OWN_WORDS + node_id]
    text = " ".join([str(node.get("label") or ""), str(node.get("summary") or ""), *said]).lower()
    return [word for word in content_words(question) if word.lower() not in text]


def repeats_label(question: str, label: str) -> bool:
    """Whether the question holds no word that the name of the row does not: then it proves nothing."""
    return set(content_words(question)) <= set(content_words(label))


def sharing_a_word(questions: Sequence[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    words = set(content_words(text))
    return [q for q in questions if words & set(content_words(str(q["question"])))]


def older_with_the_words(rows: Rows, node_id: str, words: Collection[str]) -> dict[str, list[str]]:
    """The other items written by hand that already use one of `words` as their everyday word or as their name:
    id -> those words. A word that this row has already is not asked about again."""
    mine = {squeeze(w): " ".join(w.split()) for w in words if squeeze(w)}
    gone = refuted_rows(rows)
    terms = [t for t in rows.table("term") if str(t["concept"]).startswith(OWN_WORDS) and row_key_for_row("term", t) not in gone]
    for term in terms:
        if term["concept"] == OWN_WORDS + node_id:
            mine.pop(squeeze(str(term["term"])), None)
    hand = {str(n["id"]): str(n["label"]) for n in rows.table("node") if str(n["origin"]) != "extract" and str(n["id"]) != node_id}
    said = [(str(t["concept"]).removeprefix(OWN_WORDS), str(t["term"])) for t in terms] + list(hand.items())
    found: dict[str, list[str]] = {}
    for other, word in said:
        if other in hand and (given := mine.get(squeeze(word))) and given not in found.setdefault(other, []):
            found[other].append(given)
    return {other: shared for other, shared in sorted(found.items()) if shared}


def with_answers(kept: Sequence[Mapping[str, Any]], answered: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """`kept` with the entries of `answered` in place of those of the same question and row, and the new ones added."""
    merged = {(q["question"], tuple(q["expected"])): dict(q) for q in [*kept, *answered]}
    return list(merged.values())


def linked_evidence(
    words: Collection[str], links: list[Link], listed: Collection[str], peers: PeerKB | None,
    opened: OpenOriginals | None, by_person: Collection[str],
) -> tuple[list[dict[str, Any]], int]:
    """One hop, using the existing link and source trust checks. The peer rows stay in memory."""
    open_once = lru_cache(maxsize=None)(opened) if opened else None
    shown, more = links_for(words, links, listed, peers, open_once, by_person)
    if peers is None or open_once is None:
        return shown, more
    by_link = {(link.node, link.rel, link.kb, link.item): link.kb_id for link in links}
    read = lru_cache(maxsize=None)(peers.read)
    for one in shown:
        key = one["node"], one["rel"], one["kb"], one["item"]
        if (kb_id := by_link.get(key)) is None or one["status"] not in ("same", "changed"):
            continue
        peer = read(kb_id)
        item = peer.items.get(one["item"])
        if peer.peer.listed and not peer.peer.problem and item and not isinstance(open_once(kb_id), str):
            status = one["status"]
            if status == "same" and not one["usable"]:
                status = next((value for value in ("changed", "gone", "unreadable") if one["detail"].endswith(f" is {value} here")), "unchecked")
            one["evidence"] = mask_tree(attributed_evidence(item, peer, one["kb"], usable=one["usable"], status=status))
    return shown, more
