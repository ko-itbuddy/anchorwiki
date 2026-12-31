"""The last checked view of each KB, kept on this machine so the next search can start from it.

It lives in the user's cache folder and never in the KB: a KB that comes from someone else
must not be able to bring its own "checked" answers. It only stores and returns files.
Whether they still fit the dumps and the originals is decided by `application/view_uc.py`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path, PurePosixPath
from typing import Any

from gungye_wiki.adapters.cache._paths import as_on_disk, is_same, kept_name, private_folder, remove_inside
from gungye_wiki.adapters.program import files_id as files_id, program_id as program_id
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system.file_lock import take_lock

_META = "view.json"
_PROOF = "proof.json"  # what only a new check reads
_KB = "kb.path"
_LAST_USED = "last_used"
_ABANDONED_SECONDS = 3600
_ROWS = ".rows"  # the living database; it alone may hold the texts of passages
_AWAY_SECONDS = 30 * 24 * 3600  # how long it outlives its wiki, counted from its last write: a disk may be connected again


_private = private_folder


def _clear_entry(path: Path) -> None:
    try:
        info = path.lstat()
    except OSError:
        return
    if is_link(path) or not stat.S_ISDIR(info.st_mode):
        with suppress(OSError):
            path.unlink()
        if os.path.lexists(path):
            with suppress(OSError):
                path.rmdir()
        return
    shutil.rmtree(path, ignore_errors=True)


def _private_dir(folder: Path) -> bool:
    try:
        return stat.S_ISDIR(folder.lstat().st_mode) and not is_link(folder) and _private(folder)
    except OSError:
        return False


def _file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _place_file(src: Path, dst: Path, *, link: bool) -> None:
    """Link `src` to `dst` when possible (zero-copy for immutable cache files), else stream-copy."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    if link:
        try:
            os.link(src, dst)
            return
        except OSError:
            pass
    shutil.copyfile(src, dst)


def _copy_with_sha256(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with src.open("rb") as source, dst.open("xb") as target:
        while chunk := source.read(256 * 1024):
            digest.update(chunk)
            target.write(chunk)
    return digest.hexdigest()


def _last_write(folder: Path) -> float:
    """0.0 for a folder that is not there or holds nothing."""
    last = 0.0
    for file in folder.glob("*"):
        with suppress(FileNotFoundError):  # SQLite takes its own files beside the database away
            last = max(last, file.stat().st_mtime)
    return last


def wiki_of_copy(cache: Path, file: Path) -> Path | None:
    """The wiki that a file in the cache folder was kept for, None for a file that belongs to no single one."""
    folder = next((parent for parent in file.parents if parent.parent.parent == cache), None)
    if folder is None:
        return None
    try:
        return Path((folder / _KB).read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return None


def _view_owner(folder: Path) -> Path | None:
    with suppress(OSError, UnicodeError, ValueError):
        note = folder / _KB
        if not is_link(folder) and _private(folder) and stat.S_ISREG(note.lstat().st_mode):
            owner = Path(note.read_text(encoding="utf-8"))
            if owner.is_absolute() and kept_name(owner) == folder.name:
                return owner
    return None


def _owned_views(base: Path) -> Iterable[tuple[Path, Path]]:
    try:
        folders = sorted(base.iterdir()) if not is_link(base) and _private(base.parent) and _private(base) else []
    except FileNotFoundError:
        return
    for folder in folders:
        if (owner := _view_owner(folder)) is not None:
            yield folder, owner


def view_stats(base: Path) -> dict[str, object]:
    entries = []
    total = 0
    for folder, owner in _owned_views(base):
        size = 0
        try:
            mtime = folder.lstat().st_mtime
        except FileNotFoundError:
            continue
        with suppress(OSError):
            marker = (folder / _LAST_USED).lstat()
            if stat.S_ISREG(marker.st_mode):
                mtime = marker.st_mtime
        for path, directories, files in os.walk(folder):
            directories[:] = [name for name in directories if not is_link(Path(path) / name)]
            for name in files:
                with suppress(FileNotFoundError):
                    info = (Path(path) / name).lstat()
                    if stat.S_ISREG(info.st_mode):
                        size += info.st_size
        entries.append({"id": folder.name, "kb_path": str(owner), "bytes": size, "mtime": mtime})
        total += size
    return {"count": len(entries), "bytes": total, "entries": entries}


def _wiki_is_gone(owner: Path) -> bool:
    try:
        owner.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def prune_views(base: Path, tell: Callable[[list[Path]], None]) -> tuple[int, list[Path]]:
    orphans = [(folder, owner) for folder, owner in _owned_views(base) if _wiki_is_gone(owner)]
    tell([owner for _, owner in orphans])
    removed = 0
    failed = []
    for folder, owner in orphans:
        if _view_owner(folder) == owner and _wiki_is_gone(owner):
            try:
                if remove_inside(base, folder):
                    removed += 1
                else:
                    failed.append(folder)
            except ValueError:
                failed.append(folder)
    return removed, failed


class FolderViewCache:
    """`work` is the folder a command searches in; one copy of it is kept per KB, named by its key."""

    def __init__(
        self, base: Path, kb_dir: Path, work: Path, now: Callable[[], float] = time.time,
        holds_state: Callable[[Path, str], bool] | None = None,
    ) -> None:
        self.base = base
        self.kb_dir = as_on_disk(kb_dir)
        self.kept = base / kept_name(self.kb_dir)
        self.work, self._now = work, now
        self._holds_state = holds_state
        self.program = program_id()

    @contextmanager
    def _locked(self) -> Iterator[bool]:
        lock = self.kept / ".view.lock"
        no_follow = getattr(os, "O_NOFOLLOW", 0)
        with ExitStack() as handles:
            try:
                if not no_follow and is_link(lock):
                    raise OSError("linked view lock")
                fd = os.open(lock, os.O_CREAT | os.O_RDWR | no_follow, 0o600)
                handles.callback(os.close, fd)
                regular = stat.S_ISREG(os.fstat(fd).st_mode)
                if regular:
                    handle = handles.enter_context(os.fdopen(fd, "r+b", closefd=False))
                    take_lock(handle)
            except OSError:
                regular = False
            yield regular

    def _touch(self) -> None:
        with suppress(OSError):
            fd, path = tempfile.mkstemp(prefix=".last-used-", dir=self.kept)
            try:
                os.close(fd)
                now = self._now()
                os.utime(path, (now, now))
                os.replace(path, self.kept / _LAST_USED)
            finally:
                Path(path).unlink(missing_ok=True)

    def _trusted_kept(self) -> bool:
        return all(_private_dir(folder) for folder in (self.base.parent, self.base, self.kept))

    def _note(self, folder: Path) -> dict[str, Any] | None:
        if not self._trusted_kept() or not _private_dir(folder):
            return None
        meta_path = folder / _META
        if is_link(meta_path) or not stat.S_ISREG(meta_path.lstat().st_mode):
            return None
        note = json.loads(meta_path.read_text(encoding="utf-8"))
        return note if isinstance(note, dict) else None

    def _inspect_folder(
        self, folder: Path, fits: Callable[[dict[str, Any]], bool] | None = None,
    ) -> tuple[str, dict[str, Any], list[tuple[str, str]]]:
        try:
            note = self._note(folder)
            if note is None or not isinstance(note.get("meta"), dict) or not isinstance(note.get("files"), dict):
                return "bad", {}, []
            meta = dict(note["meta"])
            items: list[tuple[str, str]] = list(note["files"].items())
            for name, digest in items:
                if not isinstance(name, str) or not isinstance(digest, str):
                    return "bad", {}, []
                posix = PurePosixPath(name)
                native = Path(name)
                if (not posix.parts or posix.is_absolute() or ".." in posix.parts
                        or native.anchor or ".." in native.parts):
                    return "bad", {}, []
            if fits is not None and not fits(meta):
                return "unfit", meta, items
            for name, digest in items:
                entry = folder
                for part in Path(name).parts:
                    entry /= part
                    if is_link(entry):
                        return "bad", {}, []
                if not stat.S_ISREG(entry.lstat().st_mode) or _file_sha256(entry) != digest:
                    return "bad", {}, []
            return "ok", meta, items
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return "bad", {}, []

    def _verified_note(self, folder: Path) -> dict[str, Any] | None:
        status, meta, _ = self._inspect_folder(folder)
        return meta if status == "ok" else None

    def last(self) -> dict[str, Any] | None:
        if not self._trusted_kept():
            return None
        try:
            folders = [f for f in self.kept.iterdir() if f.is_dir() and not f.name.startswith(("new-", "old-", ".backup-", "."))]
            newest = max(folders, key=lambda f: f.stat().st_mtime_ns, default=None)
            if newest is None or self._note(newest) is None:  # as `restore` does: only from folders that are this user's own
                return None
            return dict(json.loads((newest / _PROOF).read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def restore(self, key: str, fits: Callable[[dict[str, Any]], bool]) -> dict[str, Any] | None:
        """Link or copy the kept files of `key` to the work folder; None when they do not fit or are damaged."""
        if not self._trusted_kept():
            return None
        placed: list[Path] = []
        try:
            with self._locked() as locked:
                target = self.kept / key
                backup = self.kept / f".backup-{key}"
                if locked and not os.path.lexists(target) and _private_dir(backup):
                    with suppress(OSError):
                        os.replace(backup, target)
                folder = target
                status, meta, items = self._inspect_folder(target, fits)
                if status == "unfit" and (not os.path.lexists(backup) or self._verified_note(target) is not None):
                    return None
                if status != "ok":
                    folder = backup
                    status, meta, items = self._inspect_folder(backup, fits)
                    if status != "ok":
                        return None
                    if locked:
                        _clear_entry(target)
                        with suppress(OSError):
                            os.replace(backup, target)
                            folder = target
                for name, _ in items:
                    path = self.work / name
                    _place_file(folder / name, path, link=True)
                    placed.append(path)
                if locked:
                    self._touch()
                return meta
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            for target in placed:
                with suppress(OSError):
                    target.unlink(missing_ok=True)
            return None

    def keep(self, key: str, meta: dict[str, Any], proof: dict[str, Any] | None = None) -> None:
        """Replace what is kept. A failure only means that the next search checks everything again."""
        fresh: Path | None = None
        try:
            if not self._made():
                return
            fresh = Path(tempfile.mkdtemp(prefix="new-", dir=self.kept))
            files: dict[str, str] = {}
            for path in sorted(p for p in self.work.rglob("*") if p.is_file()):
                name = path.relative_to(self.work).as_posix()
                files[name] = _copy_with_sha256(path, fresh / name)
            note = json.dumps({"files": files, "meta": meta}, ensure_ascii=False)
            (fresh / _META).write_text(note, encoding="utf-8")
            if proof is not None:
                (fresh / _PROOF).write_text(json.dumps(proof, ensure_ascii=False), encoding="utf-8")
            with self._locked() as locked:
                if not locked:
                    return
                self._publish_view(key, fresh)
                fresh = None
                self._touch()
                self._tidy(key)
        except (OSError, ValueError, TypeError):
            pass
        finally:
            if fresh is not None:
                shutil.rmtree(fresh, ignore_errors=True)

    def _publish_view(self, key: str, fresh: Path) -> None:
        target = self.kept / key
        backup = self.kept / f".backup-{key}"
        has_target = os.path.lexists(target)
        has_backup = os.path.lexists(backup)
        valid_target = has_target and _private_dir(target) and (not has_backup or self._verified_note(target) is not None)
        if valid_target:
            _clear_entry(backup)
            os.replace(target, backup)
        else:
            if has_target:
                _clear_entry(target)
            if has_backup and self._verified_note(backup) is None:
                _clear_entry(backup)
        if _private_dir(backup):
            now = self._now()
            with suppress(OSError):
                os.utime(backup, (now, now))
        try:
            os.replace(fresh, target)
        except OSError:
            with suppress(OSError):
                if _private_dir(backup) and not os.path.lexists(target):
                    os.replace(backup, target)
            raise
        _clear_entry(backup)

    def _made(self) -> bool:
        """The folders for this KB are there, and for the user alone."""
        self.base.parent.parent.mkdir(parents=True, exist_ok=True)
        for folder in (self.base.parent, self.base, self.kept):
            folder.mkdir(mode=0o700, exist_ok=True)
            if not _private(folder):  # not repaired: something may already have been planted
                return False
        (self.kept / _KB).write_text(str(self.kb_dir), encoding="utf-8")
        return True

    def rows_folder(self) -> Path | None:
        """The place of the living database. It goes with all other copies in `forget`."""
        try:
            return self.kept / _ROWS if self._made() else None
        except OSError:
            return None

    def rows_folder_of_all(self) -> Path:
        """Where the living databases of every version lie; it need not be there."""
        return self.kept / _ROWS

    def rows_there(self) -> Path | None:
        """`rows_folder` for who only looks: nothing is made."""
        folder = self.kept / _ROWS
        try:
            return folder if all(_private(f) for f in (self.base.parent, self.base, self.kept, folder)) else None
        except OSError:
            return None

    def forget(self, rows: str | None = None, building: bool = False) -> bool:
        """Deletes every kept copy of this KB, for text that must be nowhere. False: something could not be deleted.

        `rows`: the living database may stay when it holds this state and nothing older. `building`: the build that takes the old
        text out of it follows at once."""
        others = self._under_other_names()
        gone = [self._remove(other) for other in others]
        return self._forget_own(rows, building) and all(gone)

    def _remove(self, folder: Path) -> bool:
        try:
            return remove_inside(self.base, folder)
        except ValueError:  # a link, or not below the folder of the copies
            return False

    def _under_other_names(self) -> list[Path]:
        """Copies of this KB that a program made which named them by the path as it was typed."""
        found = []
        for other in self.base.iterdir() if self.base.is_dir() else ():
            with suppress(OSError, UnicodeError):
                if other != self.kept and is_same(Path((other / _KB).read_text(encoding="utf-8")), self.kb_dir):
                    found.append(other)
        return found

    def _forget_own(self, rows: str | None, building: bool) -> bool:
        if not building:
            if rows is None:
                return self._remove(self.kept)
            holds_state = self._holds_state
            if holds_state is None:
                from gungye_wiki.adapters.store.living import holds_only

                holds_state = holds_only
            if not holds_state(self.kept / _ROWS, rows):
                return self._remove(self.kept)
        views = [f for f in self.kept.iterdir() if f.is_dir() and f.name != _ROWS] if self.kept.is_dir() else []
        return all([self._remove(old) for old in views])

    def _tidy(self, key: str) -> None:
        """Drop older copies of this KB (`<state>` and `<state>-refuted` belong together), and the copies of KBs whose folder is not here. Their databases stay for a while."""
        state = key.partition("-")[0]
        for old in self.kept.iterdir():
            if old.name.startswith(".backup-"):
                original = old.name.removeprefix(".backup-")
                with suppress(OSError):
                    if self._verified_note(self.kept / original) is not None or (
                        original.partition("-")[0] != state and self._now() - old.lstat().st_mtime > _ABANDONED_SECONDS
                    ):
                        _clear_entry(old)
            elif not old.is_dir() or old.name in (_ROWS, ".view.lock", _LAST_USED, ".last_used"):
                continue
            elif old.name.startswith(("new-", "old-")):
                if self._now() - old.stat().st_mtime > _ABANDONED_SECONDS:
                    shutil.rmtree(old, ignore_errors=True)
            elif not old.name.startswith(".") and old.name.partition("-")[0] != state:
                shutil.rmtree(old, ignore_errors=True)
        for other in self.base.iterdir():
            note = other / _KB
            if not note.is_file() or not _wiki_is_gone(Path(note.read_text(encoding="utf-8"))):
                continue
            if self._now() - _last_write(other / _ROWS) > _AWAY_SECONDS:
                shutil.rmtree(other, ignore_errors=True)
                continue
            for made in (f for f in other.iterdir() if f.is_dir() and f.name != _ROWS):
                shutil.rmtree(made, ignore_errors=True)
