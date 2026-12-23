"""Pure logical-form plan schema and default plan builder."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

VALID_OPERATORS: frozenset[str] = frozenset(
    {
        "Seed",
        "Expand",
        "Path",
        "Chunks",
        "Filter",
        "Sort",
        "Count",
        "Source",
        "Drift",
        "Output",
    }
)


@dataclass(frozen=True)
class PlanStep:
    op: str
    args: dict[str, Any] = field(default_factory=dict)
    out: str = ""


@dataclass(frozen=True)
class QueryPlan:
    question: str
    steps: tuple[PlanStep, ...]


def parse_plan(data: dict[str, Any], *, max_steps: int = 12) -> QueryPlan:
    """Validate logical-form JSON plan against allowed operators, variables, and budgets."""
    if not isinstance(data, dict):
        raise ValueError("plan must be a JSON object")
    question = str(data.get("question", ""))
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ValueError("plan.steps must be a non-empty list")
    if len(raw_steps) > max_steps:
        raise ValueError(f"plan has {len(raw_steps)} steps, exceeding budget max_steps={max_steps}")

    defined_vars: set[str] = set()
    steps: list[PlanStep] = []
    for idx, raw in enumerate(raw_steps, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"step {idx} must be an object")
        op = str(raw.get("op", ""))
        if op not in VALID_OPERATORS:
            raise ValueError(f"step {idx}: unknown operator {op!r}")
        args = raw.get("args", {})
        if not isinstance(args, dict):
            raise ValueError(f"step {idx}: args must be an object")
        out = str(raw.get("out", f"s{idx}"))

        # Validate variable references (`var` and `Output.vars` must be defined vars;
        # `Path` endpoints `a`/`b` may be either a defined var or a literal node ID).
        if "var" in args:
            vname = str(args["var"])
            if vname not in defined_vars:
                raise ValueError(f"step {idx} ({op}): unknown variable {vname!r}")
        if op == "Path":
            for ref_key in ("a", "b"):
                if ref_key not in args or not str(args[ref_key]).strip():
                    raise ValueError(f"step {idx} (Path): missing endpoint {ref_key!r}")
        if op == "Output" and "vars" in args:
            if not isinstance(args["vars"], list):
                raise ValueError(f"step {idx} (Output): vars must be a list")
            for vname in args["vars"]:
                if str(vname) not in defined_vars:
                    raise ValueError(f"step {idx} (Output): unknown variable {vname!r}")
        if op == "Expand":
            depth = int(args.get("depth", 1))
            if depth < 0 or depth > 2:
                raise ValueError(f"step {idx} (Expand): depth must be <= 2, got {depth}")
        if op == "Path":
            max_hops = int(args.get("max", 4))
            if max_hops < 1 or max_hops > 4:
                raise ValueError(f"step {idx} (Path): max must be <= 4, got {max_hops}")

        defined_vars.add(out)
        steps.append(PlanStep(op=op, args=dict(args), out=out))

    return QueryPlan(question=question, steps=tuple(steps))


def list_plan() -> QueryPlan:
    """Without a question: what the filter leaves, with the text of the first rows."""
    return QueryPlan(question="", steps=(
        PlanStep(op="Seed", args={"text": ""}, out="s1"),
        PlanStep(op="Source", args={"var": "s1", "context": 5}, out="s2"),
        PlanStep(op="Output", args={"vars": ["s1", "s2"]}, out="out"),
    ))


def default_plan(question: str) -> QueryPlan:
    """Default query plan: Seed -> Expand(2) -> Chunks -> Source(top 5) -> Output."""
    return QueryPlan(
        question=question,
        steps=(
            PlanStep(op="Seed", args={"text": question, "limit": 10}, out="s1"),
            PlanStep(op="Expand", args={"var": "s1", "dir": "both", "depth": 2}, out="s2"),
            PlanStep(op="Chunks", args={"var": "s2"}, out="s3"),
            PlanStep(op="Source", args={"var": "s1", "context": 5}, out="s4"),
            PlanStep(op="Output", args={"vars": ["s1", "s2", "s3", "s4"]}, out="out"),
        ),
    )
