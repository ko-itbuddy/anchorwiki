"""For record.py, check.py and eval.py: what is written by hand is asked its question, and what is not linked is said."""

from __future__ import annotations

import sys
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gungye_wiki.adapters.cache.passing_folder import passing_folder
from gungye_wiki.adapters.program import as_commands_for
from gungye_wiki.adapters.questions_file import QUESTIONS_FILE, QuestionsFile
from gungye_wiki.application.hygiene_uc import LACKS, asks_for_links, is_record, linking
from gungye_wiki.application.linked_uc import ASKED_MOST, as_if_reviewed, items_by_words, places_found, sharing_a_word, with_answers, words_nowhere
from gungye_wiki.application.words_uc import waiting_words
from gungye_wiki.domain.alignment import content_words
from gungye_wiki.domain.derived import is_searchable
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.row_uids import Key
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.told import one_line
from scripts._wiring import REPO_ROOT, make_evidence_adapters, make_view

if TYPE_CHECKING:
    from gungye_wiki.ports.protocols import KeptQuestions
    from scripts._wiring import KBContext

NOT_FIRST = 6  # the exit code: the row is stored, and its question finds another one first
WAITS = 7  # the exit code: the row is stored, and its question finds it first once a review has passed its words
IDS_SHOWN = 5
NOT_LINKED = 2  # nothing is written: a neighbour, everyday words or a question is missing
_WAY = {  # what a node lacks -> (the option of a call, the part of a line of `many`) that gives it
    LACKS[1]: ("--say '<a word people use for it>; <another>'", '"say": "<a word people use for it>; <another>"'),
    LACKS[2]: ("--ask '<a question that it answers, from one who does not know its name>'", '"ask": "<that question>"'),
}

Written = tuple[int, str, Mapping[str, str], bool]  # line, node id, what was said of it, whether it is stored for the first time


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
                   f"items taken over by import_items.py and read_documents.py counted too ({counts}): {_some(list(found.lacking))}")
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


def refusals(ctx: KBContext, rows: Rows, uids: Mapping[Key, int], written: Sequence[Written], parts: bool) -> tuple[dict[int, str], int]:
    """Why a new node written by hand may not be stored: line -> why, and the exit code. One that is stored already is
    written again whatever it lacks. `rows` are those the write would leave, nothing of it kept yet. `parts`: said with
    the parts of a line of `many`, not with the options of a call."""
    first_time = {node for _, node, _, is_new in written if is_new}
    asked = [{"question": said["ask"], "expected": [node], "first": True, **({"alone": said["alone"]} if said.get("alone") else {})}
             for _, node, said, _ in written if said.get("ask")]
    # A question kept under a new id is left from a row that is gone: it does not count for this one.
    kept = [q for q in questions_of(ctx).read() if not first_time & set(q["expected"])]
    lacking = linking(rows, ctx.pack, [*kept, *asked]).lacking
    out = {}
    for line, node, _, is_new in written:
        if is_new and (lacks := [lack for lack in lacking.get(node, ()) if lack != LACKS[-1]]):
            out[line] = _how_to_link(ctx, rows, uids, node, lacks, parts)
    if out:
        return out, NOT_LINKED
    nodes = {str(n["id"]): n for n in rows.table("node")}
    new = [(line, node, said["ask"]) for line, node, said, is_new in written
           if is_new and said.get("ask") and asks_for_links(nodes[node], ctx.pack)]
    if not new:
        return {}, 0
    entries = [{"question": question, "expected": [node], "first": False} for _, node, question in new]
    for (line, node, question), entry, ids in zip(new, entries, _ask(ctx, rows, entries, uids)):
        if not entry["first"] and not entry.get("waits"):
            out[line] = one_line(mask_values(_instead(rows, question, node, ids, nodes, "Nothing was written")))
    return out, NOT_FIRST if out else 0


def _how_to_link(ctx: KBContext, rows: Rows, uids: Mapping[Key, int], node: str, lacks: list[str], parts: bool) -> str:
    """The one message of a node that would not be linked: what it lacks, and what to add, filled in for it."""
    row = rows.get("node", (node,)) or {}
    add = [_neighbour(ctx, rows, uids, row, parts)] if LACKS[0] in lacks else []
    add += [_WAY[lack][parts] for lack in lacks if lack in _WAY]
    head = f"{node} ({row.get('label')}) is not stored: {', '.join(lacks)}. Nothing was written. Add to the same {'line' if parts else 'call'}:"
    return "\n".join([one_line(mask_values(head)), *(f"  {one_line(mask_values(line))}" for line in add)])


def _neighbour(ctx: KBContext, rows: Rows, uids: Mapping[Key, int], row: Mapping[str, Any], parts: bool) -> str:
    """How to give the node a neighbour, with items that the usual search finds for its name and summary."""
    node = str(row.get("id"))
    others = {str(n["id"]) for n in rows.table("node") if str(n["id"]) != node and is_searchable(n, ctx.pack) and not is_record(n, ctx.pack)}
    if not others:
        first = "because it is the first item of this wiki"
        return f'"alone": "{first}"' if parts else f"--alone '{first}'"
    words = content_words(f"{row.get('label') or ''} {row.get('summary') or ''}")
    with passing_folder("kag-view-") as folder:  # the rows at hand: the built search database may be older, or not there
        store = make_view(ctx.cfg, ctx.kb_dir, Path(folder))[0]("near")
        near = [found for found in items_by_words(rows=rows, pack=ctx.pack, uids=uids, store=store, words=words, limit=IDS_SHOWN) if found in others][:3]
    beside = f" (items found by its words: {', '.join(map(quoted, near))})" if near else ""
    if parts:
        return (f'a line of table edge that joins it to an item{beside}: '
                f'"row": {{"src": "{node}", "rel": "<relation>", "dst": "<id>", ...}}; no relation fits: "alone": "because <why>"')
    command = f"uv run scripts/record.py relations --between {quoted(node)} '<id>' --kb {quoted(str(ctx.kb_dir))}"
    return (f"--to '<relation>' '<id>' or --from{beside}; which relation: {as_commands_for(REPO_ROOT, command)}"
            f"{in_powershell(node)}; no relation fits: --alone 'because <why>'")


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
        if is_record(nodes[node], ctx.pack):
            _said(f"note record {node} was not asked {question!r}: rows of its type are looked up by their fields", to=sys.stderr)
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


def _ask(ctx: KBContext, rows: Rows, live: list[dict[str, Any]], uids: Mapping[Key, int] | None = None) -> list[list[str]]:
    """Asks every entry and marks it: `first`, or `waits` when it would be first once a review passed the words of its
    row. The places that the search gives now, for each."""
    if uids is None:  # a write that is open gives its own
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
    _said("FAIL record " + _instead(rows, question, node, ids, nodes, "The row is stored and marked as not linked"), to=sys.stderr)


def _instead(rows: Rows, question: str, node: str, ids: list[str], nodes: Mapping[str, Mapping[str, Any]], so: str) -> str:
    """What came first where `node` should have, why, and what to do about it. `so`: what that meant for the row."""
    came = f"{ids[0]} ({nodes[ids[0]]['label']}) came first" if ids and ids[0] in nodes else "nothing was found"
    place = f"place {ids.index(node) + 1}" if node in ids else "it was not found"
    nowhere = words_nowhere(rows, node, question)
    why = (f"Words of the question that stand nowhere in its name, summary or --say: {', '.join(nowhere)}" if nowhere
           else "Its name, summary or --say holds every word of the question, the other row holds them better")
    return (f"asked {question!r}: {came}; {node}: {place}. {so}. {why}. "
            "Write the words of the question into its name or summary and run the same call again")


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
