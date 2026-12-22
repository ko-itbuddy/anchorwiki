"""The lines that were ever added to the dumps of a KB, from the git history of the KB."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Set
from pathlib import Path

from kagkit.adapters.vcs.git_stream import git_stream
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import Source
from kagkit.ports.record_history import AddedLine

_COMMIT = re.compile(rb"\x01(\S+)")
_NAME = re.compile(rb"\+\+\+ b/(?:.*/)?([^/]+)\.[a-z]+\s*")
_ANCHOR_COMMIT = re.compile(rb'"commit":"[0-9a-f]*"')
_FIRST_VALUE = re.compile(rb"INSERT INTO \"[a-z_]+\" \([^)]*\) VALUES \('((?:[^']|'')*)'")


class GitDumpHistory:
    def __init__(self, dump_dir: Path) -> None:
        self.dump_dir = dump_dir
        self._vcs = GitVersionControl()
        self._src = Source("kb", "code", str(dump_dir), "")

    def head(self) -> tuple[str, bool]:
        return self._vcs.head(self._src, "HEAD"), not self._vcs.is_shallow(self._src)

    def continues(self, commit: str) -> bool:
        return self._vcs.ancestry(self._src, commit, "HEAD") is True

    def ever_held(self, table: str, value: str = "") -> bool:
        wanted = re.escape(f"'{value}'") if value else "."
        args = ["log", "-1", "--full-history", "--no-renames", "--text", "--no-textconv", "--format=%H", f"-G{wanted}", self.head()[0]]
        with git_stream(self.dump_dir, [*args, "--", f":(glob){table}.*"]) as stream:
            found = stream.out.read().strip()
        if stream.failed:
            raise RuntimeError("git log over the dumps failed")
        return bool(found)

    def added_lines(self, since: str = "", wanted: Mapping[str, Set[str]] | None = None) -> Iterator[AddedLine]:
        """See `RecordHistory`. Merges show only the lines that none of their parents has."""
        head, _ = self.head()
        first_values = {
            table.encode(): {v.replace("'", "''").encode("utf-8", "surrogateescape") for v in values}
            for table, values in (wanted or {}).items()
        }
        args = ["-c", "core.quotePath=false", "-c", "log.showSignature=false", "log", "--reverse", "--topo-order", "--cc", "-p", "-U0"]
        args += ["--text", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]
        args += ["--format=%x01%aI", f"{since}..{head}" if since else head, "--", ".", ":(glob)../id-migration-*.json"]
        at, moved_ids, new_file, header, table = "", False, False, False, b""
        done: set[int] = set()
        waiting: list[AddedLine] = []  # the lines of one commit, until it is known whether ids moved in it
        with git_stream(self.dump_dir, args) as stream:
            for raw in stream.out:
                if raw.startswith(b"\x01"):
                    yield from _of_commit(waiting, moved_ids)
                    waiting = []
                    found = _COMMIT.match(raw)
                    at, moved_ids, header = found[1].decode("ascii") if found else "", False, False
                elif raw.startswith(b"diff "):
                    header, new_file, table = True, False, b""
                elif header and raw.startswith(b"new file mode"):
                    new_file = True
                elif header and raw.startswith(b"+++ "):
                    name = _NAME.fullmatch(raw)
                    table = name[1] if name else b""
                    moved_ids = moved_ids or table.startswith(b"id-migration-")
                elif raw.startswith(b"@@"):
                    header = False
                elif not header and table and (wanted is None or table in first_values) and b"+" in raw[:8]:
                    line = raw.lstrip(b"+ ").rstrip(b"\r\n")
                    # Most lines of an older KB differ in the commit of the anchor alone, which says nothing new.
                    same = hash((table, _ANCHOR_COMMIT.sub(b"", line) if b'"sha256":"' in line else line))
                    if same in done:
                        continue
                    done.add(same)
                    value = None if wanted is None else _FIRST_VALUE.match(line)
                    if value is None or value[1] in first_values[table]:
                        waiting.append(AddedLine(at, new_file, table.decode("ascii"), line.decode("utf-8", "replace")))
            yield from _of_commit(waiting, moved_ids)
        if stream.failed:
            raise RuntimeError("git log over the dumps failed")


def _of_commit(lines: list[AddedLine], moved_ids: bool) -> Iterator[AddedLine]:
    for line in lines:
        yield AddedLine(line.at, True, line.table, line.text) if moved_ids else line
