"""`migrate.py --format`: a wiki of an older format becomes `sqldump-4` in one step, and the command proves it.

All under the write lock of the new format. The old files are copied below `.state/backup/`, every line of them is read, each row
gets its number, the new files are staged, read back from the disk and compared with the old ones line by line, table by table, and
only then are they exchanged. kb.toml is written last.

Where it can be stopped: before COMMIT the old files are untouched, and the next command throws the staged ones away. After COMMIT
the next run finishes the exchange from the staged files. Between the exchange and kb.toml, the next run finds every line numbered
and writes kb.toml. The backup is needed for none of these; it is for the user.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, ContextManager, Protocol

from kagkit.application.migrate_uc import set_codec
from kagkit.application.move_rest_uc import KEPT, LIST, NOTE, NOTE_HEAD, Answered, LinesLeft, MayStand, Rest, answered, left_out_note
from kagkit.domain import tsid
from kagkit.domain.redaction import mask_values
from kagkit.domain.model import TABLE_ORDER, DumpLine, Rows, canonical_json, normalize_row
from kagkit.domain.row_hash import latest_verdicts
from kagkit.domain.row_time import MERGE_ATTRIBUTES, with_merge_attributes
from kagkit.domain.row_uids import COLUMN as UID
from kagkit.domain.row_uids import Maker, first_key, key_of
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.validator import check_referential_integrity
from kagkit.ports.protocols import Clock, WorkspaceFS

NEW_FORMAT = "sqldump-4"
_TIMES, _NOTE, _DELETED = "row_time", "note", "deleted_row"
_ALL = (*TABLE_ORDER, _TIMES, _NOTE, _DELETED)
Key = tuple[str, tuple[Any, ...]]


class MovableWiki(Rest, Protocol):
    def note_beside(self, name: str, head: str, text: str) -> object: ...
    def locked(self) -> ContextManager[None]: ...
    def strangers(self, old: str) -> list[str]: ...
    def files(self) -> dict[str, bytes]: ...
    def lines(self, old: str, files: Mapping[str, bytes], repair: bool = True) -> list[DumpLine]: ...
    def new_rows(self, files: dict[str, bytes]) -> dict[str, list[dict[str, Any]]]: ...
    def encode(self, table: str, rows: list[dict[str, Any]]) -> bytes: ...
    def exchange(self, changed: Mapping[str, bytes], check: Callable[[dict[str, bytes], list[str]], None]) -> None: ...
    def back_up(self, old: str, now: datetime) -> object: ...
    def last_backup(self, old: str) -> tuple[object, dict[str, bytes]] | None: ...


def _key(line: DumpLine) -> Key:
    """What one number belongs to: two equal lines of one row share it."""
    assert line.row is not None
    if line.table == _NOTE:
        return _NOTE, (line.row["kind"], line.row["subject"])
    if line.table == _DELETED:
        return _DELETED, (canonical_json(line.row),)
    return key_of(line.table, normalize_row(line.table, line.row))


def _numbers(lines: list[DumpLine], ids: Maker) -> dict[Key, str]:
    """The number of every row of these lines, as a write of the new format would first give it."""
    rows: dict[Key, dict[str, Any]] = {}
    for line in lines:
        if line.table != _TIMES and line.row is not None:
            rows.setdefault(_key(line), line.row)
    numbers: dict[Key, str] = {}
    for table in (*TABLE_ORDER, _DELETED, _NOTE):
        for key in sorted(k for k in rows if k[0] == table):
            if table == _NOTE:  # the key of a note never changes, so its number is worked out each time
                number = tsid.from_key(table, key[1])
            elif table == _DELETED:
                number = ids.from_key(table, [str(key[1][0])])
            else:
                number = ids.from_key(table, first_key(table, normalize_row(table, rows[key])))
            numbers[key] = tsid.to_text(number)
    return numbers


def _unread(lines: list[DumpLine]) -> list[tuple[DumpLine, str]]:
    """Each line that cannot be moved as it stands, and why. Of lines that say different things of one row, all of them."""
    of_key: dict[Key, list[DumpLine]] = {}
    for line in lines:
        if not line.problem and line.uid is None and line.row is not None and line.table in TABLE_ORDER:
            of_key.setdefault(_key(line), []).append(line)
    against: dict[tuple[str, int], int] = {}
    for same in of_key.values():
        # One word that two packs begin with is one word.
        if all(x.table == "term" and str((x.row or {})["evidence"]).startswith("pack:") for x in same):
            continue
        for line in same:
            if others := [x.number for x in same if x.row != line.row]:
                against[line.table, line.number] = others[0]
    said = []
    for line in lines:
        problem = line.problem
        if not problem and line.uid is not None:
            problem = "it has a number already, which no line of an older format has"
        elif not problem and (other := against.get((line.table, line.number))):
            problem = f"it has the key of line {other} and says something else, as after a merge that kept both sides"
        if problem:
            said.append((line, problem))
    return said


def _content(line: DumpLine) -> str:
    return canonical_json(line.row)


def _differences(old: list[DumpLine], new: list[DumpLine]) -> list[str]:
    """What the new files do not hold exactly as the old ones: each row, each column, as often as it stands there."""
    said = [f"dumps/{line.table}.sql line {line.number} of the new file: {line.problem}" for line in new if line.problem]
    for table in _ALL:
        had, has = (Counter(_content(x) for x in lines if x.table == table and x.row is not None) for lines in (old, new))
        if gone := sum((had - has).values()):
            said.append(f"{table}: {gone} line(s) of the old file are not in the new one as they were")
        if more := sum((has - had).values()):
            said.append(f"{table}: {more} line(s) of the new file are not in the old one")
    return said


def _misnumbered(new: list[DumpLine]) -> list[str]:
    """Every line but those of the times has a number, one row one number and no two rows the same."""
    owner: dict[str, Key] = {}
    number: dict[Key, str] = {}
    said = []
    for line in new:
        if line.table == _TIMES or line.row is None:
            continue
        try:
            tsid.from_text(line.uid or "")
        except ValueError:
            said.append(f"dumps/{line.table}.sql line {line.number} of the new file has no number")
            continue
        key = _key(line)
        if number.setdefault(key, line.uid) != line.uid or owner.setdefault(str(line.uid), key) != key:
            said.append(f"dumps/{line.table}.sql line {line.number} of the new file: two rows share a number, or one row has two")
    return said


def _repairs(lines: list[DumpLine]) -> list[str]:
    """One line of output for each repair; lines of one file that follow each other with the same repair are named together."""
    runs: list[tuple[str, str, int, int]] = []
    for line in (x for x in lines if x.repair):
        if runs and runs[-1][:2] == (line.table, line.repair) and runs[-1][3] + 1 == line.number:
            runs[-1] = (line.table, line.repair, runs[-1][2], line.number)
        else:
            runs.append((line.table, line.repair, line.number, line.number))
    return [f"repaired dumps/{table}.sql {f'line {a}' if a == b else f'lines {a}-{b}'}: {what}" for table, what, a, b in runs]


def _accounted(old: list[DumpLine], answers: int, out: int) -> str:
    unread = {(line.table, line.number) for line, _ in _unread(old)} if answers or out else set()
    repaired = sum(1 for line in old if line.repair and (line.table, line.number) not in unread)
    if not repaired and not answers and not out:
        return f"all {len(old)} rows moved"
    said = f"all {len(old)} lines accounted for: {len(old) - repaired - answers - out} moved, {repaired} repaired"
    if not answers and not out:
        return said
    return f"{said}, {answers} answered, {out} left out" + (f" ({NOTE})" if out else "")


def _left_out(wanted: Answered, tells: list[bool], kb_dir: str) -> list[str]:
    """What is said of the lines that are not rows of the wiki."""
    if not (count := len(wanted.out)):
        return []
    said = [f"{count} line is not a row of the wiki: it stands in {NOTE}; commit that file" if count == 1 else
            f"{count} lines are not rows of the wiki: they stand in {NOTE}; commit that file"]
    if held := tells.count(False):
        said.append(f"of {held} of them only the file, the line and why stand there: their words are in the backup alone")
    if wanted.named:
        said.append(f"rows still name what was left out; this shows them{in_powershell(kb_dir)}: uv run scripts/check.py --kb {quoted(kb_dir)}")
        said += [mask_values(error) for error in wanted.named]
    return said


def _moved(old: list[DumpLine], new: list[DumpLine], backup: object, wanted: Answered, tells: list[bool], kb_dir: str) -> list[str]:
    before, after = (Counter(line.table for line in lines) for lines in (old, new))
    return [
        "ok migrate --format every row has a number of its own now",
        *_repairs(old),
        *([f"values that came from the user: {wanted.told}; check these rows: {mask_values(', '.join(wanted.told_in))}"]
          if wanted.told else []),
        *([f"review these again: {mask_values(', '.join(wanted.again))}"] if wanted.again else []),
        *_left_out(wanted, tells, kb_dir),
        *(f"{table}: before {before[table]}, after {after[table]}" for table in _ALL),
        f"the old files are in {backup}; to go back, put its dumps/ and kb.toml in their old place and use the version of AnchorWiki you had",
        "when all is well, delete that folder: text that is removed from the wiki later can still be read in it",
        "next: commit kb.toml and dumps/",
        _accounted(old, wanted.count, len(wanted.out)),
    ]


def move_format(
    wiki: MovableWiki, ids: Maker, fs: WorkspaceFS, clock: Clock, *, kb_dir: str, stored_as: str, answers: Any = None,
    may_stand: MayStand = lambda rows, texts: [False] * len(texts),
) -> list[str]:
    """The lines to print. LinesLeft, or ValueError without a word of what stands in a row, when nothing was exchanged.

    `answers`: what an answers file holds, for the lines that an earlier run left.
    """

    def fill_in_merge_lines() -> bool:
        """Without them git stops at these files in every merge. Whether one was missing."""
        path = fs.join_path(kb_dir, "dumps", ".gitattributes")
        there = fs.read_text(path) if fs.exists(path) else ""
        missing = not set(MERGE_ATTRIBUTES.splitlines()) <= set(there.splitlines())
        if missing:
            fs.write_text(path, with_merge_attributes(there))
        return missing

    if stored_as == NEW_FORMAT:
        with wiki.locked():
            filled = fill_in_merge_lines()
        return ["ok migrate --format filled in dumps/.gitattributes: commit it" if filled else "ok migrate --format nothing to do"]

    def switch() -> None:
        fill_in_merge_lines()
        set_codec(fs, kb_dir, NEW_FORMAT)  # last: until here every other command says that the KB has to be moved

    with wiki.locked():
        if strange := wiki.strangers(stored_as):
            raise ValueError(
                f"nothing was changed: dumps/ holds what is no file of the format {stored_as}: {', '.join(strange)}. "
                "Move it out of dumps/ (row_time.sql, note.sql and deleted_row.sql belong to sqldump-3: then take kb.toml from git)"
            )
        files = wiki.files()
        stand = wiki.lines(stored_as, files, repair=False)
        numbered = [line for line in stand if line.table != _TIMES]
        if numbered and all(line.uid is not None and not line.problem for line in numbered):
            found = wiki.last_backup(stored_as)  # an earlier run was stopped after the exchange
            was = wiki.lines(stored_as, found[1]) if found else []
            try:
                wanted = answered(wiki, _unread(was), was, None, "", may_stand) if _unread(was) else Answered(was, 0, [], [], [])
            except LinesLeft:
                wanted = Answered([], 0, [], [], [])
            compared = bool(found) and not _differences(wanted.lines, stand) and not _misnumbered(stand)
            switch()
            if compared:
                assert found
                return _moved(was, stand, found[0], wanted, _words(wanted, may_stand), kb_dir)
            return ["ok migrate --format kb.toml now names the format of the files, which were moved before",
                    "note: no backup holds the same rows, so they were not compared with the old files now"]
        backup = wiki.back_up(stored_as, clock.now())
        old = wiki.lines(stored_as, files)
        unread = _unread(old)
        wanted = answered(wiki, unread, old, answers, clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"), may_stand) if unread else Answered(old, 0, [], [], [])
        wiki.note_of_move(LIST, None)
        said = _move(wiki, ids, stored_as, files, old, wanted, backup, _words(wanted, may_stand), kb_dir)
        switch()
        wiki.note_of_move(KEPT, None)
        return said


def _times_change(old: list[DumpLine], stands: list[DumpLine]) -> bool:
    """The times of the rows stay in their file as they are, unless one of its lines was repaired, answered or left out."""
    was, now = ([line.row for line in lines if line.table == _TIMES] for lines in (old, stands))
    return was != now or any(line.repair for line in old if line.table == _TIMES)


def _words(wanted: Answered, may_stand: MayStand) -> list[bool]:
    if not wanted.out:
        return []
    rows = Rows({table: [x.row for x in wanted.lines if x.table == table and x.row is not None] for table in TABLE_ORDER})
    return may_stand(rows, [line.text for line, _ in wanted.out])


def _move(
    wiki: MovableWiki, ids: Maker, stored_as: str, files: dict[str, bytes], old: list[DumpLine], wanted: Answered, backup: object, tells: list[bool], kb_dir: str
) -> list[str]:
    """Writes the new files from `wanted`, compares them with it and exchanges them. `old`: the lines as they were read."""
    stands = wanted.lines
    rows_before = Rows({table: [x.row for x in stands if x.table == table and x.row is not None] for table in TABLE_ORDER})
    numbers = _numbers(stands, ids)
    changed = {
        f"{table}.sql": wiki.encode(table, [
            x.row if table == _TIMES else {**x.row, UID: numbers[_key(x)]} for x in stands if x.table == table and x.row is not None])
        for table in dict.fromkeys(line.table for line in (*old, *stands)) if table != _TIMES or _times_change(old, stands)
    }
    new: list[DumpLine] = []

    def check(as_new: dict[str, bytes], strange: list[str]) -> None:
        now = wiki.files()
        said = [f"a file that nobody wrote here waits to be moved in: {name}" for name in strange]
        said += [f"dumps/ holds what is no file of this format: {name}" for name in wiki.strangers(stored_as)]
        if now != files:
            said.append("the files in dumps/ changed while they were moved")
        new[:] = wiki.lines(stored_as, as_new, repair=False)
        said += _differences(stands, new) or _misnumbered(new)
        if not said:
            try:
                rows_after = Rows(wiki.new_rows(as_new))
            except ValueError:  # its message can name a row
                said.append("the new files cannot be read by the new format")
            else:
                if check_referential_integrity(rows_before) != check_referential_integrity(rows_after):
                    said.append("the rows refer to each other differently than before")
                if latest_verdicts(rows_before) != latest_verdicts(rows_after):
                    said.append("not the same reviews count as before")
        if not said and wanted.out:  # before the exchange, so that no line is out of the wiki and nowhere to be read
            wiki.note_beside(NOTE, NOTE_HEAD, left_out_note(wanted.out, tells))
        if said:
            raise ValueError("\n".join([
                "nothing was exchanged, the old files are as they were: the new files are not the old ones with numbers.", *said,
                f"Run the command again. If it says the same, stay with your version of AnchorWiki and report it; a copy is in {backup}.",
            ]))

    wiki.exchange(changed, check)
    return _moved(old, new, backup, wanted, tells, kb_dir)
