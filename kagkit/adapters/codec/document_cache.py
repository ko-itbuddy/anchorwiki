"""The derived pieces saved on this computer for one version of a document."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections import defaultdict
from pathlib import Path
from time import perf_counter
from typing import cast

from kagkit.domain.checks import LOCAL_DOCUMENTS, reviewed_chunk_ids
from kagkit.domain.model import Rows
from kagkit.domain.pieces import Piece


class DocumentCache:
    def __init__(self, folder: Path, policy: str) -> None:
        self._folder, self._policy = folder, policy

    now = staticmethod(perf_counter)

    def pieces(self, key: str, digest: str, pieces: list[Piece] | None = None) -> list[Piece] | None:
        name = hashlib.sha256((self._policy + key).encode("utf-8")).hexdigest()
        path = self._folder / name
        try:
            if pieces is None:
                if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
                    return None
                with path.open("rb") as cached:
                    if cached.read(65) != digest.encode("ascii") + b"\n":
                        return None
                    return cast(list[Piece], json.load(cached))
            self._folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self._folder, delete=False) as out:
                pending = Path(out.name)
                try:
                    out.write(digest.encode("ascii") + b"\n")
                    out.write(json.dumps(pieces, ensure_ascii=True).encode("ascii"))
                    out.close()
                    pending.replace(path)
                finally:
                    pending.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass  # an unavailable cache has no effect on the source
        return None


def local_passages(rows: Rows, adapters: dict[str, str]) -> set[str]:
    """A row with an independently stored link, or required as its parent, stays in the dumps."""
    docs = {str(src["name"]) for src in rows.table("source") if adapters.get(str(src["kind"]), str(src["kind"])) in LOCAL_DOCUMENTS}
    pinned = reviewed_chunk_ids(rows) | {str(link["chunk_id"]) for link in rows.table("chunk_node")}
    pieces = {str(row["chunk_id"]): row for row in rows.table("chunk")}
    pinned.update(key for key, row in pieces.items() if row["source"] not in docs)
    parents: dict[str, set[str]] = defaultdict(set)
    for key, row in pieces.items():
        if row.get("parent_id"):
            parents[key].add(str(row["parent_id"]))
    pending = list(pinned)
    while pending:
        next_parents = parents.get(pending.pop(), set()) - pinned
        pinned.update(next_parents)
        pending.extend(next_parents)
    return pieces.keys() - pinned
