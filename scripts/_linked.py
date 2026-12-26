"""For record.py and check.py: what is written by hand is asked its question, and what is not linked is said."""

from __future__ import annotations

import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kagkit.adapters.cache.passing_folder import passing_folder
from kagkit.adapters.store.sqlite_store import SqliteStore
from kagkit.application.hygiene_uc import LACKS, linking
from kagkit.application.linked_uc import QUESTIONS_FILE, keep_questions, kept_questions, places_found
from kagkit.domain.derived import is_searchable
from kagkit.domain.model import Rows
from kagkit.domain.redaction import mask_values
from kagkit.domain.told import one_line
from scripts._wiring import make_evidence_adapters

if TYPE_CHECKING:
    from scripts._wiring import KBContext

NOT_FIRST = 3  # the exit code: the row is stored, and its question finds another one first
IDS_SHOWN = 5


def _said(text: str, *, to=None) -> None:
    print(one_line(mask_values(text)), file=to or sys.stdout)


def questions_of(ctx: KBContext) -> str:
    """The file of the kept questions, beside the KB folder, where eval.py looks for question sets."""
    return str(ctx.kb_dir.parent / QUESTIONS_FILE)


def _rows(ctx: KBContext) -> Rows:
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        return unit.everything()


def tell_not_linked(ctx: KBContext, ids: Collection[str]) -> None:
    """A note on stderr for each of these rows that is written by hand and not linked; the write stands."""
    try:
        lacking = linking(_rows(ctx), ctx.pack, kept_questions(ctx.fs, questions_of(ctx))).lacking
    except ValueError as exc:
        _said(f"note record {exc}", to=sys.stderr)
        return
    for node in ids:
        if node in lacking:
            _said(f"note record {node} is stored but not linked: {', '.join(lacking[node])}. Give the same call one of "
                  "--to, --from or --alone, and --say and --ask", to=sys.stderr)


def linked_line(ctx: KBContext, rows: Rows) -> str:
    """What check.py says of the items written by hand, or "" when all are linked."""
    try:
        questions = kept_questions(ctx.fs, questions_of(ctx))
    except ValueError as exc:
        return f"WARN linked: {one_line(mask_values(str(exc)))}"
    found = linking(rows, ctx.pack, questions)
    if not found.lacking:
        return ""
    counts = ", ".join(f"{lack} {n}" for lack in LACKS if (n := sum(lack in lacks for lacks in found.lacking.values())))
    ids = ", ".join(list(found.lacking)[:IDS_SHOWN]) + (", ..." if len(found.lacking) > IDS_SHOWN else "")
    return one_line(mask_values(
        f"NOTE linked: {len(found.lacking)} of {found.written} items written by hand are not linked ({counts}): {ids}"))


def ask_and_keep(ctx: KBContext, asked: Mapping[str, tuple[str, str]]) -> int:
    """`asked`: node id -> (its question, why it has no relation). Asks these and the kept ones, keeps what came of it,
    and says it; the exit code."""
    rows, kb_dir = _rows(ctx), str(ctx.kb_dir)
    nodes = {str(n["id"]): n for n in rows.table("node")}
    kept = kept_questions(ctx.fs, questions_of(ctx))
    new: list[dict[str, Any]] = []
    for node, (question, alone) in asked.items():
        if node not in nodes or not is_searchable(nodes[node], ctx.pack):
            _said(f"note record {node} was not asked {question!r}: a search never offers a row like it", to=sys.stderr)
            continue
        entry: dict[str, Any] = {"question": question, "expected": [node], "first": False, **({"alone": alone} if alone else {})}
        kept = [q for q in kept if (q["question"], q.get("expected")) != (question, [node])] + [entry]
        new.append(entry)
    live = [q for q in kept if nodes.keys() & set(q.get("expected", ()))]
    with passing_folder("kag-view-") as folder:
        places = places_found(
            fs=ctx.fs, codec=ctx.codec, clock=ctx.clock, pack=ctx.pack, evidence_adapters=make_evidence_adapters(ctx.kb_dir),
            kb_dir=kb_dir, dump_dir=str(ctx.dump_dir), rows=rows, store=SqliteStore(str(Path(folder) / "linked.db")),
            questions=[q["question"] for q in live])
    code = 0
    for entry, ids in zip(live, places):
        was, entry["first"] = entry.get("first"), bool(ids) and ids[0] in entry["expected"]
        if any(entry is one for one in new):
            code = _say_place(entry, ids, nodes) or code
        elif was and not entry["first"]:
            wanted = " or ".join(entry["expected"])
            _said(f"note record the question {entry['question']!r} no longer finds {wanted} first; it is marked as not linked")
    keep_questions(ctx.fs, questions_of(ctx), kept)
    lacking = linking(rows, ctx.pack, kept).lacking
    for node in asked:
        if rest := [lack for lack in lacking.get(node, ()) if lack != LACKS[-1]]:
            _said(f"note record {node} is stored but not linked: {', '.join(rest)}", to=sys.stderr)
    return code


def _say_place(entry: Mapping[str, Any], ids: list[str], nodes: Mapping[str, Mapping[str, Any]]) -> int:
    question, node = entry["question"], entry["expected"][0]
    if entry["first"]:
        _said(f"ok record asked {question!r}: {node} came first")
        return 0
    came = f"{ids[0]} ({nodes[ids[0]]['label']}) came first" if ids and ids[0] in nodes else "nothing was found"
    place = f"place {ids.index(node) + 1}" if node in ids else "it was not found"
    _said(f"FAIL record asked {question!r}: {came}; {node}: {place}. The row is stored and marked as not linked. Write "
          "the words of the question into its name or summary (and --say), run the same call again, and it is asked again", to=sys.stderr)
    return NOT_FIRST
