"""The files of a knowledge base in an older format, for `migrate.py --format` alone: what reads them, keeps them, puts the new ones.

The tables of these formats are written out here: a table that the program gets later belongs to none of them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.codec import deletions as deleted
from gungye_wiki.adapters.codec.journal import _replace
from gungye_wiki.adapters.codec.on_disk import staged_in
from gungye_wiki.adapters.codec.with_git import refuse_gone, refuse_while_git_writes
from gungye_wiki.adapters.codec.sqldump import (
    SqlDumpCodec, _encoded, _files, _look_at_text, _parse_files, _parse_time, _parse_values_expr, parse_line, refuse_newer,
)
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.state_folder import STATE, ignored
from gungye_wiki.domain import table_parts, tsid
from gungye_wiki.domain.model import JSON_COLUMNS, OPTIONAL_COLUMNS, SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, DumpLine, local_columns, normalize_row
from gungye_wiki.domain.removal import Content
from gungye_wiki.domain.row_time import line_problem
from gungye_wiki.domain.row_uids import COLUMN as UID
from gungye_wiki.domain.stale_note import note_problem
from gungye_wiki.domain.table_files import by_table, digits_of, in_git, name_of, path_of, staged_as, table_of
from gungye_wiki.domain.table_parts import laid_out
from gungye_wiki.domain.validator import holds_too_large

_TWELVE: tuple[str, ...] = (
    "source", "node", "edge", "evidence", "chunk", "chunk_node", "concept", "concept_rel", "term", "node_concept", "review", "schema_migration",
)
_NUMBERED: tuple[str, ...] = (*_TWELVE, "former_name", "row_time", "note", "deleted_row")
TABLES: dict[str, tuple[str, ...]] = {
    "sqldump-2": _TWELVE, "sqldump-3": (*_TWELVE, "row_time", "note", "deleted_row"),
    "sqldump-4": _NUMBERED, "sqldump-5": _NUMBERED, "sqldump-6": _NUMBERED,
}
_ATTRIBUTES = ".gitattributes"
_BOM = b"\xef\xbb\xbf"
_WHOLE = re.compile(r"-?[0-9]+")
_ONE_LINE = (*_TWELVE, deleted.TABLE)  # one row has one line: the same line again says nothing new

Rows_ = dict[str, list[dict[str, Any]]]


def _read_line(table: str, text: str, local: tuple[str, ...] = ()) -> tuple[dict[str, Any], str | None]:
    """The row of one line and the number that it has. ValueError says why, without a word of what stands there.

    `local`: the columns that the format keeps out of the files; they are None in the row."""
    row = _parse_time(text) if table == "row_time" else parse_line(text, table)
    number = None if table == "row_time" else row.pop(UID, None)
    if local:
        _look_at_text(row, local)
    if table in SIDE_SPECS:
        own = {"note": note_problem, deleted.TABLE: deleted.line_problem}.get(table)
        if problem := line_problem(table, row) or (own(row) if own else ""):
            raise ValueError(problem)
    else:
        columns = TABLE_SPECS[table][0]
        allowed = set(columns) | set(OPTIONAL_COLUMNS.get(table, ()))
        if missing := [column for column in columns if column not in row]:
            raise ValueError(f"column {missing[0]} is missing")
        if set(row) - allowed:
            raise ValueError(f"it has a column that the table {table} does not have")
        normalize_row(table, row)
    refuse_newer(table, row)
    return row, number


def _marks(body: bytes, mark: bytes) -> bool:
    return body == mark or body.startswith(mark + b" ")


def _conflicts(bodies: list[bytes]) -> list[tuple[int, int | None, int, int]]:
    """Where each whole conflict that git wrote begins, holds its common ancestor, parts its sides and ends."""
    found, start = [], 0
    while start < len(bodies):
        if _marks(bodies[start], b"<<<<<<<"):
            base = middle = None
            for at in range(start + 1, len(bodies)):
                if _marks(bodies[at], b"<<<<<<<"):
                    break
                if middle is None and base is None and _marks(bodies[at], b"|||||||"):
                    base = at
                elif middle is None and bodies[at] == b"=======":
                    middle = at
                elif middle is not None and _marks(bodies[at], b">>>>>>>"):
                    found.append((start, base, middle, at))
                    start = at
                    break
        start += 1
    return found


def _set_aside(bodies: list[bytes]) -> tuple[dict[int, str], dict[int, str]]:
    """(line -> why it holds no row that would be missed, line -> why nobody but a person can say whether it stays)"""
    empty: dict[int, str] = {}
    open_: dict[int, str] = {}
    for start, base, middle, end in _conflicts(bodies):
        empty |= {at: "a marker of a git conflict" for at in (start, base, middle, end) if at is not None}
        empty |= {at: "the common ancestor in a git conflict" for at in range(base + 1, middle)} if base is not None else {}
        sides = [[at for at in side if bodies[at].strip()] for side in (range(start + 1, middle if base is None else base), range(middle + 1, end))]
        if not all(sides) and any(sides):
            open_ |= {at: "one side of a git conflict does not have it: keep it or leave it out" for at in sides[0] + sides[1]}
        else:
            ours = {bodies[at] for at in sides[0]}
            empty |= {at: "the other side of a git conflict says the same" for at in sides[1] if bodies[at] in ours}
    return empty, open_


def read_lines(files: Mapping[str, bytes], tables: tuple[str, ...], repair: bool = True, form: str = "") -> list[DumpLine]:
    """Every line of these files, each on its own: one that cannot be read does not stop the others.

    What has exactly one right answer is put right and named: a byte order mark, a line end of Windows, a blank line, a row that
    stands twice where one row has one line, and a git conflict whose sides are equal or hold rows of their own. Without `repair`
    the lines are taken as they stand: so the new files are read, which nobody may have to put right. `form`: the format of the files.
    """
    found: list[DumpLine] = []
    names = by_table(sorted(files))
    for table, name in ((table, name) for table in tables for name in names.get(table, ())):
        data = files[name].removeprefix(_BOM) if repair else files[name]
        raws = data.splitlines(keepends=True)
        bodies = [raw.rstrip(b"\r\n") for raw in raws]
        empty, open_ = _set_aside(bodies) if repair else ({}, {})
        first: dict[bytes, int] = {}
        for at, body in enumerate(bodies):
            put_right = ["a byte order mark"] if not at and data != files[name] else []
            put_right += ["a line end of Windows"] if raws[at].endswith((b"\r", b"\r\n")) else []
            row, uid, problem, nothing = None, None, open_.get(at, ""), empty.get(at, "")
            if repair and not nothing and not body.strip():
                nothing = "a blank line"
            elif repair and not nothing and table in _ONE_LINE and body in first:  # merges may leave several lines of one time or note
                nothing = f"the same line as line {first[body] + 1}"
            if not nothing and not problem:
                try:
                    row, uid = _read_line(table, body.decode("utf-8"), local_columns(form, table))
                    first.setdefault(body, at)
                except UnicodeDecodeError:
                    problem = "its bytes are not UTF-8"
                except ValueError as exc:
                    problem = str(exc)
            said = "" if problem or not repair else nothing or " and ".join(put_right)
            found.append(DumpLine(table, at + 1, row, uid, problem, said, body.decode("utf-8", "replace"), name))
    return found


def _tree(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def _inside(table: str, column: str, value: Any) -> Any:
    """What a column says: JSON is read, and what is empty there says as much as an empty object."""
    if column in JSON_COLUMNS:
        return json.loads(value or "{}") if isinstance(value, str) or value is None else value
    if table == deleted.TABLE and column == "moves":
        return json.loads(value or "[]")
    if table == deleted.TABLE and column == "content":
        return json.loads(Content.read(value).to_json())
    return value


def _as_text(value: Any) -> str:
    """1, 1.0 and true are three values here, as they are in JSON."""
    return json.dumps(value, sort_keys=True)


def _given_back(table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    """The row as the files of the newest format give it back, when it stands there alone."""
    from gungye_wiki.adapters.codec import sqldump6

    number = tsid.to_text(1)
    if table in TABLE_SPECS:
        files = sqldump6.encode_tables({table: [row]}, {table: [number]})
    elif table == "row_time":
        files = sqldump6.encode_tables({}, {}, times=[row])
    elif table == "note":
        files = sqldump6.encode_tables({}, {}, notes=[{**row, UID: number}])
    else:
        files = sqldump6.encode_tables({}, {}, deleted_lines=[{**row, UID: number}])
    found = sqldump6.parse_files(files, strict=True, uids={})[0]
    if len(found.get(table, ())) != 1:
        raise ValueError("the row is not there")
    return found[table][0]


class OldWiki:
    """One KB on this disk while it moves. `codec` is the one of the new format."""

    def __init__(self, kb_dir: Path, codec: SqlDumpCodec) -> None:
        self.kb_dir, self.dumps, self._codec = kb_dir, kb_dir / "dumps", codec
        self._kept = kb_dir / STATE / "backup"
        self._readable: dict[str, list[DumpLine]] = {}  # table -> its file in the last commit in which every line reads

    def locked(self) -> Any:
        """Alone with the dumps. A write that was stopped after its COMMIT is finished first."""
        return self._codec.locked(str(self.dumps))

    def strangers(self, old: str) -> list[str]:
        """What lies in dumps/ and is no file of this format: a link or a folder too. Parts are none: a run that was stopped before kb.toml
        leaves them."""
        if not self.dumps.is_dir():
            return []
        if old == "sqldump-6":
            from gungye_wiki.adapters.codec.sqldump6 import is_sqldump6_table

            found = []
            for path in self.dumps.iterdir():
                if path.name == _ATTRIBUTES and path.is_file() and not path.is_symlink():
                    continue
                parts = is_sqldump6_table(path.name) and path.is_dir() and not is_link(path) and all(
                    name_of(f"{path.name}/{part.name}") and part.is_file() and not part.is_symlink() for part in path.iterdir())
                if parts:
                    continue
                tbl = table_of(path.name.removesuffix(".sql")) if path.name.endswith(".sql") else ""
                if path.is_symlink() or not path.is_file() or not tbl or not is_sqldump6_table(tbl):
                    found.append(path.name)
            return sorted(found)
        known = {*map(path_of, TABLES[old]), _ATTRIBUTES}
        found = []
        for path in self.dumps.iterdir():
            parts = path.name in TABLES[old] and path.is_dir() and not is_link(path) and all(
                name_of(f"{path.name}/{part.name}") and part.is_file() and not part.is_symlink() for part in path.iterdir())
            if not parts and (path.name not in known or path.is_symlink() or not path.is_file()):
                found.append(path.name)
        return sorted(found)

    def files(self) -> dict[str, bytes]:
        refuse_gone(self.dumps, (*TABLE_SPECS, *SIDE_SPECS))  # else what is gone would be moved as an empty table
        return _files(self.dumps)

    def lines(self, form: str, files: Mapping[str, bytes], repair: bool = True) -> list[DumpLine]:
        if form == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6
            from gungye_wiki.domain import tsid

            uid_map: dict[str, list[int]] = {}
            parsed, errs = sqldump6.parse_files(files, strict=False, uids=uid_map)
            out: list[DumpLine] = []
            for err in errs:
                if err == "empty input":
                    continue
                err_name, sep, rest = err.partition(".sql:")
                line_part, sep2, msg = rest.partition(":")
                if sep and sep2 and err_name and not any(ch.isspace() or ch == ":" for ch in err_name) and line_part.isascii() and line_part.isdigit():
                    out.append(DumpLine(table_of(err_name), int(line_part), None, None, msg.lstrip(), "", "", err_name))
                else:
                    out.append(DumpLine("node", 0, None, None, err, "", "", ""))
            for table in TABLES[form]:
                items = parsed.get(table, ())
                nums = uid_map.get(table, ())
                for idx, row in enumerate(items, 1):
                    if table == "row_time":
                        uid_txt: str | None = None
                    elif table in TABLE_SPECS:
                        uid_txt = tsid.to_text(nums[idx - 1]) if idx - 1 < len(nums) else None
                    else:
                        raw_u = row.pop(UID, None)
                        uid_txt = str(raw_u) if raw_u is not None else None
                    out.append(DumpLine(table, idx, row, uid_txt, "", "", "", table))
            return out
        return read_lines(files, TABLES[form], repair, form)

    def rows(self, form: str, files: dict[str, bytes]) -> Rows_:
        """The rows as the codec of this format, one with numbers, reads these files."""
        tables = _parse_files(files, TABLES[form], strict=True, uids={}, dump_format=form)[0]
        return {table: items for table, items in tables.items() if table not in SIDE_SPECS}

    def is_format(self, form: str, files: Mapping[str, bytes]) -> bool:
        if form == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6

            return sqldump6.has_sqldump6_files(files)
        return any(map(digits_of, files))

    def encode_all(
        self,
        form: str,
        rows_by_table: Mapping[str, list[dict[str, Any]]],
        uids_by_table: Mapping[str, list[str]],
        *,
        times: list[dict[str, Any]] = [],
        notes: list[dict[str, Any]] = [],
        deleted_lines: list[dict[str, Any]] = [],
    ) -> dict[str, bytes]:
        if form == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6

            return sqldump6.encode_tables(rows_by_table, uids_by_table, times=times, notes=notes, deleted_lines=deleted_lines)
        out: dict[str, bytes] = {}
        for table in TABLE_ORDER:
            items = rows_by_table.get(table, [])
            if not items and table == "former_name":
                continue
            out[table] = self.encode(form, table, [{**r, UID: u} for r, u in zip(items, uids_by_table.get(table, []), strict=True)])
        if times:
            out["row_time"] = self.encode(form, "row_time", times)
        if notes:
            out["note"] = self.encode(form, "note", notes)
        if deleted_lines:
            out["deleted_row"] = self.encode(form, "deleted_row", deleted_lines)
        return out

    def encode(self, form: str, table: str, rows: list[dict[str, Any]]) -> bytes:
        """The file of this format, one with numbers, with these rows in this order; each has its number under `uid`."""
        if form == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6

            if table in SIDE_SPECS:
                return sqldump6.encode_tables(
                    {}, {},
                    times=rows if table == "row_time" else (),
                    notes=rows if table == "note" else (),
                    deleted_lines=rows if table == "deleted_row" else (),
                ).get(table, b"")
            return sqldump6.encode_tables({table: rows}, {table: [r[UID] for r in rows]}).get(table, b"")
        columns = SIDE_SPECS[table][0] if table in SIDE_SPECS else TABLE_SPECS[table][0]
        columns = tuple(column for column in columns if column not in local_columns(form, table))
        if table != "row_time":  # the one table whose lines have no number
            columns = (*columns, UID)
        return "".join(f"{line}\n" for line in _encoded(table, columns, rows)).encode("utf-8")

    def exchange(self, form: str, changed: Mapping[str, bytes | None], check: Callable[[dict[str, bytes], list[str]], None]) -> None:
        """Stage the new files of `changed` (place of the one file of a table -> content), hand `check` all of them as they read from the disk,
        then exchange. `form`: their format; where it has parts, a large table is laid out in them, also one that did not change.

        `check` gets the files as they will be and the names among the staged ones that nobody wrote here. When it raises,
        the staged files are thrown away.
        """
        self.dumps.mkdir(parents=True, exist_ok=True)
        new: dict[str, bytes | None] = dict(changed)
        for path, data in {**{path_of(name): data for name, data in self.files().items()}, **changed}.items():
            if data is not None:
                new |= self._in_parts(form, path, data)
        ours = {staged_as(path) for path, content in new.items() if content is not None}

        def looked_at(journal: Path) -> None:
            strange = sorted(path.name for path in journal.iterdir() if path.name not in ours or path.is_symlink())
            from gungye_wiki.adapters.codec.compression import read_dump

            staged = {name: read_dump(path) for name, path in staged_in(journal).items() if path.name not in strange}
            refuse_while_git_writes(self.dumps)
            stay = {name: data for name, data in self.files().items() if new.get(path_of(name), b"") is not None}
            check({**stay, **staged}, strange)

        _replace(self.dumps, self._codec.tables, new, looked_at)

    def _in_parts(self, form: str, path: str, data: bytes) -> dict[str, bytes | None]:
        """The files that take the place of this one, None for itself; {} where it stays as it is."""
        table = str(name_of(path))
        if digits_of(table) or len(data) <= table_parts.LIMIT:
            return {}
        lines = data.decode("utf-8").removesuffix("\n").split("\n")
        if form == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6

            parse = sqldump6.parse_insert
        else:
            parse = parse_line
        files = laid_out(table, ((parse(line, table), line) for line in lines), 0, form)
        if table in files:
            return {}
        return {path: None, **{path_of(name): "".join(f"{line}\n" for line in some).encode("utf-8") for name, some in files.items()}}

    def leading_values(self, table: str, text: str) -> list[Any]:
        """The values, from the first column on, that a line written by this program still says whole, however it ends."""
        columns = SIDE_SPECS[table][0] if table in SIDE_SPECS else TABLE_SPECS[table][0]
        head = f'INSERT INTO "{table}" (' + ", ".join(f'"{column}"' for column in columns) + ") VALUES ("
        found: list[Any] = []
        start = at = len(head)
        while text.startswith(head) and len(found) < len(columns):
            if text.startswith("'", at):
                end = text.find("'", at + 1)
                while end >= 0 and text.startswith("''", end):
                    end = text.find("'", end + 2)
                if end < 0:
                    break
                at = end + 1
            elif text.startswith(("char(10)", "char(13)"), at):
                at += len("char(10)")
            elif text.startswith("NULL", at):
                at += len("NULL")
            else:
                number = _WHOLE.match(text, at)
                if not number:
                    break
                at = number.end()
            if text.startswith(" || ", at):
                at += len(" || ")
                continue
            if not text.startswith((", ", ")"), at):  # a value is whole only where its end is written
                break
            try:
                found += _parse_values_expr(text[start:at])
            except ValueError:
                break
            if text[at] == ")":
                break
            start = at = at + 2
        return found

    def can_hold(self, form: str, table: str, row: Mapping[str, Any]) -> str:
        """Why the row would not come back from the files of `form` as it is, without a word of what stands in it, or ""."""
        if form != "sqldump-6":
            return ""
        beside = {UID, *local_columns(form, table)}  # what no file of that format says
        was = {column: value for column, value in row.items() if column not in beside}
        cannot = f"a column holds a value that {form} cannot store"
        try:
            held = {column: _inside(table, column, value) for column, value in was.items()}
        except ValueError:
            return cannot
        if wrong := next((c for c in sorted(JSON_COLUMNS) if c in held and not isinstance(held[c], dict)), ""):
            return f"{wrong} must be a JSON object for {form}"
        if wrong := next((c for c in sorted(held) if holds_too_large(held[c])), ""):
            return f"{wrong} holds a number that does not fit in 64 bits, so {form} cannot store it"
        try:
            given = _given_back(table, was)
        except (ValueError, TypeError, KeyError, OverflowError):
            return cannot
        wrong = next((c for c, value in held.items() if _as_text(_inside(table, c, given.get(c))) != _as_text(value)), "")
        return f"{wrong} holds a value that {form} would change" if wrong else ""

    def as_line(self, table: str, row: Mapping[str, Any]) -> DumpLine:
        """The line that the older format writes for this row, as it is read back."""
        columns = SIDE_SPECS[table][0] if table in SIDE_SPECS else TABLE_SPECS[table][0]
        try:
            written = next(iter(_encoded(table, columns, [dict(row)])))
        except (ValueError, TypeError, KeyError):
            return DumpLine(table, 1, None, problem="a column holds what it cannot hold")
        line = read_lines({table: written.encode("utf-8", "replace")}, (table,), repair=False)[0]
        if not line.problem and line.row is not None and self._codec.dump_format == "sqldump-6":
            if prob := self.can_hold("sqldump-6", table, line.row):
                return DumpLine(table, 1, None, problem=prob)
        return line

    def proposal(self, table: str, text: str) -> dict[str, Any] | None:
        """The one row that begins with `text`, in the last commit in which this file could be read. None where git has none."""
        if not text.strip():
            return None
        if table not in self._readable:
            self._readable[table] = self._last_readable(table)
        fits = [line.row for line in self._readable[table] if line.row is not None and line.text != text and line.text.startswith(text)]
        return fits[0] if len(fits) == 1 else None

    def _last_readable(self, table: str) -> list[DumpLine]:
        name = f"dumps/{path_of(table)}"
        told = run_git(self.kb_dir, ["log", "-n30", "--format=%H", "--", *(f"dumps/{place}" for place in in_git(table))])
        for commit in told.stdout.decode().split() if told.returncode == 0 else []:
            held = run_git(self.kb_dir, ["cat-file", "blob", f"{commit}:./{name}"])
            if held.returncode:
                continue
            lines = read_lines({table: held.stdout}, (table,))
            if not any(line.problem for line in lines):
                return lines
        return []

    def note_beside(self, name: str, head: str, text: str) -> Path:
        """Writes `<kb>/<name>`, a file that git takes in. A file of that name that does not begin with `head` is the user's."""
        path = self.kb_dir / name
        if path.exists() and not path.read_bytes().startswith(head.encode("utf-8")):
            raise ValueError(f"{path} is a file of yours: give it another name, then run the command again")
        part = path.with_name(f"{name}.part")
        part.write_bytes(text.encode("utf-8", "replace"))
        os.replace(part, path)
        return path

    def notes_of_move(self, name: str) -> dict[str, Any]:
        """A file of `.state/move/`, {} where there is none or it holds no JSON object."""
        try:
            held = json.loads((self.kb_dir / STATE / "move" / name).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError, RecursionError):
            return {}
        return held if isinstance(held, dict) else {}

    def note_of_move(self, name: str, held: Mapping[str, Any] | None) -> Path:
        """Writes a file of `.state/move/`, for this user alone and whole or not at all; None takes it away."""
        path = self.kb_dir / STATE / "move" / name
        if held is None:
            path.unlink(missing_ok=True)
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        part = path.with_name(f"{name}.part")
        part.write_text(json.dumps(held, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.chmod(part, 0o600)
        os.replace(part, path)
        return path

    def back_up(self, old: str, now: datetime) -> Path:
        """A copy of dumps/ and kb.toml below `.state/backup/`, compared byte for byte. One that holds the same is used again.

        ValueError or OSError, with nothing of it left, when it cannot be made. A finished backup is never changed or deleted.
        """
        target = self._kept / f"{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}-{old}"
        if not ignored(self.kb_dir, target):
            raise ValueError(
                f"git would take in the backup, and its rows may be private. Add the line {STATE}/ to {self.kb_dir / '.gitignore'}, "
                "then run this again"
            )
        original = {"kb.toml": (self.kb_dir / "kb.toml").read_bytes()}
        original |= {f"dumps/{name}": data for name, data in (_tree(self.dumps) if self.dumps.is_dir() else {}).items()}
        self._kept.mkdir(parents=True, exist_ok=True)
        os.chmod(self._kept, 0o700)
        for unfinished in self._kept.glob("*.part"):  # of a run that was broken off: no backup yet
            shutil.rmtree(unfinished)
        for earlier in sorted(self._kept.glob(f"*-{old}*")):
            if earlier.is_dir() and _tree(earlier) == original:
                return earlier
        number = 1
        while target.exists():
            number += 1
            target = target.with_name(f"{target.name.removesuffix(f'-{number - 1}')}-{number}")
        part = target.with_name(f"{target.name}.part")
        try:
            part.mkdir(mode=0o700)
            if self.dumps.is_dir():
                shutil.copytree(self.dumps, part / "dumps")
            shutil.copyfile(self.kb_dir / "kb.toml", part / "kb.toml")
            for path in (part, *part.rglob("*")):
                os.chmod(path, 0o700 if path.is_dir() else 0o600)
            if _tree(part) != original:
                raise ValueError("the backup is not byte for byte what the knowledge base holds; did something write there meanwhile?")
            part.rename(target)
        except BaseException:
            shutil.rmtree(part, ignore_errors=True)
            raise
        return target

    def last_backup(self, old: str) -> tuple[Path, dict[str, bytes]] | None:
        """(folder, its dump files) of the newest backup of this format."""
        found = sorted(path for path in self._kept.glob(f"*-{old}*") if path.is_dir() and path.suffix != ".part")
        return (found[-1], _files(found[-1] / "dumps")) if found else None
