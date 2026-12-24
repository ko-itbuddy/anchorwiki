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
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

_META = "view.json"
_PROOF = "proof.json"  # what only a new check reads
_KB = "kb.path"
_ABANDONED_SECONDS = 3600


def program_id() -> str:
    """Hash of the installed program: another version may check or index differently."""
    root = Path(__file__).resolve().parents[3]
    h = hashlib.sha256(sys.version.encode("utf-8") + b"\0")
    for path in sorted(p for part in ("kagkit", "scripts") for p in (root / part).rglob("*.py")):
        h.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()


def files_id(files: Iterable[str]) -> str:
    """Hash of these files of the program alone, for what depends on nothing else."""
    root = Path(__file__).resolve().parents[3]
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode("utf-8") + b"\0" + (root / name).read_bytes() + b"\0")
    return h.hexdigest()


def _private(folder: Path) -> bool:
    """Whether only this user can have put something into `folder`."""
    if not hasattr(os, "getuid"):  # Windows: the profile folder carries the access rules
        return True
    info = folder.lstat()
    return stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022


class FolderViewCache:
    """`work` is the folder a command searches in; one copy of it is kept per KB, named by its key."""

    def __init__(self, base: Path, kb_dir: Path, work: Path) -> None:
        self.base = base
        self.kb_dir = kb_dir.resolve()
        self.kept = base / hashlib.sha256(str(self.kb_dir).encode("utf-8", "surrogateescape")).hexdigest()[:32]
        self.work = work
        self.program = program_id()

    def _note(self, folder: Path) -> dict[str, Any] | None:
        if not all(_private(f) for f in (self.base.parent, self.base, self.kept, folder)):
            return None
        return json.loads((folder / _META).read_text(encoding="utf-8"))

    def last(self) -> dict[str, Any] | None:
        try:
            folders = [f for f in self.kept.iterdir() if f.is_dir() and not f.name.startswith("new-")]
            newest = max(folders, key=lambda f: f.stat().st_mtime_ns, default=None)
            if newest is None or self._note(newest) is None:  # as `restore` does: only from folders that are this user's own
                return None
            return dict(json.loads((newest / _PROOF).read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def restore(self, key: str, fits: Callable[[dict[str, Any]], bool]) -> dict[str, Any] | None:
        """Copy the kept files of `key` to the work folder; None when they do not fit or are damaged."""
        folder = self.kept / key
        try:
            note = self._note(folder)
            if note is None:
                return None
            meta = dict(note["meta"])
            if not fits(meta):
                return None
            for name, digest in note["files"].items():
                data = (folder / name).read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    return None
                (self.work / name).parent.mkdir(parents=True, exist_ok=True)
                (self.work / name).write_bytes(data)
            return meta
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def keep(self, key: str, meta: dict[str, Any], proof: dict[str, Any] | None = None) -> None:
        """Replace what is kept. A failure only means that the next search checks everything again."""
        fresh: Path | None = None
        try:
            self.base.parent.parent.mkdir(parents=True, exist_ok=True)
            for folder in (self.base.parent, self.base, self.kept):
                folder.mkdir(mode=0o700, exist_ok=True)
                if not _private(folder):  # not repaired: something may already have been planted
                    return
            (self.kept / _KB).write_text(str(self.kb_dir), encoding="utf-8")
            fresh = Path(tempfile.mkdtemp(prefix="new-", dir=self.kept))
            files: dict[str, str] = {}
            for path in sorted(p for p in self.work.rglob("*") if p.is_file()):
                name = path.relative_to(self.work).as_posix()
                data = path.read_bytes()
                (fresh / name).parent.mkdir(parents=True, exist_ok=True)
                (fresh / name).write_bytes(data)
                files[name] = hashlib.sha256(data).hexdigest()
            note = json.dumps({"files": files, "meta": meta}, ensure_ascii=False)
            (fresh / _META).write_text(note, encoding="utf-8")
            if proof is not None:
                (fresh / _PROOF).write_text(json.dumps(proof, ensure_ascii=False), encoding="utf-8")
            shutil.rmtree(self.kept / key, ignore_errors=True)
            os.replace(fresh, self.kept / key)
            self._tidy(key)
        except (OSError, ValueError, TypeError):
            if fresh is not None:
                shutil.rmtree(fresh, ignore_errors=True)

    def forget(self) -> bool:
        """Deletes every kept copy of this KB, for text that must be nowhere. False: something could not be deleted."""
        shutil.rmtree(self.kept, ignore_errors=True)
        return not self.kept.exists()

    def _tidy(self, key: str) -> None:
        """Drop older copies of this KB, and the copies of KBs that no longer exist."""
        for old in self.kept.iterdir():
            if not old.is_dir() or old.name == key:
                continue
            # A young `new-*` may belong to a command that still runs.
            if not old.name.startswith("new-") or time.time() - old.stat().st_mtime > _ABANDONED_SECONDS:
                shutil.rmtree(old, ignore_errors=True)
        for other in self.base.iterdir():
            note = other / _KB
            if note.is_file() and not Path(note.read_text(encoding="utf-8")).is_dir():
                shutil.rmtree(other, ignore_errors=True)
