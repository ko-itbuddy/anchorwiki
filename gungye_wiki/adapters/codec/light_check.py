"""Check the merged files without opening a database or a source adapter."""

from __future__ import annotations

import hashlib
import stat
import subprocess
import sys
import tomllib
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.codec.compression import dump_lines, dump_options
from gungye_wiki.adapters.codec.on_disk import files_in, refuse_linked
from gungye_wiki.adapters.codec.sqldump import parse_line
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.domain.model import SIDE_SPECS, TABLE_SPECS
from gungye_wiki.domain.personal_data import (
    EMAIL, KR_MOBILE, KR_RESIDENT, find_personal, has_configured_match, has_custom_patterns, read_settings,
)
from gungye_wiki.domain.redaction import find_values, is_code_path
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.row_uids import COLUMN as UID
from gungye_wiki.domain.table_files import name_of, path_of, refuse_faults, table_of

STAMP = ".gungye-wiki-check"
_MARKERS = ("<<<<<<<", "=======", ">>>>>>>", "|||||||")
MAX_CONFIG_BYTES = 1024 * 1024
MAX_TEXT_BYTES = 16 * 1024 * 1024
_PATTERN_TIMEOUT = 25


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
    if table == "chunk" and row["parent_id"] is not None:
        return (("chunk", (row["parent_id"],)),)
    if detail := sqldump6._detail_parent_and_key(table, row):
        parent, uid, key = detail
        owner = (f"{parent}.{UID}", (uid,))
        if table == "node_function_param":
            return owner, ("node_function_signature", (uid, key[0]))
        if table == "node_table_key_column":
            return owner, ("node_table_key", (uid, key[0]))
        return (owner,)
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
        self.format = str(config.get("codec", sqldump6.FORMAT))
        try:
            self.personal = read_settings(config.get("personal_data", {}))
        except ValueError:
            raise ValueError("kb.toml: invalid personal-data settings") from None
        self.keys: dict[str, set[tuple[Any, ...]]] = defaultdict(set)
        self.links: dict[tuple[str, tuple[Any, ...]], str] = {}

    def add(self, name: str, number: int, raw: bytes) -> None:
        table, where = table_of(name), f"dumps/{path_of(name)}:{number}"
        try:
            line = raw.decode("utf-8")
            row = _parse(table, line, self.format == sqldump6.FORMAT)
            key = tuple(map(str, _key(table, row)))
            links = _links(table, row)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise ValueError(f"{where}: invalid SQL dump row") from exc
        if not sqldump6.is_union_table(table) and key in self.keys[table]:
            raise ValueError(f"{where}: duplicate primary key")
        self.keys[table].add(key)
        if row.get(UID) is not None:
            self.keys[f"{table}.{UID}"].add((str(row[UID]),))
        for target in links:
            self.links.setdefault(target, where)
        for value in row.values():
            if not isinstance(value, str) or not value:
                continue
            _scan_text(where, value, self.personal.patterns, row=True)

    def finish(self) -> None:
        for (table, key), where in self.links.items():
            if tuple(map(str, key)) not in self.keys[table]:
                raise ValueError(f"{where}: missing {table.partition('.')[0]} endpoint")


def _scan_text(
    file: str, text: str, patterns: tuple[tuple[str, str], ...] = (), *, row: bool = False,
) -> None:
    secrets = find_values(text, words=row, code=not row and is_code_path(file))
    if secrets:
        found = secrets[0]
        where = file if row else f"{file}:{found.line}"
        raise ValueError(f"{where}: possible secret ({found.kind})")
    personal = find_personal(text, patterns)
    if personal:
        found_data = personal[0]
        where = file if row else f"{file}:{found_data.line}"
        kind = found_data.kind if found_data.kind in (EMAIL, KR_MOBILE, KR_RESIDENT) else "configured pattern"
        raise ValueError(f"{where}: possible personal data ({kind})")


def _changed(root: Path, base_ref: str) -> set[bytes] | None:
    if not base_ref or base_ref.startswith("-") or "\0" in base_ref:
        return None
    base = run_git(root, ["rev-parse", "--quiet", f"{base_ref}^{{commit}}"])
    if base.returncode:
        return None
    diff = run_git(root, ["diff", "--name-only", "-z", base.stdout.decode("ascii").strip(), "--"])
    if diff.returncode:
        raise ValueError("cannot read changed Git paths")
    return set(diff.stdout.split(b"\0"))


def _tracked(kb: Path, patterns: tuple[tuple[str, str], ...], base_ref: str) -> None:
    root = run_git(kb, ["rev-parse", "--show-toplevel"])
    if root.returncode:
        raise ValueError("cannot find the merged Git worktree")
    top = Path(root.stdout.decode().rstrip("\r\n")).resolve()
    status = run_git(top, ["ls-files", "-z", "--stage"])
    if status.returncode != 0:
        raise ValueError("cannot read the merged Git index")
    changed = _changed(top, base_ref)
    for entry in status.stdout.split(b"\0"):
        if not entry:
            continue
        info, _, name = entry.partition(b"\t")
        file = PurePosixPath(name.decode("utf-8", "surrogateescape"))
        mode, _, stage = info.split()
        if stage != b"0":
            raise ValueError("unresolved Git index entry")
        if file.name.startswith("kb.db"):
            raise ValueError("Git tracks a forbidden kb.db file")
        path = top / file
        if mode.startswith(b"100") and (path.is_relative_to(kb) or changed is None or name in changed):
            _scan_file(kb, path, file.as_posix(), patterns)


def _scan_file(kb: Path, path: Path, name: str, patterns: tuple[tuple[str, str], ...]) -> None:
    dumps = kb / "dumps"
    if path == kb / "kb.toml" or path.is_relative_to(dumps) and name_of(path.relative_to(dumps).as_posix()) is not None:
        return
    if path.resolve() != path or not path.is_file():
        return
    with path.open("rb") as source:
        header = source.read(8192)
        if b"\0" in header:
            return
        data = header + source.read(MAX_TEXT_BYTES + 1 - len(header))
        if len(data) > MAX_TEXT_BYTES:
            raise ValueError(f"{name}:1: exceeds the text scan byte limit")
    _scan_text(name, data.decode("utf-8", errors="replace"), patterns)


def _config(kb: Path) -> bytes:
    path = kb / "kb.toml"
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("kb.toml must be a regular file")
    with path.open("rb") as source:
        data = source.read(MAX_CONFIG_BYTES + 1)
    if len(data) > MAX_CONFIG_BYTES:
        raise ValueError("kb.toml:1: exceeds the text scan byte limit")
    return data


def _parsed_config(data: bytes) -> dict[str, Any]:
    try:
        text = data.decode("utf-8")
        _scan_text("kb.toml", text)
        return tomllib.loads(text)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise ValueError("kb.toml: invalid TOML") from None


def _toml_statements(text: str) -> Iterator[tuple[int, str]]:
    """Locate statements in validated TOML, keeping quoted and bracketed newlines together."""
    lines = text.replace("\r\n", "\n").split("\n")
    quote = ""
    depth = start = 0
    for number, line in enumerate(lines):
        at = 0
        while at < len(line):
            char = line[at]
            if quote:
                if char == "\\" and quote[0] == '"':
                    at += 2
                    continue
                if line.startswith(quote, at):
                    at += len(quote)
                    if len(quote) == 3:
                        while at < len(line) and line[at] == quote[0]:
                            at += 1
                    quote = ""
                    continue
            elif char == "#":
                break
            elif char in ("'", '"'):
                quote = char * 3 if line.startswith(char * 3, at) else char
                at += len(quote)
                continue
            elif char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            at += 1
        if not quote and depth == 0:
            yield start + 1, "\n".join(lines[start:number + 1]).lstrip()
            start = number + 1


def _config_values(value: Any, path: tuple[str, ...] = ()) -> Iterator[str]:
    if path == ("personal_data", "patterns"):
        return
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _config_values(child, (*path, key))
    elif isinstance(value, list):
        for child in value:
            yield from _config_values(child, path)
    else:
        yield str(value)


def _scan_config_values(text: str, patterns: tuple[tuple[str, str], ...]) -> None:
    if not patterns:
        return
    header = ""
    for number, statement in _toml_statements(text):
        if not statement or statement.startswith("#"):
            continue
        if statement.startswith("["):
            header = statement + "\n"
            continue
        values = _config_values(tomllib.loads(header + statement))
        if any(has_configured_match(value, patterns) for value in values):
            raise ValueError(f"kb.toml:{number}: possible personal data (configured pattern)")


def _fingerprint(kb: Path, data: bytes, check: _Scan | None = None, *, base_ref: str = "") -> str:
    dump_options(kb)
    digest = hashlib.sha256(data)
    files = files_in(kb / "dumps")
    if check is not None:
        refuse_faults(files.keys(), check.format)
        _tracked(kb.resolve(), check.personal.patterns, base_ref)
    for name, path in files.items():
        file = hashlib.sha256()
        for number, line in enumerate(dump_lines(path), 1):
            file.update(line)
            if check is not None:
                check.add(name, number, line)
        digest.update(name.encode("utf-8") + b"\x00" + file.digest())
    if check is not None:
        check.finish()
    return digest.hexdigest()


def fingerprint(kb: Path, *, scan: bool = False, base_ref: str = "") -> str:
    refuse_linked(kb)
    data = _config(kb)
    if not scan:
        return _fingerprint(kb, data)
    config = _parsed_config(data)
    if not has_custom_patterns(config.get("personal_data")):
        return _fingerprint(kb, data, _Scan(config), base_ref=base_ref)
    # A regex may hold the interpreter's lock. Give the scan its own process so a timeout can stop it.
    root = Path(__file__).resolve().parents[3]
    worker = (
        "import runpy, sys\n"
        "sys.path.insert(0, sys.argv.pop(1))\n"
        "runpy.run_module('gungye_wiki.adapters.codec.light_check', run_name='__main__')"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", worker, str(root), str(kb), base_ref], capture_output=True, text=True,
            timeout=_PATTERN_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("kb.toml: personal-data pattern scan exceeded its time limit") from None
    message = result.stdout.strip()
    if result.returncode:
        raise ValueError(message if result.returncode == 1 and message else "personal-data pattern scan failed")
    if len(message) != 64 or not all(c in "0123456789abcdef" for c in message):
        raise ValueError("personal-data pattern scan failed")
    return message


def _worker() -> int:
    try:
        kb = Path(sys.argv[1])
        data = _config(kb)
        scan = _Scan(_parsed_config(data))
        _scan_config_values(data.decode("utf-8"), scan.personal.patterns)
        print(_fingerprint(kb, data, scan, base_ref=sys.argv[2]))
    except ValueError as exc:
        print(exc)
        return 1
    return 0


def stamp_text(kb: Path, version: str) -> str:
    return f"{version} {fingerprint(kb)}\n"


def check_merged(kb: Path, version: str, *, base_ref: str = "") -> bool:
    """Return whether the advisory record matches. A failed check raises."""
    digest = fingerprint(kb, scan=True, base_ref=base_ref)
    stamp = kb / STAMP
    try:
        if not stat.S_ISREG(stamp.lstat().st_mode):
            return False
        with stamp.open("rb") as file:
            return file.read(256) == f"{version} {digest}\n".encode("ascii")
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    raise SystemExit(_worker())
