"""Check the merged files without opening a database or a source adapter."""

from __future__ import annotations

import hashlib
import stat
import tomllib
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Any

from kagkit.adapters.codec import sqldump6
from kagkit.adapters.codec.compression import dump_lines, dump_options
from kagkit.adapters.codec.on_disk import files_in, refuse_linked
from kagkit.adapters.codec.sqldump import parse_line
from kagkit.adapters.vcs.git_env import run_git
from kagkit.domain.model import SIDE_SPECS, TABLE_SPECS
from kagkit.domain.personal_data import find_personal, read_settings
from kagkit.domain.redaction import find_values
from kagkit.domain.row_hash import parse_row_key
from kagkit.domain.row_uids import COLUMN as UID
from kagkit.domain.table_files import table_of

STAMP = ".anchorwiki-check"
_MARKERS = ("<<<<<<<", "=======", ">>>>>>>", "|||||||")


def _key(table: str, row: dict[str, Any]) -> tuple[Any, ...]:
    spec = TABLE_SPECS.get(table) or SIDE_SPECS.get(table)
    if spec:
        return tuple(row[column] for column in spec[1])
    detail = sqldump6._detail_parent_and_key(table, row)
    if detail:
        return (detail[1], *detail[2])
    return tuple(row.values())


def _links(table: str, row: dict[str, Any]) -> tuple[tuple[str, tuple[Any, ...]], ...]:
    if table == "edge":
        return ("node", (row["src"],)), ("node", (row["dst"],))
    if table == "evidence":
        target, key = parse_row_key(row["row_key"])
        return (target, key), ("source", (row["source"],))
    if table == "chunk_node":
        return ("node", (row["node_id"],)), ("chunk", (row["chunk_id"],))
    return ()


def _parse(table: str, line: str, six: bool) -> dict[str, Any]:
    if not line.endswith("\n") or line.startswith(_MARKERS):
        raise ValueError("conflict marker or incomplete SQL line")
    if not six:
        return parse_line(line.rstrip("\r\n"), table)
    if not sqldump6.is_sqldump6_table(table):
        raise ValueError("unknown table")
    row = sqldump6.parse_insert(line.rstrip("\r\n"), table)
    expected = sqldump6._FIXED_SCHEMAS.get(table)
    if table in TABLE_SPECS or table in SIDE_SPECS:
        expected = sqldump6.core_columns(table)
    if expected and set(row) != set(expected) and not (table == "note" and set(row) == set(expected) - {UID}):
        raise ValueError("unexpected columns")
    return row


class _Scan:
    def __init__(self, config: dict[str, Any]) -> None:
        self.six = config.get("codec", sqldump6.FORMAT) == sqldump6.FORMAT
        self.personal = read_settings(config.get("personal_data", {}))
        self.keys: dict[str, set[tuple[Any, ...]]] = defaultdict(set)
        self.links: dict[tuple[str, tuple[Any, ...]], str] = {}

    def add(self, name: str, number: int, raw: bytes) -> None:
        table, where = table_of(name), f"{name}:{number}"
        try:
            line = raw.decode("utf-8")
            row = _parse(table, line, self.six)
            key = tuple(map(str, _key(table, row)))
            links = _links(table, row)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise ValueError(f"{where}: invalid SQL dump row") from exc
        if not sqldump6.is_union_table(table) and key in self.keys[table]:
            raise ValueError(f"{where}: duplicate primary key")
        self.keys[table].add(key)
        for target in links:
            self.links.setdefault(target, where)
        for value in row.values():
            if not isinstance(value, str) or not value:
                continue
            if find_values(value, words=True) or find_personal(value, self.personal.patterns):
                raise ValueError(f"{where}: possible secret or personal data")

    def finish(self) -> None:
        for (table, key), where in self.links.items():
            if tuple(map(str, key)) not in self.keys[table]:
                raise ValueError(f"{where}: missing {table} endpoint")


def _tracked(kb: Path) -> None:
    root = run_git(kb, ["rev-parse", "--show-toplevel"])
    if root.returncode:
        raise ValueError("cannot find the merged Git worktree")
    status = run_git(Path(root.stdout.decode().rstrip("\r\n")), ["ls-files", "-z", "--stage"])
    if status.returncode != 0:
        raise ValueError("cannot read the merged Git index")
    for entry in status.stdout.split(b"\0"):
        if not entry:
            continue
        info, _, name = entry.partition(b"\t")
        file = PurePosixPath(name.decode("utf-8", "replace"))
        if info.split()[-1] != b"0":
            raise ValueError("unresolved Git index entry")
        if file.name.startswith("kb.db"):
            raise ValueError("Git tracks a forbidden kb.db file")


def fingerprint(kb: Path, *, scan: bool = False) -> str:
    refuse_linked(kb)
    config = kb / "kb.toml"
    if not stat.S_ISREG(config.lstat().st_mode):
        raise ValueError("kb.toml must be a regular file")
    dump_options(kb)
    data = config.read_bytes()
    check = _Scan(tomllib.loads(data.decode("utf-8"))) if scan else None
    digest = hashlib.sha256(data)
    for name, path in files_in(kb / "dumps").items():
        file = hashlib.sha256()
        for number, line in enumerate(dump_lines(path), 1):
            file.update(line)
            if check is not None:
                check.add(name, number, line)
        digest.update(name.encode("utf-8") + b"\x00" + file.digest())
    if check is not None:
        check.finish()
    return digest.hexdigest()


def stamp_text(kb: Path, version: str) -> str:
    return f"{version} {fingerprint(kb)}\n"


def check_merged(kb: Path, version: str) -> bool:
    """Return whether the advisory record matches. A failed check raises."""
    _tracked(kb)
    digest = fingerprint(kb, scan=True)
    stamp = kb / STAMP
    try:
        if not stat.S_ISREG(stamp.lstat().st_mode):
            return False
        with stamp.open("rb") as file:
            return file.read(256) == f"{version} {digest}\n".encode("ascii")
    except FileNotFoundError:
        return False
