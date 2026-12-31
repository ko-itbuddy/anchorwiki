"""Turn the lines of a work log into rows. The day's file is the source: a row says what its line says."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.ingest_uc import IngestOutcome, chunk_rows
from gungye_wiki.application.log_commits_uc import AWAY, FOUND, UNKNOWN, Look
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.log_lines import (
    DONE,
    GIT,
    RELATIONS,
    TYPES,
    Day,
    Drawn,
    Line,
    Wrong,
    cited_by,
    conflict_line,
    draw,
    fitting,
    is_day,
    read_day,
    said_by,
    with_ids,
)
from gungye_wiki.domain.log_review import is_line, why_no_ai
from gungye_wiki.domain.model import Change, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.removal import take_out
from gungye_wiki.domain.row_hash import checked_by_person, compute_row_sha256, latest_verdicts, passed_by_person, refuted_by_person, row_key_for_row
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS

LINES = "doc_lines"
SOURCE = "log"  # the name and the folder of a log that nobody registered yet


FIRST_BULK_LINES = 5


class CannotIndex(ValueError):
    """Nothing was written into the knowledge base."""


class NeedsIdWrite(CannotIndex):
    """An existing unnumbered log would get ^id marks on every line; wait for explicit consent."""

    def __init__(self, files: int, lines: int, docs: tuple[str, ...]) -> None:
        super().__init__(
            f"{lines} line(s) across {files} file(s) have no id yet; writing ^id at line ends may break another program reading them"
        )
        self.files, self.lines, self.docs = files, lines, docs


@dataclass(frozen=True)
class Indexed:
    lines: int = 0
    rows: int = 0  # added, or saying something else now
    removed: int = 0
    wrong: tuple[Wrong, ...] = ()
    unread: tuple[str, ...] = ()  # days that are no text
    skipped: tuple[str, ...] = ()  # files that are no day
    new_ids: tuple[tuple[str, int, str], ...] = ()
    gone: tuple[str, ...] = ()  # rows whose line is not there any more
    refused: tuple[str, ...] = ()
    moved: tuple[tuple[str, int, str], ...] = ()  # lines whose commit has another hash now
    alike: tuple[str, ...] = ()  # projects whose names differ only in letter case
    kept: tuple[str, ...] = ()  # ties that a line does not say any more, but that were reviewed

    unnumbered: int = 0

    @property
    def whole(self) -> bool:
        return not (self.wrong or self.unread or self.refused)


@dataclass
class LogFiles:
    texts: dict[str, str] = field(default_factory=dict)
    unread: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def source_of(rows: Rows, pack: Pack) -> dict[str, Any]:
    kinds = [key for key, spec in pack.evidence_kinds.items() if spec.adapter == LINES]
    if not kinds or not {*TYPES, "project", "option"} <= pack.node_types.keys() or not set(RELATIONS) <= pack.rels.keys():
        raise CannotIndex(f"the pack {pack.name!r} has no place for a work log; make a knowledge base of its own with --pack packs/work-log")
    found = [s for s in own_sources(rows.table("source")) if s["kind"] in kinds]
    if len(found) > 1:
        raise CannotIndex(f"there is more than one log: {', '.join(sorted(str(s['name']) for s in found))}; one knowledge base holds one")
    if not found and rows.get("source", (SOURCE,)) is not None:
        raise CannotIndex(f"the source {SOURCE!r} is no log here")
    if found and found[0]["location"] != SOURCE:  # only there is it guarded, and readable by this user alone
        raise CannotIndex(f"a work log lies in the folder {SOURCE!r} of its own knowledge base, and the source {found[0]['name']!r} lies elsewhere")
    return found[0] if found else {"name": SOURCE, "kind": kinds[0], "location": SOURCE, "main_branch": None, "settings_json": "{}"}


def read_log(fs: WorkspaceFS, folder: str, *, may_be_empty: bool = False, only: Collection[str] | None = None) -> LogFiles:
    log = LogFiles()
    for path in fs.list_files(folder) if fs.is_dir(folder) else []:
        name = path.replace("\\", "/").removeprefix(folder.replace("\\", "/").rstrip("/") + "/")
        if name.rpartition("/")[2].startswith("."):
            continue
        if not is_day(name):
            log.skipped.append(mask_values(name))
            continue
        if only is not None and name not in only:
            continue
        try:
            text = fs.read_bytes(path).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            log.unread.append(name)
            continue
        if number := conflict_line(text):
            raise CannotIndex(f"{name}:{number}: a merge left a conflict there; keep the lines of both sides, take its marks out and run this again")
        log.texts[name] = text
    if not (log.texts or log.unread or may_be_empty):
        raise CannotIndex(f"there is no day in {folder}; a day is a file like 2026-12-14.md")
    return log


def _give_ids(
    fs: WorkspaceFS, folder: str, texts: dict[str, str], lines: Iterable[Line], taken: set[str], new_id: Callable[[], str]
) -> list[tuple[str, int, str]]:
    """Write an id into each line that has none, and change `texts` with it."""
    given: list[tuple[str, int, str]] = []
    new: dict[str, dict[int, str]] = {}
    for line in lines:
        if line.line_id:
            continue
        line_id = next((i for _ in range(1000) if (i := new_id()) not in taken), "")
        if not line_id:
            raise CannotIndex("no free id was found for a new line")
        taken.add(line_id)
        new.setdefault(line.doc, {})[line.id_line] = line_id
        given.append((line.doc, line.number, line_id))
    for doc, ids in new.items():
        text = with_ids(texts[doc], ids)
        if not fs.exchange_bytes(fs.join_path(folder, doc), texts[doc].encode("utf-8"), text.encode("utf-8")):
            raise CannotIndex(f"{doc} was changed while it was read; nothing was written into it. Run this again")
        texts[doc] = text
    return given


LookUp = Callable[[list[Line], set[str]], dict[str, Look]]


def _marks(rows: Rows, lines: list[Line], look_up: LookUp | None, today: str) -> tuple[dict[str, dict[str, Any]], list[tuple[str, int, str]]]:
    """What stands in the row of a line by git about its commit. Only this place writes it.

    Found once, it stays with its day where the commit cannot be seen, as long as the line says the same: the clone may lie on
    another computer. A commit that says something else takes it away.
    """
    of_git = [line for line in lines if line.by == GIT and line.type == DONE]
    if not of_git:
        return {}, []
    before: dict[str, dict[str, Any]] = {}
    for line in of_git:
        row = rows.get("node", (line.node,))
        attrs = json.loads(row["attrs_json"] or "{}") if row else {}
        mark = {key: attrs[key] for key in ("commit_seen", "commit_note") if key in attrs}
        if row and mark and (row["label"], row["summary"], attrs) == said_by(line, None, mark):
            before[line.node] = mark
    seen = {node for node, mark in before.items() if "commit_seen" in mark}
    marks: dict[str, dict[str, Any]] = {}
    moved: list[tuple[str, int, str]] = []
    looks = look_up(of_git, seen) if look_up else {}
    for line in of_git:
        look, old = looks.get(line.node, Look(AWAY, "nobody looked for it")), before.get(line.node)
        if look.kind == FOUND:
            marks[line.node] = before[line.node] if line.node in seen else {"commit_seen": today}
            if look.sha:
                moved.append((line.doc, line.number, look.sha))
        elif old and (look.kind == AWAY or look.kind == UNKNOWN and line.node in seen):
            marks[line.node] = old
        else:
            marks[line.node] = {"commit_note": look.why}
    return marks, moved


def _wanted(
    rows: Rows, lines: list[Line], source: dict[str, Any], evidence: dict[str, list[dict[str, Any]]], marks: dict[str, dict[str, Any]]
) -> list[Drawn]:
    """What the lines say, with the grade that the reviews so far leave them."""
    cited = {
        key.removeprefix("node:"): {cited_by(json.loads(e["locator_json"]), json.loads(e["anchor_json"])) for e in items}
        for key, items in evidence.items() if key.startswith("node:project.")}
    name, kind = str(source["name"]), str(source["kind"])
    verdicts, by_person = latest_verdicts(rows), checked_by_person(rows)
    stored = {row_key_for_row(t, r): r for t in ("node", "edge") for r in rows.table(t)}

    def same(item: Drawn) -> bool:
        """Says what is stored, wherever the lines stand by now."""
        key = item.key
        return key in stored and compute_row_sha256(item.table, stored[key], evidence.get(key, [])) == compute_row_sha256(
            item.table, item.row, list(item.evidence))

    # A person's yes belongs to what a line says by itself: that another one ends or corrects it later takes nothing from it.
    passed = passed_by_person(rows)
    alone = [d for line in lines if f"node:{line.node}" in passed for d in draw([line], name, kind, marks=marks, alone=True) if d.row.get("id") == line.node]
    by_itself = {d.row["id"] for d in alone if compute_row_sha256(d.table, d.row, list(d.evidence)) in passed[d.key]}
    reviews: dict[str, list[dict[str, Any]]] = {}
    for review in rows.table("review"):
        reviews.setdefault(str(review["row_key"]), []).append(review)

    def is_refuted(item: Drawn) -> bool:
        """A model refutes only what neither a person nor a commit stands behind."""
        said = verdicts.get(item.key)
        if not said or said["verdict"] != "refuted":
            return False
        return (
            item.row["confidence"] == "heuristic" or refuted_by_person(reviews[item.key], str(said["row_sha256"])) is not None)

    def by_another_ai(item: Drawn) -> bool:
        """That confirms the line itself. What the line ties, replaces or corrects waits for a person."""
        said = verdicts.get(item.key)
        return (said is not None and said["verdict"] == "pass" and is_line(item.table, item.row)
                and not why_no_ai(rows, item.table, item.row, item.evidence))

    lifted: set[str] = by_itself
    refuted: set[str] = set()
    for _ in range(len(lines) + 2):  # what a confirmed line corrects says something else by that, and so on down a chain
        known = [d for d in draw(lines, name, kind, lifted=lifted, refuted=refuted, cited=cited, marks=marks) if d.table == "node" and same(d)]
        gone = {d.row["id"] for d in known if is_refuted(d)}
        now = (by_itself | {d.row["id"] for d in known if d.key in by_person}) - gone, gone
        if now == (lifted, refuted):
            break
        lifted, refuted = now
    result = []
    for item in draw(lines, name, kind, lifted=lifted, refuted=refuted, cited=cited, marks=marks):
        if same(item):
            keep = stored[item.key]["confidence"] == "confirmed" and (
                item.key in by_person or item.row["confidence"] != "heuristic" or by_another_ai(item))
            row = {**item.row, "confidence": "confirmed"} if keep else item.row
            item = Drawn(item.table, row, tuple(evidence.get(item.key, ())))
        result.append(item)
    return result


def refuse_torn(fs: WorkspaceFS, dump_dir: str) -> None:
    if torn := [p for p in fs.list_files(dump_dir, "*.sql") if conflict_line(fs.read_bytes(p).decode("utf-8", "replace"))]:
        name = torn[0].replace("\\", "/").rpartition("/dumps/")[2]
        raise CannotIndex(f"a merge left a conflict in dumps/{name}; nothing was touched. Settle it in git, then run this again")


@locks_dumps
def index_log(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    new_id: Callable[[], str],
    look_up: LookUp | None = None,
    today: str = "",
    assign_missing_ids: bool = True,
    write_ids: bool = False,
    may_be_empty: bool = False,
) -> Indexed:
    """Every readable line of the log becomes its rows; the others are named. The same lines again change nothing.

    `may_be_empty`: no day is no fault, as long as no row came from one. That holds by itself for a log that reads files of lessons."""
    refuse_torn(fs, dump_dir)
    with codec.look(dump_dir) as seen:  # git is asked for much here: the change opens after it
        updated, found = _indexed(
            fs, codec, pack, check_rows, vcs_by_kind, evidence_adapters, seen.everything(), seen.deletions().keys(),
            kb_dir=kb_dir, new_id=new_id, look_up=look_up, today=today, assign_missing_ids=assign_missing_ids, write_ids=write_ids, may_be_empty=may_be_empty)
        mark = seen.mark()
    with codec.change(dump_dir) as unit:
        unit.become(updated, of=mark)
        unit.keep()  # touches only the files whose content changed
    return found


def _indexed(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    stored: Rows,
    deleted: Collection[str],
    *,
    kb_dir: str,
    new_id: Callable[[], str],
    look_up: LookUp | None,
    today: str,
    assign_missing_ids: bool = True,
    write_ids: bool = False,
    may_be_empty: bool = False,
) -> tuple[Rows, Indexed]:
    """(the rows that the log makes of the stored ones, what to tell of it). New ids are written into the files of the log.

    `deleted`: keys of rows that somebody took out. Their lines still stand there, and are not told as written: no index brings them back."""
    source = source_of(stored, pack)
    folder = resolve_source(source, kb_dir, fs).location
    in_kb = {str(n["id"]) for n in stored.table("node") if n["type"] in TYPES and str(n["id"]).startswith("log.")}
    may_be_empty |= any(one["kind"] == LESSONS for one in own_sources(stored.table("source")))
    log = read_log(fs, folder, may_be_empty=may_be_empty and not in_kb)
    if not (log.texts or log.unread):
        return stored, Indexed(skipped=tuple(log.skipped))
    docs = sorted(log.texts)

    def read() -> tuple[list[Day], list[Line], list[Wrong]]:
        days = [read_day(doc, log.texts[doc]) for doc in docs]
        return days, *fitting(days)

    days, lines, wrong = read()
    missing = [line for line in lines if not line.line_id]
    missing_docs = tuple(sorted({line.doc for line in missing}))
    bulk = len(missing) * 2 > len(lines) and (len(missing_docs) >= 2 or len(missing) >= FIRST_BULK_LINES)
    if assign_missing_ids and not write_ids and missing and (in_kb or bulk):
        raise NeedsIdWrite(len(missing_docs), len(missing), missing_docs)
    new_ids: list[tuple[str, int, str]] = []
    if assign_missing_ids and missing:
        taken = ({i.rpartition(".")[2] for i in in_kb} | {x.line_id for day in days for x in day.lines} | {i for day in days for i in day.left_out}) - {""}
        new_ids = _give_ids(fs, folder, log.texts, lines, taken, new_id)
    elif not assign_missing_ids:
        lines = [line for line in lines if line.line_id]
    if new_ids:
        days, lines, wrong = read()

    evidence: dict[str, list[dict[str, Any]]] = {}
    for proof in stored.table("evidence"):
        evidence.setdefault(str(proof["row_key"]), []).append(proof)
    marks, moved = _marks(stored, lines, look_up, today)
    wanted = _wanted(stored, lines, source, evidence, marks)
    changes = [] if stored.get("source", (source["name"],)) else [Change("upsert", "source", source)]
    written: list[Drawn] = []
    for item in wanted:
        old, before = stored.get(item.table, row_pk_tuple(item.table, item.row)), evidence.get(item.key, [])
        row_changed = old is None or canonical_json(old) != canonical_json(item.row)
        proof_changed = canonical_json(before) != canonical_json(list(item.evidence))
        if row_changed or proof_changed:
            written.append(item)
        if row_changed:
            changes.append(Change("upsert", item.table, item.row))
        if proof_changed:
            numbers = {int(e["seq"]) for e in item.evidence}
            changes += [Change("delete", "evidence", e) for e in before if int(e["seq"]) not in numbers]
            changes += [Change("upsert", "evidence", e) for e in item.evidence]

    here = {line.node for line in lines}
    unsaid, kept = _unsaid(stored, {item.key for item in wanted}, here)
    for table, row, key in unsaid:
        changes += [Change("delete", "evidence", e) for e in evidence.get(key, [])]
        changes.append(Change("delete", table, row))

    updated, result = apply_gateway_changes(stored, changes, pack, check_rows, by_tool=True)
    if result.ok and (unnamed := _unnamed(updated, {item.key for item in wanted}, str(source["name"]))):
        updated, result = apply_gateway_changes(updated, unnamed, pack, check_rows, by_tool=True)
    if not result.ok:
        raise CannotIndex(result.error)
    updated, _ = with_blocks(fs, pack, vcs_by_kind, evidence_adapters, updated, kb_dir, [str(source["name"])])
    updated, refusals = codec.screen(updated, stored)
    left = take_out(updated, deleted)[0] if deleted and written else updated

    in_file = {f"log.{doc[:10]}.{i}" for doc, day in zip(docs, days, strict=True) for i in (*day.left_out, *(x.line_id for x in day.lines))}
    uncertain = set(log.unread) | (set() if assign_missing_ids else set(missing_docs))
    unread = tuple(f"log.{doc[:10]}." for doc in uncertain)
    names: dict[str, set[str]] = {}
    for line in lines:
        names.setdefault(line.project.casefold(), set()).add(line.project)
    return updated, Indexed(
        unnumbered=0 if assign_missing_ids else len(missing),
        alike=tuple(sorted(", ".join(sorted(same)) for same in names.values() if len(same) > 1)),
        lines=len(lines), rows=sum(left.get(one.table, row_pk_tuple(one.table, one.row)) is not None for one in written), removed=len(unsaid), wrong=tuple(wrong), unread=tuple(log.unread), skipped=tuple(log.skipped),
        new_ids=tuple(new_ids), gone=tuple(sorted(i for i in in_kb - in_file if not i.startswith(unread))),
        refused=tuple(r.format() for r in refusals), kept=tuple(kept), moved=tuple(moved))


def _unnamed(rows: Rows, wanted: set[str], source: str) -> list[Change]:
    """Takes out the projects that no line names and on which nothing hangs. What such a row cites is gone; the next line about it brings it back."""
    changes: list[Change] = []
    for row in rows.table("node"):
        if row["type"] != "project" or row["origin"] != "extract" or (key := row_key_for_row("node", row)) in wanted:
            continue
        held = take_out(rows, [key])[1][key].rows
        proof = held.get("evidence", [])
        if held.keys() == {"node", "evidence"} and all(one["source"] == source for one in proof):
            changes += [*(Change("delete", "evidence", one) for one in proof), Change("delete", "node", row)]
    return changes


def _unsaid(stored: Rows, wanted: set[str], here: set[str]) -> tuple[list[tuple[str, dict[str, Any], str]], list[str]]:
    """Ties and options that a line which is there does not say any more. They go, as its old words go; a reviewed one stays."""

    def of_a_line(table: str, row: dict[str, Any]) -> bool:
        one = str(row["id"] if table == "node" else row["src"])
        if one.startswith("option."):
            one = "log." + one.removeprefix("option.").rpartition(".")[0]
        elif table == "node":
            return False
        return one in here and row["origin"] == "extract" and (table == "node" or row["rel"] in RELATIONS)

    found = [
        (table, row, key) for table in ("edge", "node") for row in stored.table(table)
        if (key := row_key_for_row(table, row)) not in wanted and of_a_line(table, row)]
    reviewed = {str(r["row_key"]) for r in stored.table("review")}
    # An option and what ties it to its decision stay or go together.
    options = {row["id"] if table == "node" else row["src"] for table, row, key in found if key in reviewed}
    stays = {
        key for table, row, key in found
        if key in reviewed or (row["id"] if table == "node" else row["src"]) in options and (table == "node" or row["rel"] == "option_of")}
    return [item for item in found if item[2] not in stays], sorted(stays)


def with_blocks(
    fs: WorkspaceFS,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    rows: Rows,
    kb_dir: str,
    sources: Collection[str],
) -> tuple[Rows, IngestOutcome]:
    """The blocks as `ingest` cuts them. One that only moved stays as it is stored: the view shows where it is now."""
    cut, done = chunk_rows(fs, pack, vcs_by_kind, evidence_adapters, rows, kb_dir=kb_dir, source_filter=sources, only_if_changed=True, go_on=True)
    if not done.ok:
        raise CannotIndex("; ".join(done.errors))
    if cut is rows:
        return rows, done
    before = {c["chunk_id"]: c for c in rows.table("chunk")}
    cut.set_table("chunk", [before.get(c["chunk_id"], c) for c in cut.table("chunk")])
    return cut, done


def log_folder(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, *, kb_dir: str, dump_dir: str) -> str:
    rows = Rows.empty()
    with codec.look(dump_dir, "source") as unit:
        rows.set_table("source", own_sources(unit.find("source")))
    return resolve_source(source_of(rows, pack), kb_dir, fs).location


def not_indexed(fs: WorkspaceFS, folder: str, days: Collection[str], there: Callable[[list[str]], Collection[str]]) -> list[str]:
    """`2026-12-14.md:5` for each line of these days that no question can find yet: a new one, or one that cannot be read. Writes nothing.

    `there`: which of these ids have a row. What a line refers to in another day is not looked at: a line that was
    left out for that has no row either.
    """
    if not days:
        return []
    log = read_log(fs, folder, may_be_empty=True, only=days)
    read = [read_day(doc, log.texts[doc]) for doc in sorted(log.texts)]
    lines = [x for day in read for x in day.lines]
    rows = set(there([x.node for x in lines if x.line_id]))
    found = {(x.doc, x.number) for x in lines if not x.line_id or x.node not in rows} | {(x.doc, x.line) for day in read for x in day.wrong}
    return [f"{doc}:{number}" for doc, number in sorted(found)] + log.unread
