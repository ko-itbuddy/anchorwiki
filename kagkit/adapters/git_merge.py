"""A merge that git has stopped, for `migrate.py --merge`: the commits that it joins read as rows, and the joined rows put into the files.

The joined rows go through SQLite in a folder of their own first, as every write does. Only what it leaves there takes the place of the
files of the wiki, all of them or none.
"""

from __future__ import annotations

import shutil
import tempfile
import tomllib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from kagkit.adapters.codec.journal import _replace
from kagkit.adapters.codec.old_dumps import OldWiki
from kagkit.adapters.codec.sqldump import _encoded, _files, state_in
from kagkit.adapters.codec.with_git import _git_dir, refuse_while_git_writes
from kagkit.adapters.store.dump_lines import columns_of, file_of
from kagkit.adapters.vcs.git_env import run_git
from kagkit.domain import tsid
from kagkit.domain.faults import ChangedMeanwhile
from kagkit.domain.model import DUMP_FORMATS
from kagkit.domain.row_merge import GONE, NOTE, OURS, THEIRS, TIME, Joined, Side, side_of
from kagkit.domain.row_uids import COLUMN as UID
from kagkit.domain.signs import is_commit
from kagkit.domain.stale_note import note_number
from kagkit.domain.table_files import by_table, digits_of, name_of, path_of
from kagkit.domain.table_parts import laid_out

_UNMERGED = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})
Files = dict[str, bytes]  # name (`domain/table_files.py`) -> content


@dataclass(frozen=True)
class Commit:
    """The files of the wiki in one commit. `dump_format`: "" where it holds no wiki here."""

    files: Files
    dump_format: str


class NoMerge(ValueError):
    """There is no merge here that waits to be finished."""


class StoppedMerge:
    """`codec`: makes one of this format whose database lies in memory alone."""

    def __init__(self, kb_dir: Path, dump_format: str, codec: Callable[[], Any]) -> None:
        self.kb_dir, self.dumps, self.dump_format, self._codec = kb_dir, kb_dir / "dumps", dump_format, codec
        git = _git_dir(kb_dir)
        mark = git / "MERGE_HEAD" if git else None
        heads = mark.read_text(encoding="ascii", errors="replace").split() if mark and mark.is_file() else []
        if len(heads) != 1 or not is_commit(heads[0]):
            raise NoMerge("git has stopped no merge of two branches in this repository. Start it with git merge; of a rebase or a cherry-pick "
                          "this command knows nothing, so end that first with git rebase --abort or git cherry-pick --abort")
        self.commits = {OURS: self._git("rev-parse", "HEAD").decode("ascii").strip(), THEIRS: heads[0]}

    def _git(self, *args: str, given: bytes | None = None) -> bytes:
        done = run_git(self.kb_dir, list(args), input=given)
        if done.returncode:
            raise ValueError(f"git {args[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
        return bytes(done.stdout)

    # What git holds

    def _bases(self) -> list[str]:
        """Every newest commit that both sides come from: more than one where the branches were joined crosswise before."""
        def before(commit: str) -> list[str]:
            return self._git("log", "--topo-order", "--format=%H", commit).decode("ascii").split()

        ours, theirs = before(self.commits[OURS]), set(before(self.commits[THEIRS]))
        common, found = [commit for commit in ours if commit in theirs], []
        while common:
            found.append(common[0])
            older = set(before(common[0]))
            common = [commit for commit in common if commit not in older]
        return found

    def _commit(self, commit: str) -> Commit:
        blobs: dict[str, bytes] = {}
        for entry in self._git("ls-tree", "-r", "-z", commit, "--", "dumps", "kb.toml").split(b"\0"):
            meta, tab, path = entry.partition(b"\t")
            place = path.decode("utf-8", "replace")
            if not tab or place != "kb.toml" and name_of(place.removeprefix("dumps/")) is None:
                continue
            if not meta.startswith(b"100"):
                raise ValueError(f"{place} is no plain file in the commit {commit[:12]}")
            blobs[place] = meta.split()[2]
        out, at, files = self._git("cat-file", "--batch", given=b"".join(blob + b"\n" for blob in blobs.values())) if blobs else b"", 0, {}
        for place in blobs:  # the answer comes in the order of the question: a line that ends with the size, the content, a line end
            end = out.index(b"\n", at)
            size = int(out[at:end].split()[2])
            files[place], at = out[end + 1:end + 1 + size], end + size + 2
        settings = files.pop("kb.toml", None)
        said = "" if settings is None else str(tomllib.loads(settings.decode("utf-8")).get("codec", "sqldump"))
        return Commit({str(name_of(place.removeprefix("dumps/"))): data for place, data in files.items()}, said)

    @cached_property
    def read(self) -> dict[str, Commit]:
        found = {side: self._commit(commit) for side, commit in self.commits.items()}
        for side, held in found.items():
            if held.dump_format != self.dump_format:
                other = held.dump_format or "none, for it holds no knowledge base here"
                raise ValueError(f"{side} has the format {other} and kb.toml names {self.dump_format}: two formats are not joined. Take the merge back with "
                                 "git merge --abort, move the older branch with uv run scripts/migrate.py --format --kb <dir>, then merge again")
        return found

    def sides(self) -> tuple[list[Side], Side, Side]:
        """(the commits that both come from, ours, theirs)."""
        def side(held: Commit) -> Side:
            if held.dump_format and held.dump_format not in DUMP_FORMATS:
                raise ValueError(f"the commit that both branches come from has the format {held.dump_format}, whose rows have no numbers: "
                                 "they cannot be compared one by one")
            return side_of(state_in(self.dumps, held.files, DUMP_FORMATS[self.dump_format], held.dump_format or self.dump_format), self.dump_format)

        return [side(self._commit(commit)) for commit in self._bases()], side(self.read[OURS]), side(self.read[THEIRS])

    def unmerged(self) -> list[str]:
        """The places outside `dumps/` where git still has a conflict, from the top of the repository on."""
        ours = {path for path, _ in self._status("dumps")}
        return [path for path, state in self._status() if state in _UNMERGED and path not in ours]

    def _status(self, *places: str) -> list[tuple[str, str]]:
        """(path, the two letters of git)."""
        said = iter(self._git("status", "--porcelain", "-z", "--untracked-files=all", *(["--", *places] if places else [])).decode("utf-8", "replace").split("\0"))
        found = []
        for entry in said:
            if entry:
                found.append((entry[3:], entry[:2]))
                if entry[0] in "RC":  # the older name follows
                    next(said, None)
        return found

    def _refuse_unsaved(self) -> None:
        """What was changed in the files beside the merge is in no commit, and would be lost."""
        if changed := [path for path, state in self._status("dumps") if state not in _UNMERGED and state[1] != " " and path.endswith(".sql")]:
            raise ValueError(f"{', '.join(changed[:3])} changed since git merged it, and that is in no commit: nothing was written. If this command wrote "
                             "it, the merge is done already: git add and git commit end it. Else take the merge back, commit the change, and merge again")

    # The joined rows

    def _laid(self, tables: Mapping[str, list[dict[str, Any]]]) -> Files:
        """The files with these rows, each with its number. A table that one side has in parts stays in parts."""
        digits = {table: max(digits_of(name) for name in names) for held in self.read.values() for table, names in by_table(held.files).items()}
        files: Files = {}
        for table in DUMP_FORMATS[self.dump_format]:
            rows = tables.get(table, [])
            if not rows and table not in digits:
                continue
            lines = zip(rows, _encoded(table, columns_of(table, self.dump_format), rows), strict=True)
            files |= {name: file_of(some) for name, some in laid_out(table, lines, digits.get(table, 0), self.dump_format).items()}
        return files

    @contextmanager
    def _apart(self, files: Files) -> Iterator[Path]:
        """These files in a folder that this makes and takes away."""
        with tempfile.TemporaryDirectory(prefix="anchorwiki-merge-") as folder:
            dumps = Path(folder).resolve() / "kb" / "dumps"
            dumps.mkdir(parents=True)
            for name, data in files.items():
                (dumps / path_of(name)).parent.mkdir(exist_ok=True)
                (dumps / path_of(name)).write_bytes(data)
            for moved in self.kb_dir.glob("id-migration-*.json"):  # the deletions are read by them
                shutil.copyfile(moved, dumps.parent / moved.name)
            yield dumps

    def _refused(self, files: Files) -> set[tuple[str, str]]:
        with self._apart(files) as dumps, self._codec().look(str(dumps)) as rows:
            return {(key, why) for _, key, why in rows.refused()}

    def made(self, joined: Joined) -> tuple[Files, list[str]]:
        """(the files as a write leaves them, what SQLite refuses of the joined rows and of neither side)."""
        tables = {table: [{**row, UID: tsid.to_text(uid)} for row, uid in rows] for table, rows in joined.rows.items()}
        tables |= {GONE: joined.lines[GONE], TIME: joined.lines[TIME]}
        tables[NOTE] = [{**line, UID: tsid.to_text(note_number(line))} for line in joined.lines[NOTE]]
        with self._apart(self._laid(tables)) as dumps:
            codec = self._codec()
            with codec.look(str(dumps)) as rows:
                refused = {(key, why) for _, key, why in rows.refused()}
            if refused:
                refused -= self._refused(self.read[OURS].files) | self._refused(self.read[THEIRS].files)
            if refused:
                return {}, [f"{key}: {why}" for key, why in sorted(refused)]
            with codec.change(str(dumps)) as unit:
                if said := unit.keep():
                    return {}, [refusal.format() for refusal in said]
            return _files(dumps), []

    def stands(self, files: Files) -> bool:
        """Whether the wiki has these files already."""
        return _files(self.dumps) == files

    def put(self, codec: Any, files: Files, now: datetime) -> Path:
        """Exchanges the files, all or none. Returns where those of before are kept. `codec`: the one of the wiki, which has its lock."""
        with codec.locked(str(self.dumps)):
            refuse_while_git_writes(self.dumps)
            self._refuse_unsaved()
            there = _files(self.dumps)
            kept = OldWiki(self.kb_dir, codec).back_up("merge", now)
            changed: dict[str, bytes | None] = {path_of(name): data for name, data in files.items() if there.get(name) != data}
            changed |= {path_of(name): None for name in there if name not in files}

            def look_again(_: Path) -> None:
                if _files(self.dumps) != there:
                    raise ChangedMeanwhile(f"the files in {self.dumps} changed while this was written; nothing was written, run this again")

            if changed:
                _replace(self.dumps, codec.tables, changed, look_again)
            return kept
