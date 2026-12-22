"""The last reading of each source by each reader, in the user's cache folder and never in the KB:
rows are drawn from it as if a tool had just read the code, so nobody else may bring one."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from kagkit.adapters.cache.view_cache import _private, program_id

_KB = "kb.path"


class FolderReadings:
    def __init__(self, base: Path, kb_dir: Path, program: str = "") -> None:
        self.base, self.kb_dir = base, kb_dir.resolve()
        self.kept = base / hashlib.sha256(str(self.kb_dir).encode("utf-8", "surrogateescape")).hexdigest()[:32]
        self.program = program or program_id()

    def _file(self, source: str, reader: str) -> Path:
        return self.kept / f"{hashlib.sha256(json.dumps([source, reader]).encode('utf-8')).hexdigest()[:32]}.json"

    def get(self, source: str, reader: str, key: str) -> dict[str, Any] | None:
        path = self._file(source, reader)
        try:
            if not all(_private(f) for f in (self.base.parent, self.base, self.kept)) or path.is_symlink():
                return None
            head, _, body = path.read_text(encoding="utf-8").partition("\n")
            if head != f"{key} {hashlib.sha256(body.encode('utf-8')).hexdigest()}":
                return None
            data = json.loads(body)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def put(self, source: str, reader: str, key: str, data: dict[str, Any]) -> None:
        """Replace what is kept. A failure only means that the next map reads it again."""
        fresh = ""
        try:
            self.base.parent.parent.mkdir(parents=True, exist_ok=True)
            for folder in (self.base.parent, self.base, self.kept):
                folder.mkdir(mode=0o700, exist_ok=True)
                if not _private(folder):
                    return
            if not (self.kept / _KB).exists():
                (self.kept / _KB).write_text(str(self.kb_dir), encoding="utf-8")
                self._tidy()
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            handle, fresh = tempfile.mkstemp(prefix="new-", dir=self.kept)
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
                out.write(f"{key} {hashlib.sha256(body.encode('utf-8')).hexdigest()}\n{body}")
            os.replace(fresh, self._file(source, reader))
        except (OSError, ValueError, TypeError):
            if fresh:
                Path(fresh).unlink(missing_ok=True)

    def _tidy(self) -> None:
        """Drop the readings of KBs that no longer exist."""
        for other in self.base.iterdir():
            note = other / _KB
            if note.is_file() and not Path(note.read_text(encoding="utf-8")).is_dir():
                shutil.rmtree(other, ignore_errors=True)
