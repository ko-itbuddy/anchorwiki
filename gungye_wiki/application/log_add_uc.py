"""Write lines into the file of a day, and take a person's yes for lines that a model wrote."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.log_index_uc import CannotIndex, read_log, source_of
from gungye_wiki.application.review_uc import review_and_promote_many
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.domain.log_lessons import nearly_the_same
from gungye_wiki.domain.log_lines import GIT, TYPES, Line, completed, fitting, placed, read_day
from gungye_wiki.domain.log_review import sessions_in
from gungye_wiki.domain.model import TOOL_CHECKED
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import checked_by_person, compute_row_sha256
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker, WorkspaceFS

_TRIES = 5


class SaidAlready(CannotIndex):
    """A line of the log says nearly the same as one that was to be written."""

    def __init__(self, line: Line) -> None:
        super().__init__(f"^{line.line_id} says nearly the same ({line.doc}:{line.number})")
        self.line = line


@dataclass(frozen=True)
class Added:
    """A line as it stands in the file of a day now."""

    text: str
    line_id: str
    number: int


@locks_dumps
def add_lines(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
    *,
    kb_dir: str,
    dump_dir: str,
    doc: str,
    kind: str,
    given: Sequence[Line],
    by: str,
    new_id: Callable[[], str],
    once: bool = False,
    session: str = "",
) -> list[Added]:
    """All of these lines go into the file of the day, or none.

    `by` is for those that do not say it. Raises `CannotIndex`. The rows come with the next index.
    `session`: the AI session that writes them, as `who_wrote.sealed` gives it. A line of an AI keeps it, so that another one can confirm it.
    `once`: raises `SaidAlready` when a line of the same type and project says nearly the same, unless the new one corrects it.
    """
    with codec.look(dump_dir) as unit:
        stored = unit.everything()
        folder = resolve_source(source_of(stored, pack), kb_dir, fs).location
        in_kb = {str(n["id"]).rpartition(".")[2] for n in stored.table("node") if n["type"] in TYPES}
    for _ in range(_TRIES):
        log = read_log(fs, folder, may_be_empty=True)
        if doc in log.unread:
            raise CannotIndex(f"{doc} cannot be read as UTF-8 text; nothing was written into it")
        days = [read_day(name, log.texts[name]) for name in sorted(log.texts)]
        before = {x.line_id for x in fitting(days)[0] if x.line_id}
        taken = (in_kb | {x.line_id for day in days for x in day.lines} | {i for day in days for i in day.left_out}) - {""}
        if once and (there := next((x for line in given for day in days for x in day.lines if _says(x, line)), None)):
            raise SaidAlready(there)
        rows, ids = [], []
        for line in given:
            if sessions_in(", ".join(line.keys.get("sessions", ()))):
                raise CannotIndex("the number of an AI session is written by the program alone; leave `session` out")
            if line.line_id and line.line_id in taken:
                raise CannotIndex(f"^{line.line_id} is taken; leave the id out and the line gets one")
            line_id = line.line_id or next((i for _ in range(1000) if (i := new_id()) not in taken), "")
            if not line_id:
                raise CannotIndex("no free id was found for a new line")
            taken.add(line_id)
            ids.append(line_id)
            rows.append(completed(line, by, line_id, session))

        text = placed(log.texts.get(doc, ""), doc, kind, rows)
        _refuse_what_does_not_fit({**log.texts, doc: text}, doc, rows, ids, before)
        old = log.texts.get(doc)
        path = fs.join_path(folder, doc)
        if fs.create_private(path, text.encode("utf-8")) if old is None else fs.exchange_bytes(path, old.encode("utf-8"), text.encode("utf-8")):
            numbers = _numbers(text)
            return [Added(row, line_id, numbers[row]) for row, line_id in zip(rows, ids, strict=True)]
    raise CannotIndex(f"{doc} was changed again and again while it was written; nothing was added. Run this again")


def _says(there: Line, new: Line) -> bool:
    return (there.type, there.project) == (new.type, new.project) and there.line_id not in new.refs("corrects") and nearly_the_same(there.said, new.said)


def _numbers(text: str) -> dict[str, int]:
    return {row.rstrip("\r"): number for number, row in enumerate(text.split("\n"), start=1)}


def _refuse_what_does_not_fit(texts: dict[str, str], doc: str, rows: list[str], ids: list[str], before: set[str]) -> None:
    """Read the whole log as it would be: the new lines have to be in it, and no other may get lost by them."""
    lines, wrong = fitting([read_day(name, texts[name]) for name in sorted(texts)])
    now = {x.line_id for x in lines}
    numbers = _numbers(texts[doc])
    for n, (row, line_id) in enumerate(zip(rows, ids, strict=True), start=1):
        if line_id not in now:
            why = next((w.why for w in wrong if w.doc == doc and w.line == numbers.get(row)), "")
            raise CannotIndex(f"line {n}: {why or f'it would not be read as a line where it belongs in {doc}; is a block of code left open there?'}")
    if lost := sorted(before - now):
        raise CannotIndex(f"^{lost[0]} could not be read any more with it; nothing was written")


@dataclass(frozen=True)
class Asked:
    """What a person is asked about: one row, and all the lines it rests on, as they stand in the files."""

    line_id: str
    key: str
    grade: str
    lines: tuple[Line, ...]
    sha: str
    by_person: bool = False  # it is confirmed, and a person did that

    @property
    def by_an_ai(self) -> bool:
        return self.grade == "confirmed" and not self.by_person

    @property
    def needs_nobody(self) -> bool:
        return self.grade == TOOL_CHECKED or self.by_person


def to_confirm(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, *, kb_dir: str, dump_dir: str, ids: Sequence[str]) -> list[Asked]:
    """Right after an index, so that the rows say what the lines say. Raises `CannotIndex`."""
    with codec.look(dump_dir) as unit:
        stored = unit.everything()
        log = read_log(fs, resolve_source(source_of(stored, pack), kb_dir, fs).location)
        lines = fitting([read_day(doc, log.texts[doc]) for doc in sorted(log.texts)])[0]
        by_id = {line.line_id: line for line in lines}
        by_person = checked_by_person(stored)
        asked = []
        for line_id in dict.fromkeys(ids):
            line = by_id.get(line_id)
            row = unit.get("node", (line.node,)) if line else None
            if line is None or row is None:
                raise CannotIndex(f"^{line_id} is no readable line of this log; nothing was confirmed")
            proof = unit.find("evidence", row_key=f"node:{line.node}")
            newer = json.loads(row["attrs_json"] or "{}").get("corrected_by")
            ends = [x for x in lines if line_id in x.refs("ends") or x.node == newer] if len(proof) > 1 else []
            name = f"node:{line.node}"
            sure = row["confidence"] == "confirmed" and name in by_person
            asked.append(Asked(line_id, name, str(row["confidence"]), (line, *ends), compute_row_sha256("node", row, proof), sure))
        return asked


def known_lines(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, *, kb_dir: str, dump_dir: str) -> tuple[set[str], set[str]]:
    """The ids that the log has or had, also of what a person took out, and the commits that its lines by git name."""
    with codec.look(dump_dir) as unit:
        stored = unit.everything()
        folder = resolve_source(source_of(stored, pack), kb_dir, fs).location
        nodes = {str(n["id"]) for n in stored.table("node")} | unit.deletions().node_ids()
    log = read_log(fs, folder, may_be_empty=True)
    days = [read_day(doc, log.texts[doc]) for doc in sorted(log.texts)]
    ids = {i.rpartition(".")[2] for i in nodes if i.startswith("log.")} | {i for day in days for i in (*day.left_out, *(x.line_id for x in day.lines))}
    return ids - {""}, {c for day in days for x in day.lines if x.by == GIT for c in x.keys["commits"]}


def said_in_days(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, line: Line, *, kb_dir: str, dump_dir: str) -> list[Line]:
    """The lines of the log that say nearly the same as this one. Raises `CannotIndex` when it is no log."""
    return [x for x in all_lines(fs, codec, pack, kb_dir, dump_dir) if _says(x, line)]


def all_lines(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, kb_dir: str, dump_dir: str) -> Iterator[Line]:
    with codec.look(dump_dir) as unit:
        source = source_of(unit.everything(), pack)
    log = read_log(fs, resolve_source(source, kb_dir, fs).location, may_be_empty=True)
    return (x for doc in sorted(log.texts) for x in read_day(doc, log.texts[doc]).lines)


def holds_already(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, line: Line, *, kb_dir: str, dump_dir: str) -> str:
    """Where a log says the same as this line, "" for nowhere. Raises `CannotIndex` when it is no log."""
    lines = all_lines(fs, codec, pack, kb_dir, dump_dir)
    return next((f"{x.doc}:{x.number}" for x in lines if (x.type, x.project, x.said) == (line.type, line.project, line.said)), "")


def confirm_line(codec: DumpCodec, clock: Clock, dump_dir: str, pack: Pack, check_rows: RowChecker, asked: Asked) -> str:
    """A person has said yes to exactly this. "" when it is stored, else why not. What the line ties follows with the next index."""
    errors = review_and_promote_many(
        codec, clock, dump_dir, pack, check_rows,
        [{"row_key": asked.key, "verdict": "pass", "reason": "a person confirmed the line in a terminal", "expected_sha256": asked.sha}],
        by_person=True,
    )
    return errors[0].removeprefix(f"{asked.key}: ") if errors else ""
