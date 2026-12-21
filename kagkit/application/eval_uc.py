"""Evaluation use case: run eval.json with and without term alignment."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kagkit.application.query_uc import execute_query
from kagkit.domain.logical_form import PlanStep, QueryPlan
from kagkit.domain.pack_schema import Pack
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, KnowledgeStore, WorkspaceFS


@dataclass(frozen=True)
class EvalOutcome:
    ok: bool
    total: int
    hits_plain: int
    hits_aligned: int
    details: list[str]
    error: str = ""


def run_eval(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str,
    dump_dir: str,
    eval_items: list[dict[str, Any]],
) -> EvalOutcome:
    if not eval_items:
        return EvalOutcome(
            ok=False,
            total=0,
            hits_plain=0,
            hits_aligned=0,
            details=[],
            error="empty input: eval.json has zero questions",
        )

    hits_plain = 0
    hits_aligned = 0
    details: list[str] = []

    for item in eval_items:
        q = str(item["question"])
        expected = [str(e) for e in item.get("expected_citations", [])]
        plan = QueryPlan(
            question=q,
            steps=(
                PlanStep(op="Seed", args={"text": q, "limit": 10}, out="s1"),
                PlanStep(op="Expand", args={"var": "s1", "dir": "both", "depth": 1}, out="s2"),
                PlanStep(op="Chunks", args={"var": "s2"}, out="s3"),
                PlanStep(op="Output", args={"vars": ["s1", "s2", "s3"]}, out="out"),
            ),
        )
        res_plain = execute_query(
            fs=fs,
            codec=codec,
            store=store,
            clock=clock,
            pack=pack,
            evidence_adapters=evidence_adapters,
            kb_dir=kb_dir,
            dump_dir=dump_dir,
            plan=plan,
            use_alignment=False,
            check_store_fresh=False,
        )
        res_aligned = execute_query(
            fs=fs,
            codec=codec,
            store=store,
            clock=clock,
            pack=pack,
            evidence_adapters=evidence_adapters,
            kb_dir=kb_dir,
            dump_dir=dump_dir,
            plan=plan,
            use_alignment=True,
            check_store_fresh=False,
        )
        plain_text = "\n".join(res_plain.citations)
        aligned_text = "\n".join(res_aligned.citations)
        p_hit = bool(expected) and all(exp in plain_text for exp in expected)
        a_hit = bool(expected) and all(exp in aligned_text for exp in expected)
        if p_hit:
            hits_plain += 1
        if a_hit:
            hits_aligned += 1
        details.append(f"plain={'HIT' if p_hit else 'MISS'} aligned={'HIT' if a_hit else 'MISS'} Q={q}")

    return EvalOutcome(
        ok=True,
        total=len(eval_items),
        hits_plain=hits_plain,
        hits_aligned=hits_aligned,
        details=details,
    )
