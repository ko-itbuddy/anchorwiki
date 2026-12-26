"""For record.py, check.py and eval.py: what is written by hand is asked its question, and what is not linked is said."""

from __future__ import annotations

import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kagkit.adapters.cache.passing_folder import passing_folder
from kagkit.adapters.questions_file import QUESTIONS_FILE, QuestionsFile
from kagkit.adapters.store.sqlite_store import SqliteStore
from kagkit.application.hygiene_uc import LACKS, linking
from kagkit.application.linked_uc import ASKED_MOST, places_found, sharing_a_word, with_answers
from kagkit.domain.derived import is_searchable
from kagkit.domain.model import Rows
from kagkit.domain.redaction import mask_values
from kagkit.domain.told import one_line
from scripts._wiring import make_evidence_adapters

if TYPE_CHECKING:
    from kagkit.ports.protocols import KeptQuestions
    from scripts._wiring import KBContext

NOT_FIRST = 6  # the exit code: the row is stored, and its question finds another one first
IDS_SHOWN = 5


def questions_of(ctx: KBContext) -> KeptQuestions:
    return QuestionsFile(ctx.kb_dir)


def _said(text: str, *, to=None) -> None:
    print(one_line(mask_values(text)), file=to or sys.stdout)


def _rows(ctx: KBContext) -> Rows:
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        return unit.everything()


def tell_not_linked(ctx: KBContext, ids: Collection[str]) -> None:
    """A note on stderr for each of these rows that is written by hand and not linked; the write stands."""
    try:
        lacking = linking(_rows(ctx), ctx.pack, questions_of(ctx).read()).lacking
    except ValueError as exc:
        _said(f"note record {exc}", to=sys.stderr)
        return
    for node in ids:
        if node in lacking:
            _said(f"note record {node} is stored but not linked: {', '.join(lacking[node])}. Give the same call one of "
                  "--to, --from or --alone, and --say and --ask", to=sys.stderr)


def linked_lines(ctx: KBContext, rows: Rows) -> list[str]:
    """What check.py says of the items written by hand: how many are not linked, and kept questions of rows that are gone."""
    try:
        questions = questions_of(ctx).read()
    except ValueError as exc:
        return [f"WARN linked: {one_line(mask_values(str(exc)))}"]
    out = []
    found = linking(rows, ctx.pack, questions)
    if found.lacking:
        counts = ", ".join(f"{lack} {n}" for lack in LACKS if (n := sum(lack in lacks for lacks in found.lacking.values())))
        out.append(f"NOTE linked: {len(found.lacking)} of {found.written} items written by hand are not linked, "
                   f"items taken over by import_items.py counted too ({counts}): {_some(list(found.lacking))}")
    there = {str(n["id"]) for n in rows.table("node")}
    if gone := sorted({i for q in questions for i in q["expected"]} - there):
        out.append(f"WARN linked: {QUESTIONS_FILE} expects rows that are not there (deleted or renamed): {_some(gone)}")
    return [one_line(mask_values(line)) for line in out]


def _some(ids: list[str]) -> str:
    return ", ".join(ids[:IDS_SHOWN]) + (", ..." if len(ids) > IDS_SHOWN else "")


def ask_and_keep(ctx: KBContext, asked: Mapping[str, tuple[str, str]], words: str = "") -> int:
    """`asked`: node id -> (its question, why it has no relation). Asks these, and the kept ones that share a word with
    what was written (`words` and the names of the asked rows), keeps what came of it, and says it; the exit code."""
    rows, store = _rows(ctx), questions_of(ctx)
    nodes = {str(n["id"]): n for n in rows.table("node")}
    kept = store.read()
    new: list[dict[str, Any]] = []
    for node, (question, alone) in asked.items():
        if node not in nodes or not is_searchable(nodes[node], ctx.pack):
            _said(f"note record {node} was not asked {question!r}: a search never offers a row like it", to=sys.stderr)
            continue
        new.append({"question": question, "expected": [node], "first": False, **({"alone": alone} if alone else {})})
    written = " ".join([words, *(str(nodes[node]["label"]) for node in asked if node in nodes)])
    keys = {(q["question"], tuple(q["expected"])) for q in new}
    others = sharing_a_word([q for q in kept if (q["question"], tuple(q["expected"])) not in keys
                             and nodes.keys() & set(q["expected"])], written)
    live = new + [dict(q) for q in others[:ASKED_MOST]]
    with passing_folder("kag-view-") as folder:
        places = places_found(
            fs=ctx.fs, codec=ctx.codec, clock=ctx.clock, pack=ctx.pack, evidence_adapters=make_evidence_adapters(ctx.kb_dir),
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), rows=rows, store=SqliteStore(str(Path(folder) / "linked.db")),
            questions=[q["question"] for q in live])
    code = 0
    for at, (entry, ids) in enumerate(zip(live, places)):
        was, entry["first"] = entry.get("first"), bool(ids) and ids[0] in entry["expected"]
        if at < len(new):
            code = _say_place(entry, ids, nodes) or code
        elif was and not entry["first"]:
            wanted = " or ".join(entry["expected"])
            _said(f"note record the question {entry['question']!r} no longer finds {wanted} first; it is marked as not linked")
    if len(others) > ASKED_MOST:
        _said(f"note record {len(others) - ASKED_MOST} more kept questions share a word with what was written and were not "
              "asked; eval.py asks all of them")
    with ctx.codec.change(str(ctx.dump_dir)):  # the lock of the rows: what another write kept meanwhile stays
        kept = with_answers(store.read(), live)
        store.keep(kept)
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
    _said(f"FAIL record asked {question!r}: {came}; {node}: {place}. The row is stored and marked as not linked. The words of "
          "--say count only after a review passed them (words.py --review and --judge, by another than who wrote them). To be "
          "first now, write the words of the question into its name or summary and run the same call again", to=sys.stderr)
    return NOT_FIRST
