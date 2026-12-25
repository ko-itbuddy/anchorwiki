"""A merge that git has stopped, for `migrate.py --merge`: the commits that it joins read as rows, and the joined rows put into the files.

The joined rows go through SQLite in a folder of their own first, as every write does. Only what it leaves there takes the place of the
files of the wiki, all of them or none.
"""

from __future__ import annotations

import shutil
import tempfile
import tomllib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from kagkit.adapters.codec.journal import _replace
from kagkit.adapters.codec.old_dumps import OldWiki
from kagkit.adapters.codec.sqldump import _encoded, _files, _lines, parse_line, state_in
from kagkit.adapters.codec.with_git import _git_dir, refuse_while_git_writes
from kagkit.adapters.store.dump_lines import columns_of, file_of
from kagkit.adapters.vcs.git_env import run_git
from kagkit.domain import tsid
from kagkit.domain.faults import ChangedMeanwhile
from kagkit.domain.model import DUMP_FORMATS
from kagkit.domain.redaction import mask_values
from kagkit.domain.row_merge import GONE, NOTE, OURS, THEIRS, TIME, Joined, Side, name_in, side_of, written
from kagkit.domain.row_uids import COLUMN as UID
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.signs import is_commit
from kagkit.domain.stale_note import note_number
from kagkit.domain.table_files import by_table, digits_of, name_of, path_of
from kagkit.domain.table_parts import laid_out
from kagkit.domain.told import one_line

_UNMERGED = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})
_MARKS = ("<<<<<<<", "|||||||", "=======", ">>>>>>>")
_SHOWN = 20  # rows that a message names one by one
Files = dict[str, bytes]  # name (`domain/table_files.py`) -> content


def _lines_of(files: Files) -> dict[str, set[str]]:
    """Table -> its lines, in whichever of its files they stand and however these end them. The marks of a conflict are none."""
    return {table: {line for name in names for line in _lines(files[name].decode("utf-8", "replace")) if not line.startswith(_MARKS)}
            for table, names in by_table(files).items()}


def _named(table: str, line: str) -> str | None:
    """The row of this line; None: it holds none."""
    try:
        return name_in(table, parse_line(line, table))
    except ValueError:
        return None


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

    def _held(self, commit: str) -> Files:
        """The files of the wiki in a commit or a tree, and its kb.toml under that name."""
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
            files[name_of(place.removeprefix("dumps/")) or place], at = out[end + 1:end + 1 + size], end + size + 2
        return files

    def _commit(self, commit: str) -> Commit:
        files = self._held(commit)
        settings = files.pop("kb.toml", None)
        return Commit(files, "" if settings is None else str(tomllib.loads(settings.decode("utf-8")).get("codec", "sqldump")))

    @cached_property
    def read(self) -> dict[str, Commit]:
        found = {side: self._commit(commit) for side, commit in self.commits.items()}
        for side, held in found.items():
            if held.dump_format != self.dump_format:
                other = held.dump_format or "none, for it holds no knowledge base here"
                raise ValueError(f"{side} has the format {other} and kb.toml names {self.dump_format}: two formats are not joined. Take the merge back with "
                                 "git merge --abort, move the older branch with uv run scripts/migrate.py --format --kb <dir>, then merge again")
        return found

    @cached_property
    def before(self) -> list[Commit]:
        return [self._commit(commit) for commit in self._bases()]

    def _side(self, files: Files, dump_format: str) -> Side:
        return side_of(state_in(self.dumps, files, DUMP_FORMATS[self.dump_format], dump_format), self.dump_format)

    def sides(self) -> tuple[list[Side], Side, Side]:
        """(the commits that both come from, ours, theirs)."""
        def side(held: Commit) -> Side:
            if held.dump_format and held.dump_format not in DUMP_FORMATS:
                raise ValueError(f"the commit that both branches come from has the format {held.dump_format}, whose rows have no numbers: "
                                 "they cannot be compared one by one")
            return self._side(held.files, held.dump_format or self.dump_format)

        return [side(held) for held in self.before], side(self.read[OURS]), side(self.read[THEIRS])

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

    # What was written since git stopped

    def _left_by_git(self) -> Files | None:
        """The files as git left them, with its marks where it found a conflict; None: that is not known. Git writes over its note of it
        when it joins something else meanwhile, as `git stash apply` does: then a line is there that neither side has, or one is not that
        both have."""
        git = _git_dir(self.kb_dir)
        note = git / "AUTO_MERGE" if git else None
        said = note.read_text(encoding="ascii", errors="replace").strip() if note and note.is_file() else ""
        if not is_commit(said):
            return None
        try:
            files = self._held(said)
        except ValueError:  # git has cleaned it away
            return None
        files.pop("kb.toml", None)
        left, ours, theirs, *before = (_lines_of(some) for some in (files, *(held.files for held in (*self.read.values(), *self.before))))
        for table in {*left, *ours, *theirs}:
            one, two = ours.get(table, set()), theirs.get(table, set())  # the older lines stand between the marks too, if the user wants that
            if not one & two <= left.get(table, set()) <= one.union(two, *(lines.get(table, ()) for lines in before)):
                return None
        return files

    def _written(self, there: Files, joined: Files, left: Files | None) -> tuple[list[str], list[str]]:
        """(the tables, the rows) that a person or a command wrote since: they are neither as git `left` them nor as they are joined.

        A table with the lines of one of the two was not touched. Of the others the rows are compared, with what they are nearer to: a
        command that writes puts all lines in order."""
        here, *known = [_lines_of(files) for files in (there, joined, left) if files is not None]
        touched = [table for table in DUMP_FORMATS[self.dump_format] if all(here.get(table, set()) != lines.get(table, set()) for lines in known)]
        if not touched:
            return [], []
        try:
            now = self._side(there, self.dump_format)
        except ValueError:  # marks of git are in it still, or a hand wrote what is no row
            lines = [(table, line) for table in touched for line in sorted(here.get(table, set()) ^ known[-1].get(table, set()))]
            return touched, list(dict.fromkeys(name for table, line in lines if (name := _named(table, line))))
        found = [written(self._side(joined, self.dump_format), now, touched)]
        if left is not None:
            with suppress(ValueError):  # git left a conflict
                found.append(written(self._side(left, self.dump_format), now, touched))
        rows = min(found, key=len)
        return touched if rows else [], rows

    def refuse_written(self, joined: Files) -> None:
        """What was written into the files beside the merge is in no commit, and would be lost. Whether it is in the index says nothing."""
        there = _files(self.dumps)
        if there == joined:
            return
        left = self._left_by_git()
        tables, rows = self._written(there, joined, left)
        files = [path_of(table) for table in tables] or [
            path for path, state in self._status("dumps") if state not in _UNMERGED and state[1] != " " and path.endswith(".sql")]
        if not files:
            return
        named = "".join(f"\n  {mask_values(one_line(row))}" for row in rows[:_SHOWN]) + (f"\n  and {len(rows) - _SHOWN} more" if len(rows) > _SHOWN else "")
        folder = str(self.kb_dir)
        why = "changed since git merged it, and that is in no commit" if left is not None else (
            "may have changed since the merge stopped: git 2.34 or newer notes how it left the files, and here is no such note of this merge")
        raise ValueError(
            f"{', '.join(files[:3])} {why}: nothing was written.{' It would be lost:' if named else ''}{named}\n"
            f"Where the files have no marks of a conflict they are whole, and to keep all that is in them and end the merge, run this{in_powershell(folder)}: "
            f"git -C {quoted(folder)} add -A dumps, then git -C {quoted(folder)} commit --no-edit\n"
            "Else copy what you need to another place, take the merge back with git merge --abort, and merge again")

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
            there = _files(self.dumps)
            self.refuse_written(files)
            kept = OldWiki(self.kb_dir, codec).back_up("merge", now)
            changed: dict[str, bytes | None] = {path_of(name): data for name, data in files.items() if there.get(name) != data}
            changed |= {path_of(name): None for name in there if name not in files}

            def look_again(_: Path) -> None:
                if _files(self.dumps) != there:
                    raise ChangedMeanwhile(f"the files in {self.dumps} changed while this was written; nothing was written, run this again")

            if changed:
                _replace(self.dumps, codec.tables, changed, look_again)
            return kept
