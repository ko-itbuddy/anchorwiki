"""Null (no-op) SourceCache adapter."""

from __future__ import annotations

from typing import Any


class NullCache:
    name = "null"

    def get(self, key: str, locator_path: str) -> str | None:
        return None

    def put(
        self,
        key: str,
        locator_path: str,
        text: str,
        meta: dict[str, Any],
        *,
        full_text: str | None = None,
    ) -> tuple[bool, str]:
        return False, "null cache"

    def prune(self, is_servable_fn: Any) -> int:
        return 0

    def purge(self) -> int:
        return 0

    def stats(self) -> dict[str, Any]:
        return {
            "backend": "null",
            "entries": 0,
            "bytes": 0,
            "hits": 0,
            "misses": 0,
            "refused_ext": 0,
            "refused_name": 0,
            "refused_secret": 0,
            "refused_size": 0,
            "pruned": 0,
            "evicted": 0,
        }

    def mark_pruned(self, stamp_iso: str) -> None:
        return None

    def last_pruned(self) -> str | None:
        return None
