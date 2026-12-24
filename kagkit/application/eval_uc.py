"""Evaluation use case: how well a search finds the rows that a set of questions expects.

A set is a list of questions, or `{"blind": true, "floor": {...}, "questions": [...]}`. A question has
`expected_citations` (all of them must be cited), or `expected`: ids of rows, one of which must be
found. An empty `expected` says that the KB does not hold the answer, so the right result is empty.
A blind set was written by someone who saw neither the terms nor the code. It is worth something
only while nobody tunes on it, so its questions are not printed and its use is counted.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.application.query_uc import execute_query
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.alignment import OWN_WORDS, WEAK
from kagkit.domain.decision import refuted_directly, standing
from kagkit.domain.logical_form import PlanStep, QueryPlan
from kagkit.domain.grouping import without_calculated
from kagkit.domain.model import Anchor, DriftStatus, Locator, Rows
from kagkit.domain.pack_schema import Pack
from kagkit.domain.refuted import without, without_refuted
from kagkit.domain.row_hash import row_key_for_row
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, KnowledgeStore, WorkspaceFS

COUNTS = ("first", "first5", "first20", "leads", "nothing", "cited")  # `leads`: not in the answer, but named behind it
DEPTH = 20  # rows of one search that are looked at
PLACES = {"first": 1, "first5": 5, "first20": DEPTH}  # the last place that each of these counts takes
WORN_OUT = 4  # a blind set scored against this many versions of the search is no longer blind
# where everyday words of a row are kept
OWN = (("term", "concept"), ("node_concept", "concept"), ("concept_rel", "src"), ("concept_rel", "dst"), ("concept", "key"))


@dataclass(frozen=True)
class EvalSet:
    name: str
    questions: tuple[dict[str, Any], ...]
    blind: bool = False
    floor: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class SetScore:
    """How many questions of a set came out right; `plain` is the same without word groups.

    `bare` is the same without the everyday words of single rows: what a KB that has none can expect.
    `passed` is what it would be if a reviewer passed every word that is still unreviewed.
    """

    name: str
    answerable: int  # questions with `expected` rows
    empty: int  # questions whose right result is empty
    citing: int  # questions with `expected_citations`
    aligned: dict[str, int]
    passed: dict[str, int]
    bare: dict[str, int]
    plain: dict[str, int]
    details: tuple[str, ...] = ()
    below: tuple[str, ...] = ()  # floors that were missed
    lost: tuple[str, ...] = ()  # one line for each question that a missed floor does not count


def parse_set(name: str, data: Any) -> EvalSet:
    """The set in the JSON value `data`; a mistake in it raises ValueError."""
    if isinstance(data, list):
        data = {"questions": data}
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        raise ValueError(f"{name}: a set is a list of questions, or an object with 'questions'")
    if unknown := sorted(set(data) - {"questions", "blind", "floor", "about"}):
        raise ValueError(f"{name}: unknown {', '.join(unknown)}")
    if not data["questions"]:
        raise ValueError(f"{name}: empty input: the set has zero questions")
    floor = data.get("floor", {})
    if not isinstance(floor, dict) or not all(k in COUNTS and type(v) is int and v >= 0 for k, v in floor.items()):
        raise ValueError(f"{name}: floor takes whole numbers for {', '.join(COUNTS)}")
    if not isinstance(data.get("blind", False), bool):
        raise ValueError(f"{name}: blind is true or false")
    for at, item in enumerate(data["questions"], start=1):
        keys = {"expected", "expected_citations"} & set(item) if isinstance(item, dict) else set()
        if len(keys) != 1 or not str(item.get("question") or "").strip():
            raise ValueError(f"{name}: question {at} needs 'question' and one of 'expected', 'expected_citations'")
        wanted = item[keys.pop()]
        if not isinstance(wanted, list) or not all(isinstance(w, str) and w for w in wanted):
            raise ValueError(f"{name}: question {at}: what it expects is a list of texts")
        if "expected_citations" in item and not wanted:
            raise ValueError(f"{name}: question {at}: write 'expected': [] when the right result is empty")
    return EvalSet(name, tuple(data["questions"]), data.get("blind", False), floor)


def search_version(rows: Rows, program: str) -> str:
    """Differs whenever a term, a concept or a link between them does, or the program (`program`: its hash).

    A changed weight or rule can be tuned on a set just as well as a word, so every version counts.
    """
    kept = [[t, sorted(json.dumps(r, sort_keys=True) for r in rows.table(t))] for t in ("term", "concept", "concept_rel", "node_concept")]
    return hashlib.sha256(json.dumps([program, kept]).encode("utf-8")).hexdigest()[:16]


def count_blind_use(fs: WorkspaceFS, kb_dir: str, tested: EvalSet, version: str) -> int:
    """Remember on this machine that a blind set met this version of the search; how many it met."""
    folder = fs.join_path(kb_dir, ".state")
    path = fs.join_path(folder, "eval-blind.json")
    try:
        seen = dict(fs.read_json(path)) if fs.exists(path) else {}
    except (ValueError, TypeError):
        seen = {}
    key = hashlib.sha256(json.dumps(tested.questions, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    met = [v for v in seen.get(key, []) if v != version] + [version]
    fs.mkdir(folder)
    fs.write_json(path, {**seen, key: met})
    return len(met)


def _superseded(rows: Rows, pack: Pack, adapters: dict[str, EvidenceAdapter], kb_dir: str, fs: WorkspaceFS) -> dict[tuple[str, int], str]:
    """Every replaced evidence, checked once instead of once for each question."""
    sources = {s["name"]: resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
    out: dict[tuple[str, int], str] = {}
    for row in rows.table("evidence"):
        spec = pack.evidence_kinds.get(row["kind"])
        name = spec.adapter if spec else row["kind"]
        if name not in adapters or row["source"] not in sources:
            continue
        place = Locator(name, json.loads(row["locator_json"]))
        drift = adapters[name].is_current(sources[row["source"]], place, Anchor(name, json.loads(row["anchor_json"])))
        if drift.status == DriftStatus.SUPERSEDED and drift.new_anchor is not None:
            out[(row["row_key"], int(row["seq"]))] = adapters[name].format(place, drift.new_anchor)
    return out


def _plan(question: str, citing: bool) -> QueryPlan:
    seed = PlanStep(op="Seed", args={"text": question, "limit": 10 if citing else DEPTH}, out="s1")
    if not citing:
        return QueryPlan(question=question, steps=(seed, PlanStep(op="Output", args={"vars": ["s1"]}, out="out")))
    return QueryPlan(question=question, steps=(
        seed,
        PlanStep(op="Expand", args={"var": "s1", "dir": "both", "depth": 1}, out="s2"),
        PlanStep(op="Chunks", args={"var": "s2"}, out="s3"),
        PlanStep(op="Output", args={"vars": ["s1", "s2", "s3"]}, out="out"),
    ))


def _lost(item: dict[str, Any], missed: set[str], counted: list[str], rank: int, shown: str) -> str:
    """What one question misses of the floors `missed`, or "" when it misses none of them.

    `counted`: the counts it adds to; `rank`: the place of the expected row, 0 when it is not found.
    """
    start = f'"{" ".join(str(item["question"]).split())}" expected'
    if "expected_citations" in item:
        if "cited" not in missed or "cited" in counted:
            return ""
        return f"{start} {', '.join(item['expected_citations'])}, not cited"
    if not item["expected"]:
        return f"{start} nothing, now {shown}" if "nothing" in missed and "nothing" not in counted else ""
    places = [PLACES[name] for name in missed if name in PLACES and name not in counted]
    unnamed = "leads" in missed and not {"leads", "first20"} & set(counted)
    if not places and not unnamed:
        return ""
    start += f" {' or '.join(item['expected'])}"
    # the widest of the missed places is the nearest one that brings a missed floor closer
    return f"{start}, now place {rank} (needed {max(places)})" if rank else f"{start}, not among the first {DEPTH}"


def run_eval(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str,
    dump_dir: str,
    sets: list[EvalSet],
    stores: Callable[[str], KnowledgeStore],
) -> list[SetScore]:
    """Score each set on the dumps as they are now; `stores` makes the indexes for it.

    Expected rows that the KB does not have raise ValueError: the set is out of date.
    """
    rows = without_calculated(without_refuted(codec.read(dump_dir)), pack)
    # their reviews and evidence go with the rows: a store takes none that belongs to no row
    bare = without(rows, {row_key_for_row(table, r) for table, column in OWN for r in rows.table(table) if str(r[column]).startswith(OWN_WORDS)})
    passed = rows.copy()
    passed.set_table("term", [dict(t, confidence="confirmed") if str(t["concept"]).startswith(OWN_WORDS) else t for t in rows.table("term")])
    indexes = {"aligned": stores("eval"), "passed": stores("eval-passed"), "bare": stores("eval-bare")}
    indexes["passed"].rebuild(passed, pack, "eval")
    indexes["aligned"].rebuild(rows, pack, "eval")
    indexes["bare"].rebuild(bare, pack, "eval")
    indexes["plain"] = indexes["bare"]
    known = {n["id"] for n in rows.table("node")}
    for tested in sets:
        if lost := sorted({i for q in tested.questions for i in q.get("expected", ())} - known):
            raise ValueError(f"{tested.name}: the KB has no row {', '.join(lost)}")
    superseded = _superseded(rows, pack, evidence_adapters, kb_dir, fs)
    decisions = standing(rows, pack, refuted=refuted_directly(rows))

    def right(item: dict[str, Any], how: str) -> tuple[list[str], str, int]:
        """(the counts this question adds to, what to show for it, the place of the expected row or 0)."""
        citing = "expected_citations" in item
        done = execute_query(
            fs=fs, codec=codec, store=indexes[how], clock=clock, pack=pack, evidence_adapters=evidence_adapters,
            decisions=decisions, kb_dir=kb_dir, dump_dir=dump_dir, plan=_plan(str(item["question"]), citing), use_alignment=how != "plain",
            check_store_fresh=False, superseded=superseded,
        )
        if not done.ok:
            raise ValueError("; ".join(done.errors))
        if citing:
            cited = "\n".join(done.citations)
            hit = all(e in cited for e in item["expected_citations"])
            return (["cited"], "HIT", 0) if hit else ([], "MISS", 0)
        found = [n["id"] for n in done.bundle["s1"]["items"]]
        if not item["expected"]:
            return ([], f"{len(found)} {'weak' if done.result == WEAK else 'unrelated'}", 0) if found else (["nothing"], "nothing, right", 0)
        rank = next((at for at, node in enumerate(found, start=1) if node in item["expected"]), 0)
        if not rank:
            return (["leads"], "only a lead", 0) if any(n["id"] in item["expected"] for n in done.leads) else ([], "MISS", 0)
        return [name for name, last in PLACES.items() if rank <= last], f"rank {rank}", rank

    scores = []
    for tested in sets:
        totals = {how: dict.fromkeys(COUNTS, 0) for how in indexes}
        details = []
        answers = []  # of the search as it is, for each question
        for item in tested.questions:
            shown = {}
            for how in indexes:
                names, shown[how], rank = right(item, how)
                for name in names:
                    totals[how][name] += 1
                if how == "aligned":
                    answers.append((item, names, rank, shown[how]))
            details.append(f"plain={shown['plain']} bare={shown['bare']} passed={shown['passed']} aligned={shown['aligned']} Q={item['question']}")
        missed = {name for name, least in tested.floor.items() if totals["aligned"][name] < least}
        below = tuple(f"{name} {totals['aligned'][name]} < {least}" for name, least in tested.floor.items() if name in missed)
        lost = tuple(line for item, names, rank, said in answers if (line := _lost(item, missed, names, rank, said)))
        scores.append(SetScore(
            name=tested.name,
            answerable=sum(bool(q.get("expected")) for q in tested.questions),
            empty=sum(q.get("expected") == [] for q in tested.questions),
            citing=sum("expected_citations" in q for q in tested.questions),
            aligned=totals["aligned"], passed=totals["passed"], bare=totals["bare"], plain=totals["plain"], details=tuple(details), below=below, lost=lost,
        ))
    return scores
