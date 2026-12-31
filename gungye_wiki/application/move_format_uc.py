"""`migrate.py --format`: a wiki of an older format becomes `sqldump-5` in one step, and the command proves it.

All under the write lock of the new format. The old files are copied below `.state/backup/`, every line of them is read, each row
gets its number where it has none, the texts of passages are settled (`move_texts_uc.py`), the new files are staged, read back from
the disk and compared with the old ones line by line, table by table, and only then are they exchanged. kb.toml is written last.
In `sqldump-4` the rows have their numbers: only the file of passages is written anew there.

Where it can be stopped: before COMMIT the old files are untouched, and the next command throws the staged ones away. After COMMIT
the next run finishes the exchange from the staged files. Between the exchange and kb.toml, the next run finds the new files
and writes kb.toml. The backup is needed for none of these; it is for the user.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, ContextManager, Protocol

from gungye_wiki.application.migrate_uc import set_codec
from gungye_wiki.application.move_rest_uc import KEPT, LIST, NOTE, NOTE_HEAD, Answered, LinesLeft, MayStand, Rest, answered, left_out_note
from gungye_wiki.application.move_texts_uc import HISTORY, Originals, Texts, as_note, from_note, settle_texts, texts_said
from gungye_wiki.application.move_texts_uc import NOTE as TEXTS
from gungye_wiki.domain import tsid
from gungye_wiki.domain.faults import in_words
from gungye_wiki.domain.redaction import mask_output, mask_values
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER, DumpLine, Rows, canonical_json, local_columns, normalize_row
from gungye_wiki.domain.row_hash import latest_verdicts
from gungye_wiki.domain.row_time import merge_lines, with_merge_attributes
from gungye_wiki.domain.row_uids import COLUMN as UID
from gungye_wiki.domain.row_uids import Maker, first_key, key_of
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.table_files import path_of
from gungye_wiki.domain.validator import check_referential_integrity
from gungye_wiki.ports.protocols import Clock, WorkspaceFS

NEW_FORMAT = DEFAULT_FORMAT
NUMBERED = "sqldump-4"  # the latest older format whose rows have numbers and still hold chunk text
NUMBERED_FORMATS = ("sqldump-4", "sqldump-5")
_TIMES, _NOTE, _DELETED, _PASSAGES = "row_time", "note", "deleted_row", "chunk"
_ALL = (*TABLE_ORDER, _TIMES, _NOTE, _DELETED)
Key = tuple[str, tuple[Any, ...]]


class MovableWiki(Rest, Protocol):
    def note_beside(self, name: str, head: str, text: str) -> object: ...
    def locked(self) -> ContextManager[None]: ...
    def strangers(self, old: str) -> list[str]: ...
    def files(self) -> dict[str, bytes]: ...
    def lines(self, form: str, files: Mapping[str, bytes], repair: bool = True) -> list[DumpLine]: ...
    def rows(self, form: str, files: dict[str, bytes]) -> dict[str, list[dict[str, Any]]]: ...
    def can_hold(self, form: str, table: str, row: Mapping[str, Any]) -> str: ...
    def encode(self, form: str, table: str, rows: list[dict[str, Any]]) -> bytes: ...
    def is_format(self, form: str, files: Mapping[str, bytes]) -> bool: ...
    def encode_all(
        self,
        form: str,
        rows_by_table: Mapping[str, list[dict[str, Any]]],
        uids_by_table: Mapping[str, list[str]],
        *,
        times: list[dict[str, Any]] = ...,
        notes: list[dict[str, Any]] = ...,
        deleted_lines: list[dict[str, Any]] = ...,
    ) -> dict[str, bytes]: ...
    def exchange(self, form: str, changed: Mapping[str, bytes | None], check: Callable[[dict[str, bytes], list[str]], None]) -> None: ...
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
    """All that the new files say of a row but its number."""
    local = local_columns(NEW_FORMAT, line.table)
    return canonical_json({column: value for column, value in (line.row or {}).items() if column not in local})


def _differences(old: list[DumpLine], new: list[DumpLine]) -> list[str]:
    """What the new files do not hold exactly as the old ones: each row, each column, as often as it stands there."""
    said = [f"{line.file} line {line.number} of the new file: {line.problem}" for line in new if line.problem]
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
        uid = line.uid or ""
        try:
            tsid.from_text(uid)
        except ValueError:
            said.append(f"{line.file} line {line.number} of the new file has no number")
            continue
        key = _key(line)
        if number.setdefault(key, uid) != uid or owner.setdefault(uid, key) != key:
            said.append(f"{line.file} line {line.number} of the new file: two rows share a number, or one row has two")
    return said


def _renumbered(old: list[DumpLine], new: list[DumpLine]) -> list[str]:
    """Where a row of the new files has another number than in the old ones, which had numbers."""
    had, has = (Counter((x.table, x.uid, _content(x)) for x in lines if x.row is not None) for lines in (old, new))
    return [f"dumps/{path_of(table)}: a row has another number than before" for table in sorted({table for table, _, _ in (had - has) + (has - had)})]


def _faults(stored_as: str, old: list[DumpLine], new: list[DumpLine]) -> list[str]:
    return _differences(old, new) or (_renumbered(old, new) if stored_as in NUMBERED_FORMATS else _misnumbered(new))


def _are_numbered(lines: list[DumpLine]) -> bool:
    numbered = [line for line in lines if line.table != _TIMES]
    return bool(numbered) and all(line.uid is not None and not line.problem for line in numbered)


def _are_new(wiki: MovableWiki, stored_as: str, stand: list[DumpLine], files: Mapping[str, bytes]) -> bool:
    """Whether the files are already in `sqldump-6`, as after a run stopped before updating kb.toml."""
    return _are_numbered(stand) and wiki.is_format(NEW_FORMAT, files)


def _refuse_broken(wiki: MovableWiki, stored_as: str, files: dict[str, bytes], lines: list[DumpLine]) -> None:
    """Files with numbers are read by every command, so what is wrong with them is put right there and not here."""
    said = [f"{x.file} line {x.number}: {x.problem or 'it has no number'}" for x in lines
            if x.problem or (x.uid is None and x.table != _TIMES)]
    if not said:
        try:
            wiki.rows(stored_as, files)
        except ValueError:  # its message can name a row
            said = ["the files together break a rule of their format"]
    if said:
        raise ValueError("\n".join(["nothing was changed: the files have to be right before they are moved.", *said[:20],
                                    "This says more: uv run scripts/check.py --kb <dir>"]))


def _repairs(lines: list[DumpLine]) -> list[str]:
    """One line of output for each repair; lines of one file that follow each other with the same repair are named together."""
    runs: list[tuple[str, str, int, int]] = []
    for line in (x for x in lines if x.repair):
        if runs and runs[-1][:2] == (line.file, line.repair) and runs[-1][3] + 1 == line.number:
            runs[-1] = (line.file, line.repair, runs[-1][2], line.number)
        else:
            runs.append((line.file, line.repair, line.number, line.number))
    return [f"repaired {file} {f'line {a}' if a == b else f'lines {a}-{b}'}: {what}" for file, what, a, b in runs]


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


def _moved(
    stored_as: str, old: list[DumpLine], new: list[DumpLine], backup: object, wanted: Answered, tells: list[bool], texts: Texts, kb_dir: str,
    pack_faults: Sequence[str] = (),
) -> list[str]:
    before, after = (Counter(line.table for line in lines) for lines in (old, new))
    return [
        "ok migrate --format the SQL files hold no text of passages any more",
        *([] if stored_as in NUMBERED_FORMATS else ["every row has a number of its own now"]),
        *texts_said(texts),
        *_repairs(old),
        *([f"values that came from the user: {wanted.told}; check these rows: {mask_values(', '.join(wanted.told_in))}"]
          if wanted.told else []),
        *([f"review these again: {mask_values(', '.join(wanted.again))}"] if wanted.again else []),
        *_left_out(wanted, tells, kb_dir),
        *(f"{table}: before {before[table]}, after {after[table]}" for table in _ALL),
        f"the old files are in {backup}; to go back, put its dumps/ and kb.toml in their old place and use the version of Gungye Wiki you had",
        "when all is well, delete that folder: text that is removed from the wiki later can still be read in it"
        + ("; but it is the only other copy of the texts that did not come back" if texts.left else ""),
        "next: commit kb.toml and dumps/; whoever shares this wiki needs this version of Gungye Wiki or a later one before they pull",
        *([f"note: {len(pack_faults)} row(s) already broke a rule of the pack (kept as before); run check.py to see them"]
          if pack_faults else []),
        _accounted(old, wanted.count, len(wanted.out)),
    ]


def fill_in_merge_lines(fs: WorkspaceFS, kb_dir: str, dump_format: str) -> bool:
    """Without them git stops at these files in every merge. Whether one was missing."""
    path = fs.join_path(kb_dir, "dumps", ".gitattributes")
    there = fs.read_text(path) if fs.exists(path) else ""
    missing = not set(merge_lines(dump_format)) <= set(there.splitlines())
    if missing:
        fs.write_text(path, with_merge_attributes(there, dump_format))
    return missing


def _refuse_strangers(wiki: MovableWiki, fmt: str, label: str) -> None:
    if strange := wiki.strangers(fmt):
        raise ValueError(
            f"nothing was changed: dumps/ holds what is no file of the format {label}: {', '.join(strange)}. "
            "Move it out of dumps/ (row_time.sql, note.sql and deleted_row.sql belong to sqldump-3: then take kb.toml from git)"
        )


def _refuse_unholdable(read: list[DumpLine], looked_at: list[DumpLine]) -> None:
    """Files with numbers are written by the commands of this version too, so these rows are put right with them and not here."""
    said = [f"{x.file} line {x.number}: {mask_output(in_words(x.table, x.row))}: {after.problem}" for x, after in zip(read, looked_at, strict=True)
            if x.row is not None and after.row is None and x.table in TABLE_ORDER]
    if said:
        raise ValueError("\n".join([
            "nothing was changed: these rows have no place in the new files as they are.", *said[:20], *([f"and {len(said) - 20} more"] if said[20:] else []),
            "Write each of them again with a value that fits, then run this again. A source, with its settings as an object: "
            "uv run scripts/add_source.py <name> <its location> --kind <its kind> --settings '{}' --kb <dir>. Another row: uv run scripts/record.py"]))


def _check_holdable(wiki: MovableWiki, lines: list[DumpLine]) -> list[DumpLine]:
    out: list[DumpLine] = []
    for line in lines:
        if line.row is not None and not line.problem:
            if prob := wiki.can_hold(NEW_FORMAT, line.table, line.row):
                out.append(replace(line, row=None, problem=prob))
                continue
        out.append(line)
    return out


def move_format(
    wiki: MovableWiki, ids: Maker, fs: WorkspaceFS, clock: Clock, originals: Originals, *, kb_dir: str, stored_as: str, answers: Any = None,
    without_text_of: Collection[str] = (), may_stand: MayStand = lambda rows, texts: [False] * len(texts),
    check_store: Callable[[Rows, Mapping[Any, int]], Sequence[str]] | None = None,
) -> list[str]:
    """The lines to print. LinesLeft, TextsLeft, or ValueError without a word of what stands in a row, when nothing was exchanged.

    `answers`: what an answers file holds, for the lines that an earlier run left. `without_text_of`: the sources whose texts may leave
    the files although they do not come back from their originals.
    """

    if stored_as == NEW_FORMAT:
        with wiki.locked():
            filled = fill_in_merge_lines(fs, kb_dir, NEW_FORMAT)
        return ["ok migrate --format filled in dumps/.gitattributes: commit it" if filled else "ok migrate --format nothing to do"]

    def switch() -> None:
        fill_in_merge_lines(fs, kb_dir, NEW_FORMAT)
        set_codec(fs, kb_dir, NEW_FORMAT)  # last: until here every other command says that the KB has to be moved

    with wiki.locked():
        _refuse_strangers(wiki, NEW_FORMAT, stored_as)
        files = wiki.files()
        stand = wiki.lines(NEW_FORMAT, files, repair=False)
        if _are_new(wiki, stored_as, stand, files):
            found = wiki.last_backup(stored_as)  # an earlier run was stopped after the exchange
            was = wiki.lines(stored_as, found[1], repair=stored_as not in NUMBERED_FORMATS) if found else []
            try:
                left = _unread(was) if stored_as not in NUMBERED_FORMATS else []
                wanted = answered(wiki, left, was, None, "", may_stand) if left else Answered(was, 0, [], [], [])
            except LinesLeft:
                wanted = Answered([], 0, [], [], [])
            compared = bool(found) and not _faults(stored_as, wanted.lines, stand)
            texts = from_note(wiki.notes_of_move(TEXTS))
            switch()
            wiki.note_of_move(TEXTS, None)
            if compared:
                assert found
                return _moved(stored_as, was, stand, found[0], wanted, _words(wanted, may_stand), texts, kb_dir)
            return ["ok migrate --format kb.toml now names the format of the files, which were moved before",
                    "note: no backup holds the same rows, so they were not compared with the old files now", HISTORY]
        _refuse_strangers(wiki, stored_as, stored_as)
        if stored_as not in NUMBERED_FORMATS and _are_numbered(wiki.lines(NUMBERED, files, repair=False)):
            stored_as = NUMBERED
        read = wiki.lines(stored_as, files, repair=stored_as not in NUMBERED_FORMATS)
        old = _check_holdable(wiki, read)
        if stored_as in NUMBERED_FORMATS:
            _refuse_unholdable(read, old)
            _refuse_broken(wiki, stored_as, files, old)
        backup = wiki.back_up(stored_as, clock.now())
        unread = _unread(old) if stored_as not in NUMBERED_FORMATS else []
        wanted = answered(wiki, unread, old, answers, clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"), may_stand) if unread else Answered(old, 0, [], [], [])
        changed, texts = _new_files(wiki, ids, stored_as, files, old, wanted.lines, originals, without_text_of)
        wiki.note_of_move(LIST, None)
        wiki.note_of_move(TEXTS, as_note(texts))
        tells = _words(wanted, may_stand)
        new, pack_faults = _exchange(wiki, stored_as, files, changed, wanted, backup, tells, check_store=check_store)
        switch()
        for name in (KEPT, TEXTS):
            wiki.note_of_move(name, None)
        return _moved(stored_as, old, new, backup, wanted, tells, texts, kb_dir, pack_faults)


def _times_change(old: list[DumpLine], stands: list[DumpLine]) -> bool:
    """The times of the rows stay in their file as they are, unless one of its lines was repaired, answered or left out."""
    was, now = ([line.row for line in lines if line.table == _TIMES] for lines in (old, stands))
    return was != now or any(line.repair for line in old if line.table == _TIMES)


def _words(wanted: Answered, may_stand: MayStand) -> list[bool]:
    if not wanted.out:
        return []
    rows = Rows({table: [x.row for x in wanted.lines if x.table == table and x.row is not None] for table in TABLE_ORDER})
    return may_stand(rows, [line.text for line, _ in wanted.out])


def _new_files(
    wiki: MovableWiki, ids: Maker, stored_as: str, files: dict[str, bytes], old: list[DumpLine], stands: list[DumpLine],
    originals: Originals, named: Collection[str],
) -> tuple[dict[str, bytes | None], Texts]:
    """(name -> each file that changes, what became of the texts). `old`: the lines as they were read, `stands`: those that are to move."""
    numbered = stored_as in NUMBERED_FORMATS
    numbers = {} if numbered else _numbers(stands, ids)
    rows_by_table: dict[str, list[dict[str, Any]]] = {}
    uids_by_table: dict[str, list[str]] = {}
    times_out: list[dict[str, Any]] = []
    notes_out: list[dict[str, Any]] = []
    del_out: list[dict[str, Any]] = []
    for x in stands:
        if x.row is None:
            continue
        if x.table == _TIMES:
            times_out.append(dict(x.row))
        elif x.table == _NOTE:
            notes_out.append({**x.row, UID: str(x.uid if numbered else numbers[_key(x)])})
        elif x.table == _DELETED:
            del_out.append({**x.row, UID: str(x.uid if numbered else numbers[_key(x)])})
        elif x.table in TABLE_ORDER:
            rows_by_table.setdefault(x.table, []).append(dict(x.row))
            uids_by_table.setdefault(x.table, []).append(str(x.uid if numbered else numbers[_key(x)]))
    emitted = wiki.encode_all(NEW_FORMAT, rows_by_table, uids_by_table, times=times_out, notes=notes_out, deleted_lines=del_out)
    passages = [{**r, UID: u} for r, u in zip(rows_by_table.get(_PASSAGES, ()), uids_by_table.get(_PASSAGES, ()), strict=True)]
    if stored_as == "sqldump-5":
        texts = Texts()
    else:
        old_v4 = wiki.encode_all(NUMBERED, rows_by_table, uids_by_table, times=times_out, notes=notes_out, deleted_lines=del_out)
        texts = settle_texts(originals, passages, {**files, **old_v4}, emitted, named)
    out: dict[str, bytes | None] = {path_of(table): data for table, data in emitted.items()}
    for name in files:
        rel = path_of(name)
        if rel not in out:
            out[rel] = b"" if name in _ALL else None
    return out, texts


def _exchange(
    wiki: MovableWiki, stored_as: str, files: dict[str, bytes], changed: Mapping[str, bytes | None], wanted: Answered, backup: object, tells: list[bool],
    *, check_store: Callable[[Rows, Mapping[Any, int]], Sequence[str]] | None = None,
) -> tuple[list[DumpLine], list[str]]:
    """Stages the new files, compares them with `wanted` and exchanges them. Returns (their lines, pre-existing pack-rule faults)."""
    stands = wanted.lines
    rows_before = Rows({table: [x.row for x in stands if x.table == table and x.row is not None] for table in TABLE_ORDER})
    new: list[DumpLine] = []
    pack_faults: list[str] = []

    def check(as_new: dict[str, bytes], strange: list[str]) -> None:
        now = wiki.files()
        said = [f"a file that nobody wrote here waits to be moved in: {name}" for name in strange]
        said += [f"dumps/ holds what is no file of this format: {name}" for name in wiki.strangers(stored_as)]
        if now != files:
            said.append("the files in dumps/ changed while they were moved, as a pull or a merge does")
        new[:] = wiki.lines(NEW_FORMAT, as_new, repair=False)
        said += _faults(stored_as, stands, new)
        if not said:
            try:
                rows_after = Rows(wiki.rows(NEW_FORMAT, as_new))
            except ValueError:  # its message can name a row
                said.append("the new files cannot be read by the new format")
            else:
                if check_referential_integrity(rows_before) != check_referential_integrity(rows_after):
                    said.append("the rows refer to each other differently than before")
                if latest_verdicts(rows_before) != latest_verdicts(rows_after):
                    said.append("not the same reviews count as before")
                if not said and check_store is not None:
                    after_uids = {
                        key_of(line.table, line.row): tsid.from_text(str(line.uid))
                        for line in new
                        if line.row is not None and line.table in TABLE_ORDER and line.uid is not None
                    }
                    try:
                        pack_faults[:] = list(check_store(rows_after, after_uids))
                    except Exception as exc:  # noqa: BLE001
                        said.append(f"the new database refused the pack or rows: {exc}")
        if not said and wanted.out:  # before the exchange, so that no line is out of the wiki and nowhere to be read
            wiki.note_beside(NOTE, NOTE_HEAD, left_out_note(wanted.out, tells))
        if said:
            raise ValueError("\n".join([
                "nothing was exchanged, the old files are as they were: the new files do not say the same as the old ones.", *said,
                f"Run the command again. If it says the same, stay with your version of Gungye Wiki and report it; a copy is in {backup}.",
            ]))

    wiki.exchange(NEW_FORMAT, changed, check)
    return new, pack_faults
