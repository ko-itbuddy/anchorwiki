"""Open the excerpt cache only when an operation needs it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from typing import Any

from gungye_wiki.ports.protocols import SourceCache


class LazySourceCache:
    name = "sqlite-cache"

    def __init__(self, factory: Callable[[], SourceCache]) -> None:
        self._factory = factory
        self._cache: SourceCache | None = None
        self._in_reading = False
        self._reading_started = False
        self._stack = ExitStack()

    def _opened(self) -> SourceCache:
        if self._cache is None:
            self._cache = self._factory()
        return self._cache

    def _for_excerpt(self) -> SourceCache:
        cache = self._opened()
        if self._in_reading and not self._reading_started and hasattr(cache, "reading"):
            self._stack.enter_context(cache.reading())
            self._reading_started = True
        return cache

    @contextmanager
    def reading(self) -> Iterator[None]:
        if self._in_reading:
            yield
            return
        self._in_reading = True
        try:
            with self._stack:
                yield
        finally:
            self._reading_started = self._in_reading = False

    def get(self, key: str, locator_path: str) -> str | None:
        return self._for_excerpt().get(key, locator_path)

    def put(
        self, key: str, locator_path: str, text: str, meta: dict[str, Any], *, full_text: str | None = None,
    ) -> tuple[bool, str]:
        return self._for_excerpt().put(key, locator_path, text, meta, full_text=full_text)

    def stats(self) -> dict[str, Any]:
        return self._opened().stats()

    def purge(self) -> int:
        return self._opened().purge()

    def prune(self, is_servable: Any) -> int:
        return self._for_excerpt().prune(is_servable)

    def mark_pruned(self, stamp_iso: str) -> None:
        self._for_excerpt().mark_pruned(stamp_iso)

    def last_pruned(self) -> str | None:
        return self._for_excerpt().last_pruned()
