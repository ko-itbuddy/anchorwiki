"""What each commit changed in the dumps of a KB, from the git history of the KB."""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping, Set
from pathlib import Path

from kagkit.adapters.vcs.git_stream import git_stream
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import Source
from kagkit.ports.record_history import DumpChange, DumpLine

_NAME = re.compile(rb"(?:\+\+\+ b|--- a)/(?:.*/)?([^/]+)\.[a-z]+\s*")
_ANCHOR_COMMIT = re.compile(rb'"commit":"[0-9a-f]*"')
_FIRST_VALUE = re.compile(rb"INSERT INTO \"[a-z_]+\" \([^)]*\) VALUES \('((?:[^']|'')*)'")
_DIFF = ["-c", "core.quotePath=false", "diff-tree", "--stdin", "--root", "-m", "-r", "-p", "-U0", "--format=%x01%H", "--text", "--no-renames"]
_PLAIN = ["--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]
_PATHS = ["--", ".", ":(glob)../id-migration-*.json"]


class GitDumpHistory:
    def __init__(self, dump_dir: Path) -> None:
        self.dump_dir = dump_dir
        self._vcs = GitVersionControl()
        self._src = Source("kb", "code", str(dump_dir), "")

    def head(self) -> tuple[str, bool]:
        return self._vcs.head(self._src, "HEAD"), not self._vcs.is_shallow(self._src)

    def continues(self, commit: str) -> bool:
        if self._vcs.ancestry(self._src, commit, "HEAD") is not True:
            return False
        found = self._commits(commit)
        new = {name for name, _, _ in found}
        begun_before = {p for _, _, parents in found for p in parents} - new - {commit}
        # A branch that began earlier is fine as long as the dumps were the same there.
        return not any(self._lines(["rev-list", "-1", "--full-history", f"{start}..{commit}", *_PATHS]) for start in begun_before)

    def ever_held(self, table: str, value: str = "") -> bool:
        wanted = re.escape(f"'{value}'") if value else "."
        args = ["log", "-1", "--full-history", "--no-renames", "--text", "--no-textconv", "--format=%H", f"-G{wanted}", self.head()[0]]
        with git_stream(self.dump_dir, [*args, "--", f":(glob){table}.*"]) as stream:
            found = stream.out.read().strip()
        if stream.failed:
            raise RuntimeError("git log over the dumps failed")
        return bool(found)

    def _lines(self, args: list[str]) -> list[str]:
        with git_stream(self.dump_dir, args) as stream:
            found = [raw.lstrip(b"\x01").decode("ascii") for raw in stream.out]
        if stream.failed:
            raise RuntimeError(f"git {args[0]} over the dumps failed")
        return found

    def _commits(self, since: str) -> list[tuple[str, str, tuple[str, ...]]]:
        """Commit, date and parents. In the whole history only the commits that changed the dumps, and the merges."""
        head, _ = self.head()
        args = ["log", "--no-show-signature", "--reverse", "--topo-order", "--format=%x01%H %cI %P"]
        args += [f"{since}..{head}"] if since else ["--full-history", "--parents", head, *_PATHS]
        return [(commit, at, tuple(parents)) for commit, at, *parents in map(str.split, self._lines(args))]

    def now(self, wanted: Mapping[str, Set[str]]) -> Iterator[DumpLine]:
        """See `RecordHistory`."""
        first_values = _quoted(wanted)
        for table, values in first_values.items():
            for path in sorted(self.dump_dir.glob(f"{table.decode()}.*")):
                for raw in path.read_bytes().split(b"\n"):
                    line = _plain(raw)
                    if (value := _FIRST_VALUE.match(line)) and value[1] in values:
                        yield DumpLine(table.decode(), line.decode("utf-8", "replace"))

    def changes(self, since: str = "", wanted: Mapping[str, Set[str]] | None = None) -> Iterator[DumpChange]:
        """See `RecordHistory`."""
        commits = self._commits(since)
        if since:  # `continues` made sure that the dumps were the same where an older branch began
            new = {commit for commit, _, _ in commits}
            named = {p: p if p in new else since for _, _, parents in commits for p in parents}
        else:
            named = {p: p for _, _, parents in commits for p in parents}
        last_use = {named[parent]: commit for commit, _, parents in commits for parent in parents}
        first_values = None if wanted is None else _quoted(wanted)
        with tempfile.TemporaryFile() as pairs:
            # Each commit with the parent to compare it with; git would show a merge against any of them.
            pairs.write("".join(f"{' '.join([commit, *parents[:1]])}\n" for commit, _, parents in commits).encode("ascii"))
            pairs.seek(0)
            with git_stream(self.dump_dir, [*_DIFF, *_PLAIN, *_PATHS], pairs) as stream:
                raw = stream.out.readline()
                for commit, at, parents in commits:
                    now = _Commit(commit, at, tuple(named[p] for p in parents), first_values)
                    header = b"\x01" + commit.encode("ascii")
                    if raw.rstrip() == header:  # a commit without a difference is not shown
                        for raw in stream.out:
                            if raw.startswith(b"\x01"):
                                break
                            now.read(raw)
                        else:
                            raw = b""
                        while raw.rstrip() == header:  # a merge that brought the dumps itself: once per parent
                            raw = next((r for r in stream.out if r.startswith(b"\x01")), b"")
                    yield now.change(last_use)
            if stream.failed or raw:
                raise RuntimeError("git diff-tree over the dumps failed")


def _quoted(wanted: Mapping[str, Set[str]]) -> dict[bytes, set[bytes]]:
    return {
        table.encode(): {v.replace("'", "''").encode("utf-8", "surrogateescape") for v in values}
        for table, values in wanted.items()
    }


def _plain(line: bytes) -> bytes:
    """Without the commit of the anchor: most lines of an older KB differ in nothing else."""
    line = line.rstrip(b"\r\n")
    return _ANCHOR_COMMIT.sub(b'"commit":""', line) if b'"sha256":"' in line else line


class _Commit:
    def __init__(self, commit: str, at: str, parents: tuple[str, ...], first_values: Mapping[bytes, Set[bytes]] | None) -> None:
        self.commit, self.at, self.parents, self.first_values = commit, at, parents, first_values
        self._moved_ids = self._header = self._new_file = False
        self._table = b""
        self._net: Counter[tuple[bytes, bytes]] = Counter()
        self._new: set[bytes] = set()  # tables whose file begins here

    def read(self, raw: bytes) -> None:
        if not self._header and raw[:1] in (b"+", b"-"):
            if self._table and (self.first_values is None or self._table in self.first_values):
                self._net[self._table, _plain(raw[1:])] += 1 if raw[:1] == b"+" else -1
        elif raw.startswith(b"diff "):
            self._header, self._table, self._new_file = True, b"", False
        elif raw.startswith(b"@@"):
            self._header = False
        elif self._header and raw.startswith(b"new file mode"):
            self._new_file = True
        elif self._header and (name := _NAME.fullmatch(raw)):
            self._table = name[1]
            self._moved_ids = self._moved_ids or name[1].startswith(b"id-migration-")
            if self._new_file:
                self._new.add(name[1])

    def change(self, last_use: Mapping[str, str]) -> DumpChange:
        added: list[DumpLine] = []
        removed: list[DumpLine] = []
        for (table, line), count in self._net.items():
            if not count:
                continue
            if self.first_values is not None:
                value = _FIRST_VALUE.match(line)
                if value is not None and value[1] not in self.first_values[table]:
                    continue
            said = DumpLine(table.decode("utf-8", "replace"), line.decode("utf-8", "replace"), self._moved_ids or table in self._new)
            (added if count > 0 else removed).extend([said] * abs(count))
        over = frozenset(p for p in self.parents if last_use.get(p) == self.commit)
        return DumpChange(self.commit, self.parents, self.at, added, removed, over)
