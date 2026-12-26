"""For record.py, check.py and eval.py: what is written by hand is asked its question, and what is not linked is said."""

from __future__ import annotations

import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kagkit.adapters.cache.passing_folder import passing_folder
from kagkit.adapters.program import as_commands_for
from kagkit.adapters.questions_file import QUESTIONS_FILE, QuestionsFile
from kagkit.application.hygiene_uc import LACKS, linking
from kagkit.application.linked_uc import ASKED_MOST, as_if_reviewed, places_found, sharing_a_word, with_answers, words_nowhere
from kagkit.application.words_uc import waiting_words
from kagkit.domain.derived import is_searchable
from kagkit.domain.model import Rows
from kagkit.domain.redaction import mask_values
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.told import one_line
from scripts._wiring import REPO_ROOT, make_evidence_adapters, make_view

if TYPE_CHECKING:
    from kagkit.ports.protocols import KeptQuestions
    from scripts._wiring import KBContext

NOT_FIRST = 6  # the exit code: the row is stored, and its question finds another one first
WAITS = 7  # the exit code: the row is stored, and its question finds it first once a review has passed its words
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
    """What check.py says of the items written by hand: how many are not linked, how many wait for a review of their
    words, and kept questions of rows that are gone."""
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
    if found.waiting:
        out.append(f"NOTE linked: {len(found.waiting)} of {found.written} items written by hand wait only for the review of their words: "
                   f"{_review_command(ctx, found.waiting[:IDS_SHOWN])}" + (", then the same for the others" if len(found.waiting) > IDS_SHOWN else ""))
    there = {str(n["id"]) for n in rows.table("node")}
    if gone := sorted({i for q in questions for i in q["expected"]} - there):
        out.append(f"WARN linked: {QUESTIONS_FILE} expects rows that are not there (deleted or renamed): {_some(gone)}")
    return [one_line(mask_values(line)) for line in out]


def _some(ids: list[str]) -> str:
    return ", ".join(ids[:IDS_SHOWN]) + (", ..." if len(ids) > IDS_SHOWN else "")


def _review_command(ctx: KBContext, ids: Collection[str]) -> str:
    """The command that hands a reviewer the words of these rows."""
    command = f"uv run scripts/words.py --kb {quoted(str(ctx.kb_dir))} --review"
    for node in ids:
        command += f" --row {quoted(node)}"
    return as_commands_for(REPO_ROOT, command) + in_powershell(*ids)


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
    was = [q.get("first") for q in live]
    places = _ask(ctx, rows, live)
    for at, (entry, ids) in enumerate(zip(live, places)):
        if at < len(new):
            _say_place(rows, entry, ids, nodes)
        elif was[at] and not entry["first"]:
            wanted = " or ".join(entry["expected"])
            why = "it waits for the review of the words" if entry.get("waits") else "it is marked as not linked"
            _said(f"note record the question {entry['question']!r} no longer finds {wanted} first; {why}")
    if len(others) > ASKED_MOST:
        _said(f"note record {len(others) - ASKED_MOST} more kept questions share a word with what was written and were not "
              "asked; eval.py asks all of them")
    kept = _keep(ctx, live)
    lacking = linking(rows, ctx.pack, kept).lacking
    for node in asked:
        if rest := [lack for lack in lacking.get(node, ()) if lack != LACKS[-1]]:
            _said(f"note record {node} is stored but not linked: {', '.join(rest)}", to=sys.stderr)
    _say_waiting(ctx, rows, [entry for entry in new if entry.get("waits")], places)
    if any(not entry["first"] and not entry.get("waits") for entry in new):
        return NOT_FIRST
    return WAITS if any(entry.get("waits") for entry in new) else 0


def ask_waiting(ctx: KBContext) -> None:
    """After a review of words: the kept questions that waited for it are asked again."""
    rows = _rows(ctx)
    nodes = {str(n["id"]): n for n in rows.table("node")}
    live = [dict(q) for q in questions_of(ctx).read() if q.get("waits") and nodes.keys() & set(q["expected"])]
    if not live:
        return
    places = _ask(ctx, rows, live)
    for entry, ids in zip(live, places):
        _say_place(rows, entry, ids, nodes)
    _keep(ctx, live)
    _say_waiting(ctx, rows, [entry for entry in live if entry.get("waits")], places)


def _ask(ctx: KBContext, rows: Rows, live: list[dict[str, Any]]) -> list[list[str]]:
    """Asks every entry and marks it: `first`, or `waits` when it would be first once a review passed the words of its
    row. The places that the search gives now, for each."""
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        uids = unit.uids()
    with passing_folder("kag-view-") as folder:
        stores = make_view(ctx.cfg, ctx.kb_dir, Path(folder))[0]  # as for query.py: a copy of the living database takes in what differs

        def ask(of: Rows, entries: list[dict[str, Any]], part: str) -> list[list[str]]:
            return places_found(
                fs=ctx.fs, codec=ctx.codec, clock=ctx.clock, pack=ctx.pack, evidence_adapters=make_evidence_adapters(ctx.kb_dir),
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), rows=of, uids=uids, store=stores(part),
                questions=[q["question"] for q in entries])

        places = ask(rows, live, "full")
        for entry, ids in zip(live, places):
            entry["first"] = bool(ids) and ids[0] in entry["expected"]
            entry.pop("waits", None)
        unfirst = [entry for entry in live if not entry["first"]]
        if waiting := waiting_words(rows, [i for entry in unfirst for i in entry["expected"]]):
            for entry, ids in zip(unfirst, ask(as_if_reviewed(rows, waiting), unfirst, "current")):  # begins as a copy of "full"
                if ids and ids[0] in entry["expected"] and ids[0] in waiting:
                    entry["waits"] = True
    return places


def _keep(ctx: KBContext, asked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    store = questions_of(ctx)
    with ctx.codec.change(str(ctx.dump_dir)):  # the lock of the rows: what another write kept meanwhile stays
        kept = with_answers(store.read(), asked)
        store.keep(kept)
    return kept


def _say_place(rows: Rows, entry: Mapping[str, Any], ids: list[str], nodes: Mapping[str, Mapping[str, Any]]) -> None:
    """What came of one question; an entry that waits for a review is said with the others that do."""
    question, node = entry["question"], entry["expected"][0]
    if entry["first"]:
        _said(f"ok record asked {question!r}: {node} came first")
        return
    if entry.get("waits"):
        return
    came = f"{ids[0]} ({nodes[ids[0]]['label']}) came first" if ids and ids[0] in nodes else "nothing was found"
    place = f"place {ids.index(node) + 1}" if node in ids else "it was not found"
    nowhere = words_nowhere(rows, node, question)
    why = (f"Words of the question that stand nowhere in its name, summary or --say: {', '.join(nowhere)}" if nowhere
           else "Its name, summary or --say holds every word of the question, the other row holds them better")
    _said(f"FAIL record asked {question!r}: {came}; {node}: {place}. The row is stored and marked as not linked. {why}. "
          "Write the words of the question into its name or summary and run the same call again", to=sys.stderr)


def _say_waiting(ctx: KBContext, rows: Rows, waiting: list[dict[str, Any]], places: list[list[str]]) -> None:
    """One message for all rows that wait, so that one review takes all their words."""
    if not waiting:
        return
    ids = list(dict.fromkeys(entry["expected"][0] for entry in waiting))
    count = sum(len(words) for words in waiting_words(rows, ids).values())
    lead = "" if any(i in found for found in places for i in ids) else ", and until then only shown as a lead"
    _said(f"WAIT record {count} words wait for a review: {', '.join(ids)} would come first once it passed them, "
          f"and not before{lead}. Hand them to kb-reviewer, not judging them yourself: {_review_command(ctx, ids)}; "
          "store its verdicts with words.py --judge, which asks the question again", to=sys.stderr)
