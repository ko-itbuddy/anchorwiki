"""What stands around the move of a wiki to the newest format: the look before it, its note, and the way back from its backup."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.cache._paths import remove_inside
from gungye_wiki.adapters.codec.journal import _recover, _replace
from gungye_wiki.adapters.codec.old_dumps import OldWiki, _tree
from gungye_wiki.adapters.peers import replace_file
from gungye_wiki.adapters.state_lock import state_lock
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.state_folder import STATE, ignored
from gungye_wiki.domain.model import DEFAULT_FORMAT, DUMP_FORMATS
from gungye_wiki.domain.table_files import name_of

_ATTRIBUTES = ".gitattributes"
_MOVED, _GOING = "moved.json", "going.json"  # below `.state/move/`: a move that is done, and one that is not checked yet
_DATABASE = "database"  # there too: the database as it was before the move


class CanMove(Exception):
    """The look came to the point where a move would exchange the files."""


class StoppedMidway(CanMove):
    """An earlier move was stopped after the exchange: the next one finishes it."""


class Moves(OldWiki):
    """A wiki that is moved, and which backup leads back."""

    backup: Path | None = None

    def back_up(self, old: str, now: datetime) -> Path:
        self.backup = super().back_up(old, now)
        return self.backup

    def last_backup(self, old: str) -> tuple[Path, dict[str, bytes]] | None:
        found = super().last_backup(old)
        self.backup = found[0] if found else None
        return found


class OnlyLooked(Moves):
    """A wiki that is moved up to the exchange: read, laid out anew and compared, and nothing is written into it."""

    def back_up(self, old: str, now: datetime) -> Path:
        target = self._kept / old
        if not ignored(self.kb_dir, target):
            raise ValueError(f"git would take in the backup, and its rows may be private. Add the line {STATE}/ to {self.kb_dir / '.gitignore'}")
        return target

    def last_backup(self, old: str) -> tuple[Path, dict[str, bytes]] | None:
        raise StoppedMidway  # nobody else asks for it

    def note_beside(self, name: str, head: str, text: str) -> Path:
        return self.kb_dir / STATE / "move" / name

    def note_of_move(self, name: str, held: Mapping[str, Any] | None) -> Path:
        return self.kb_dir / STATE / "move" / name

    def exchange(self, form: str, changed: Mapping[str, bytes | None], check: Callable[[dict[str, bytes], list[str]], None]) -> None:
        new = self.files() | {str(name_of(path)): data for path, data in changed.items() if data is not None}
        gone = {str(name_of(path)) for path, data in changed.items() if data is None}
        check({name: data for name, data in new.items() if name not in gone}, [])
        raise CanMove


class AroundTheMove:
    """One wiki. The caller holds `locked()` for everything that writes."""

    def __init__(self, kb_dir: Path) -> None:
        self.kb_dir, self.dumps = kb_dir, kb_dir / "dumps"
        self.backups, self._notes = kb_dir / STATE / "backup", kb_dir / STATE / "move"

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Alone with the wiki, its database too. What is called inside takes no lock of its own, so a write that was stopped after its
        COMMIT is finished here."""
        with state_lock(self.kb_dir) as taken:
            if taken:
                _recover(self.dumps.resolve(), DUMP_FORMATS[DEFAULT_FORMAT])
            yield

    def _note(self, name: str) -> dict[str, Any]:
        try:
            held = json.loads((self._notes / name).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        return held if isinstance(held, dict) else {}

    def _write(self, name: str, held: Mapping[str, Any]) -> None:
        self._notes.mkdir(mode=0o700, parents=True, exist_ok=True)
        replace_file(self._notes / name, json.dumps(held, ensure_ascii=False) + "\n", 0o600)

    def state(self) -> str:
        """A digest of the files that git keeps of this wiki."""
        digest = hashlib.sha256()
        for name, data in sorted({**_tree(self.dumps), "../kb.toml": (self.kb_dir / "kb.toml").read_bytes()}.items()):
            digest.update(f"{name}\0{len(data)}\0".encode() + data)
        return digest.hexdigest()

    def newest_backup(self) -> Path | None:
        """Of an older format, which is what a move leaves."""
        found = sorted(p for p in self.backups.glob("*-sqldump-*") if p.is_dir() and p.suffix != ".part" and f"-{DEFAULT_FORMAT}" not in p.name)
        return found[-1] if found else None

    # A move that is done.

    def moved_from(self) -> tuple[Path | None, bool]:
        """(the backup that leads back, whether nothing was written since the move). Without a note nobody can tell the second."""
        held = self._note(_MOVED)
        name = held.get("backup")
        backup = self.backups / name if isinstance(name, str) and Path(name).name == name else None
        if backup is None or not (backup / "kb.toml").is_file():
            return self.newest_backup(), False
        return backup, held.get("after") == self.state()

    def went_back_halfway(self, backup: Path) -> bool:
        """Whether a way back was stopped before its last step: the rows are the old ones, and kb.toml differs in the format alone."""
        now, old = _tree(self.dumps), _tree(backup / "dumps")
        now.pop(_ATTRIBUTES, None), old.pop(_ATTRIBUTES, None)
        settings = [[line for line in (folder / "kb.toml").read_bytes().splitlines() if not line.startswith(b"codec")] for folder in (self.kb_dir, backup)]
        return now == old and settings[0] == settings[1]

    def is_moved(self, backup: Path) -> None:
        self._write(_MOVED, {"backup": backup.name, "after": self.state()})

    # A move on its way.

    def going(self) -> dict[str, Any]:
        return self._note(_GOING)

    def begin(self, failed: list[str]) -> None:
        """Before the first change: what the check said, and the database, which the move builds anew. Where a run was stopped while it put
        this wiki back, its database comes back first."""
        if self.going().get("before") == self.state():
            self.put_back_database()
        self.end()
        kept = self._notes / _DATABASE
        kept.mkdir(mode=0o700, parents=True)
        for path in self._database():
            shutil.copy2(path, kept / path.name)
        self._write(_GOING, {"failed": failed, "before": self.state(), "database": [path.name for path in kept.iterdir()]})

    def end(self) -> None:
        (self._notes / _GOING).unlink(missing_ok=True)
        shutil.rmtree(self._notes / _DATABASE, ignore_errors=True)

    def _database(self) -> list[Path]:
        return sorted(path for path in self.kb_dir.glob("kb.db*") if path.is_file())

    def put_back_database(self) -> None:
        """As it was at `begin`, with no copy that the build has set aside."""
        before = self.going().get("database")
        if not isinstance(before, list):
            return
        for path in self._database():
            if path.name not in before and not remove_inside(self.kb_dir, path):
                raise OSError(f"{path} could not be deleted")
        for kept in (self._notes / _DATABASE).iterdir():
            part = self.kb_dir / "kb.db-tmp-back"  # a build takes away what is left of it; nobody reads half a database
            shutil.copy2(kept, part)
            os.replace(part, self.kb_dir / kept.name)

    def set_database_aside(self) -> Path | None:
        """The database of the new format out of the way: 0.5.0 does not build over it. Under this name a build still finds the texts in it."""
        place = self.kb_dir / "kb.db"
        if not place.is_file():
            return None
        aside = place.with_name(f"{place.name}-legacy-{time.time_ns()}")
        for end in ("", "-wal", "-shm", "-journal"):
            if (path := place.with_name(place.name + end)).is_file():
                path.rename(aside.with_name(aside.name + end))
        return aside

    def put_back(self, backup: Path) -> None:
        """The files of the backup, byte for byte, kb.toml last. Broken off in between, the same call finishes it."""
        wanted = _tree(backup / "dumps") if (backup / "dumps").is_dir() else {}
        settings = (backup / "kb.toml").read_bytes()
        now = _tree(self.dumps) if self.dumps.is_dir() else {}
        if strange := sorted(name for name in now if name != _ATTRIBUTES and name_of(name) is None):
            raise ValueError(f"dumps/ holds what is no file of this program: {', '.join(strange)}. Move it out of dumps/")
        changed: dict[str, bytes | None] = {name: None for name in now if name not in wanted and name != _ATTRIBUTES}
        changed |= {name: data for name, data in wanted.items() if name != _ATTRIBUTES and now.get(name) != data}
        if changed:
            _replace(self.dumps, DUMP_FORMATS[DEFAULT_FORMAT], changed)
        if _ATTRIBUTES in wanted:
            (self.dumps / _ATTRIBUTES).write_bytes(wanted[_ATTRIBUTES])
        else:
            (self.dumps / _ATTRIBUTES).unlink(missing_ok=True)
        place = (self.kb_dir / "kb.toml").resolve()
        part = place.with_name("kb.toml.part")
        part.write_bytes(settings)
        os.chmod(part, place.stat().st_mode & 0o777)
        os.replace(part, place)
        if _tree(self.dumps) != wanted or (self.kb_dir / "kb.toml").read_bytes() != settings:
            raise ValueError(f"the files are not those of {backup}; run the same command again")
        with suppress(OSError):
            (self._notes / _MOVED).unlink()


def in_git(kb_dir: Path) -> tuple[bool, bool, bool]:
    """(whether git keeps kb.toml or would, whether something of the wiki is not committed, whether its repository has a remote)."""

    def said(*args: str) -> str:
        done = run_git(kb_dir, list(args), text=True, encoding="utf-8", errors="replace")
        if done.returncode:
            raise ValueError(f"git {args[0]} ended with {done.returncode}: {done.stderr.strip()[:200]}")
        return str(done.stdout)

    if not any((folder / ".git").exists() for folder in (kb_dir, *kb_dir.parents)) or ignored(kb_dir, kb_dir / "kb.toml"):
        return False, False, False
    waits = bool(said("status", "--porcelain", "-z", "--untracked-files=all", "--", "dumps", "kb.toml"))
    return True, waits, bool(said("remote").strip())
