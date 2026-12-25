"""What each commit changed in the dumps of a KB, from the git history of the KB."""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from pathlib import Path

from kagkit.adapters.codec.on_disk import files_in
from kagkit.adapters.vcs.commit_date import from_printed
from kagkit.adapters.vcs.git_env import stream_git
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import Source
from kagkit.domain.signs import is_commit
from kagkit.domain.table_files import name_of, path_of, table_of
from kagkit.ports.record_history import DumpChange, DumpLine

_NAME = re.compile(rb"(?:\+\+\+ b|--- a)/(.+)\s*", re.DOTALL)
_ANCHOR_COMMIT = re.compile(rb'"commit":"[0-9a-f]*"')
_MOVED_IDS = re.compile(rb'(?:.*/)?id-migration-[^/]*\.json"?')
_DIFF = ["diff-tree", "--stdin", "--root", "-U0", "--relative", "--src-prefix=a/", "--dst-prefix=b/", "--format=%x01%H", "--", "."]


class GitDumpHistory:
    def __init__(self, dump_dir: Path) -> None:
        self.dump_dir = dump_dir
        self._vcs = GitVersionControl()
        self._src = Source("kb", "code", str(dump_dir), "")

    def started(self) -> bool:
        place = self.dump_dir.resolve()
        return any((folder / ".git").exists() for folder in (place, *place.parents)) and self._vcs.has_any_commit(self._src)

    def head(self) -> tuple[str, bool]:
        return self._vcs.head(self._src, "HEAD"), not self._vcs.is_shallow(self._src)

    def _lines(self, args: list[str]) -> list[str]:
        with stream_git(self.dump_dir, args) as answer:
            found = [raw.lstrip(b"\x01").decode("ascii", "replace") for raw in answer.out]
            if answer.failed:
                raise RuntimeError(f"git {args[0]} broke off")
        return found

    def _moving_ids(self, head: str) -> set[str]:
        """The commits that moved ids. `migrate.py --ids` leaves a file beside the dumps folder."""
        if not self._vcs.prefix(self._src):
            return set()  # the dumps are a repository of their own: it cannot hold that file
        found, commit = set(), ""
        args = ["log", "--full-history", "-m", "--no-renames", "--name-only", "--format=%x01%H", head]
        with stream_git(self.dump_dir.parent, [*args, "--", "."]) as answer:
            for raw in answer.out:
                if raw.startswith(b"\x01"):
                    commit = raw[1:].strip().decode("ascii")
                elif _MOVED_IDS.fullmatch(raw.rstrip(b"\n")):
                    found.add(commit)
            if answer.failed:
                raise RuntimeError("git log broke off")
        return found

    def _commits(self) -> list[tuple[str, str, tuple[str, ...]]]:
        """Commit, date and parents: the commits that changed the dumps, and the merges."""
        head, _ = self.head()
        args = ["log", "--reverse", "--topo-order", "--format=%x01%H %cI %P", "--full-history", "--parents", head, "--", "."]
        return [(commit, from_printed(at), tuple(parents)) for commit, at, *parents in map(str.split, self._lines(args))]

    def now(self) -> Iterator[DumpLine]:
        """See `RecordHistory`."""
        for name, path in files_in(self.dump_dir).items():
            if path.is_symlink():
                raise ValueError(f"{path.name} is a link; a dump must be a file of its own")
            for raw in path.read_bytes().split(b"\n"):
                if raw.strip():
                    yield DumpLine(table_of(name), _plain(raw).decode("utf-8", "replace"))

    def authors(self, table: str) -> dict[str, str]:
        """See `RecordHistory`."""
        try:
            names = [name for name in files_in(self.dump_dir) if table_of(name) == table]
        except ValueError:
            return {}
        return {line: who for name in names for line, who in self._authors_in(name).items()}

    def _authors_in(self, name: str) -> dict[str, str]:
        """With `-C` a line that came from another file of the same commit, as when the table was divided, keeps who wrote it."""
        found, commit = {}, ""
        names: dict[str, str] = {}
        try:
            with stream_git(self.dump_dir, ["blame", "-C", "--", path_of(name)]) as answer:
                for raw in answer.out:  # what is known of a commit stands only where it is named first
                    text = raw.decode("utf-8", "replace").rstrip("\n")
                    if text.startswith("\t"):
                        if commit.strip("0"):  # else the line is not committed yet
                            found[text[1:].rstrip("\r")] = names.get(commit, "")
                        commit = ""
                    elif not commit:
                        commit = text.split(" ", 1)[0]
                    elif text.startswith("author "):
                        names[commit] = text[len("author "):]
                return {} if answer.failed else found
        except (RuntimeError, OSError):
            return {}

    def changes(self) -> Iterator[DumpChange]:
        """See `RecordHistory`."""
        commits = self._commits()
        moved = self._moving_ids(commits[-1][0]) if commits else set()
        last_use = {parent: commit for commit, _, parents in commits for parent in parents}
        if not all(is_commit(name) for commit, _, parents in commits for name in (commit, *parents)):
            raise RuntimeError("git log named something that is no commit")
        with tempfile.TemporaryFile() as pairs:
            # Each commit with the parent to compare it with; git would show a merge against any of them.
            pairs.write("".join(f"{' '.join([commit, *parents[:1]])}\n" for commit, _, parents in commits).encode("ascii"))
            pairs.seek(0)
            with stream_git(self.dump_dir, _DIFF, pairs) as answer:
                out = answer.out
                raw = out.readline()
                for commit, at, parents in commits:
                    now = _Commit(commit, at, parents, commit in moved)
                    header = b"\x01" + commit.encode("ascii")
                    if raw.rstrip() == header:  # a commit without a difference is not shown
                        for raw in out:
                            if raw.startswith(b"\x01"):
                                break
                            now.read(raw)
                        else:
                            raw = b""
                        while raw.rstrip() == header:  # a merge that brought the dumps itself: once per parent
                            raw = next((r for r in out if r.startswith(b"\x01")), b"")
                    yield now.change(last_use)
                if raw or answer.failed:
                    raise RuntimeError("git diff-tree broke off, or answered something else than it was asked")


def _plain(line: bytes) -> bytes:
    """Without the commit of the anchor: most lines of an older KB differ in nothing else."""
    line = line.rstrip(b"\r\n")
    return _ANCHOR_COMMIT.sub(b'"commit":""', line) if b'"sha256":"' in line else line


class _Commit:
    def __init__(self, commit: str, at: str, parents: tuple[str, ...], moved_ids: bool) -> None:
        self.commit, self.at, self.parents = commit, at, parents
        self._header = self._new_file = False
        self._moved_ids = moved_ids
        self._table = b""
        self._net: Counter[tuple[bytes, bytes]] = Counter()
        self._new: set[bytes] = set()  # tables of which a file begins here
        self._had: set[bytes] = set()  # those of which a file was there before: they are only divided otherwise

    def read(self, raw: bytes) -> None:
        if not self._header and raw[:1] in (b"+", b"-"):
            if self._table:
                self._net[self._table, _plain(raw[1:])] += 1 if raw[:1] == b"+" else -1
        elif raw.startswith(b"diff "):
            self._header, self._table, self._new_file = True, b"", False
        elif raw.startswith(b"@@"):
            self._header = False
        elif self._header and raw.startswith(b"new file mode"):
            self._new_file = True
        elif self._header and (said := _NAME.fullmatch(raw)) and (name := name_of(said[1].decode("utf-8", "replace").strip())) is not None:
            self._table = table_of(name).encode()
            (self._new if self._new_file else self._had).add(self._table)

    def change(self, last_use: Mapping[str, str]) -> DumpChange:
        added: list[DumpLine] = []
        removed: list[DumpLine] = []
        for (table, line), count in self._net.items():
            if not count:
                continue
            said = DumpLine(table.decode("utf-8", "replace"), line.decode("utf-8", "replace"), self._moved_ids or table in self._new - self._had)
            (added if count > 0 else removed).extend([said] * abs(count))
        over = frozenset(p for p in self.parents if last_use.get(p) == self.commit)
        return DumpChange(self.commit, self.parents, self.at, added, removed, over)
