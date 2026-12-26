"""The questions kept with the items that were written by hand, and asking them of the usual search.

They are an ordinary question set, QUESTIONS_FILE beside the KB folder, so `eval.py` runs them as they are. `path` is
that file."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from kagkit.application.eval_uc import parse_set, question_plan
from kagkit.application.query_uc import execute_query
from kagkit.domain.decision import refuted_directly, standing
from kagkit.domain.grouping import without_calculated
from kagkit.domain.model import Rows
from kagkit.domain.pack_schema import Pack
from kagkit.domain.refuted import without_refuted
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, KnowledgeStore, WorkspaceFS

QUESTIONS_FILE = "eval.linked.json"
_ABOUT = ("The question asked of each item that was written by hand. `first`: the item came first when it was asked last. "
          "`alone`: why it has no relation. Written by record.py; eval.py runs it.")


def kept_questions(fs: WorkspaceFS, path: str) -> list[dict[str, Any]]:
    """The kept questions; ValueError when the file cannot be read as a question set."""
    if not fs.exists(path):
        return []
    try:
        data = json.loads(fs.read_text(path))
    except (ValueError, OSError) as exc:
        raise ValueError(f"{QUESTIONS_FILE} cannot be read ({type(exc).__name__}); set it right first") from None
    return [dict(q) for q in parse_set(QUESTIONS_FILE, data).questions]


def keep_questions(fs: WorkspaceFS, path: str, questions: Sequence[dict[str, Any]]) -> None:
    """In the order of the items, so two machines that add to the file seldom touch the same lines."""
    ordered = sorted(questions, key=lambda q: (q["expected"], q["question"]))
    fs.write_json(path, {"about": _ABOUT, "questions": ordered})


def places_found(
    *, fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str, dump_dir: str, rows: Rows, store: KnowledgeStore, questions: Sequence[str],
) -> list[list[str]]:
    """For each question the ids that the usual search gives, the first one first. `store` is filled with `rows`."""
    shown = without_calculated(without_refuted(rows), pack)
    store.rebuild(shown, pack, "linked")
    decisions = standing(shown, pack, refuted=refuted_directly(shown))
    out = []
    for question in questions:
        done = execute_query(
            fs=fs, codec=codec, store=store, clock=clock, pack=pack, evidence_adapters=evidence_adapters,
            decisions=decisions, kb_dir=kb_dir, dump_dir=dump_dir, plan=question_plan(question, False),
            use_alignment=True, check_store_fresh=False, superseded={},
        )
        out.append([str(n["id"]) for n in done.bundle["s1"]["items"]] if done.ok else [])
    return out
