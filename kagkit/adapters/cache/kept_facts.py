"""What identifies something in the other KBs of the user's list, kept on this machine: taking it out of a large KB is slow.

It lies in the user's cache folder beside the kept views, for the user alone, one file per KB. The key says which
content it was taken from and by which program. Whatever does not fit or cannot be read counts as not there, and then
the KB itself is read.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
from collections.abc import Collection
from pathlib import Path

from kagkit.adapters.cache.view_cache import files_id
from kagkit.domain.redaction import find_values
from kagkit.domain.telling import Facts

# The files that decide what is taken out of a KB, and how it is written here.
_TAKES_OUT = tuple(f"kagkit/{name}.py" for name in (
    "adapters/cache/kept_facts", "adapters/codec/deletions", "adapters/codec/sqldump", "adapters/own_source", "adapters/peers", "domain/redaction",
    "domain/repository", "domain/telling",
))
_ABANDONED_SECONDS = 3600


def _only_mine(path: Path, kind: int) -> bool:
    """Whether it is of this kind and nobody else can read or write it."""
    info = path.lstat()
    if stat.S_IFMT(info.st_mode) != kind:
        return False
    # Windows: the profile folder carries the access rules.
    return not hasattr(os, "getuid") or (info.st_uid == os.getuid() and not info.st_mode & 0o077)


class KeptFacts:
    def __init__(self, base: Path) -> None:
        self.folder = base / "others"

    def _place(self, kb_dir: Path) -> Path:
        return self.folder / hashlib.sha256(str(kb_dir.resolve()).encode("utf-8", "surrogateescape")).hexdigest()[:32]

    def _key(self, content: str) -> str:
        return hashlib.sha256(f"{files_id(_TAKES_OUT)}\0{content}".encode()).hexdigest()

    def get(self, kb_dir: Path, content: str) -> Facts | None:
        """The facts of the KB in `kb_dir` as `content` names it; None: read the KB itself."""
        place = self._place(kb_dir)
        try:
            if not (_only_mine(self.folder, stat.S_IFDIR) and _only_mine(place, stat.S_IFREG)):
                return None
            head, _, body = place.read_bytes().partition(b"\n")
            if head.decode("ascii") != f"{self._key(content)} {hashlib.sha256(body).hexdigest()}":
                return None
            said = json.loads(body)
            return Facts(dict(said["phrases"]), tuple(said["commits"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def put(self, kb_dir: Path, content: str, facts: Facts) -> None:
        """Replace the entry of this KB. A failure only means that the next answer reads the KB again."""
        if find_values("\n".join(facts.phrases.values())):
            return  # a value that no file may hold; leaving it out would compare less than the KB itself does
        fresh = ""
        try:
            self.folder.parent.mkdir(parents=True, exist_ok=True)
            self.folder.mkdir(mode=0o700, exist_ok=True)
            if not _only_mine(self.folder, stat.S_IFDIR):  # not repaired: something may already have been planted
                return
            body = json.dumps({"phrases": facts.phrases, "commits": facts.commits}, ensure_ascii=False).encode("utf-8")
            handle, fresh = tempfile.mkstemp(prefix="new-", dir=self.folder)  # readable by the user alone
            with os.fdopen(handle, "wb") as out:
                out.write(f"{self._key(content)} {hashlib.sha256(body).hexdigest()}\n".encode("ascii") + body)
            os.replace(fresh, self._place(kb_dir))
        except (OSError, ValueError):
            if fresh:
                Path(fresh).unlink(missing_ok=True)

    def forget(self, kb_dir: Path) -> bool:
        """Deletes the entry of this KB, for text that must be nowhere. False: it could not be deleted."""
        try:
            self._place(kb_dir).unlink(missing_ok=True)
            return True
        except OSError:
            return False

    def tidy(self, listed: Collection[Path]) -> None:
        """Drop what belongs to no KB of the list."""
        names = {self._place(kb_dir).name for kb_dir in listed}
        try:
            for path in self.folder.iterdir():
                # A young `new-*` may belong to a command that still runs.
                young = path.name.startswith("new-") and time.time() - path.lstat().st_mtime < _ABANDONED_SECONDS
                if path.name not in names and not young:
                    path.unlink()
        except OSError:
            return
