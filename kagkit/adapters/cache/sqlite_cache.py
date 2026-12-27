"""SQLite immutable source cache (§8: allowlist, deny list, whole-blob secret scan, LRU, prune)."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.cache.models import CacheEntry, CacheEntryAnchor, CacheMeta, CacheStats
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.stored_text import unquoted
from kagkit.domain.cache_policy import (
    DEFAULT_CACHE_CAP_BYTES,
    MAX_CACHE_BYTES,
    check_cache_path_admission,
    has_secret_content,
    is_denied_cache_path,
)
from kagkit.domain.model import canonical_json

_STAT_KEYS: tuple[str, ...] = (
    "hits",
    "misses",
    "refused_ext",
    "refused_name",
    "refused_secret",
    "refused_size",
    "pruned",
    "evicted",
)


def _encode_scalar(val: Any) -> tuple[str, str | None, int | None, float | None]:
    if val is None:
        return "null", None, None, None
    if isinstance(val, bool):
        return "bool", None, int(val), None
    if isinstance(val, int):
        return "int", None, val, None
    if isinstance(val, float):
        return "float", None, None, val
    if isinstance(val, str):
        return "str", val, None, None
    raise TypeError(f"unsupported scalar value for cache anchor: {type(val).__name__}")


def _decode_scalar(val_type: str, val_text: str | None, val_int: int | None, val_real: float | None) -> Any:
    if val_type == "null":
        return None
    if val_type == "bool":
        return bool(val_int)
    if val_type == "int":
        return val_int
    if val_type == "float":
        return val_real
    return val_text if val_text is not None else ""


def _anchor_rows(key: str, raw_anchor: Any) -> list[tuple[str, str, str, str | None, int | None, float | None]]:
    if isinstance(raw_anchor, str):
        try:
            data = json.loads(raw_anchor or "{}")
        except ValueError:
            data = {}
    elif isinstance(raw_anchor, dict):
        data = raw_anchor
    else:
        data = {}
    if not isinstance(data, dict):
        return []
    out: list[tuple[str, str, str, str | None, int | None, float | None]] = []
    for field, val in sorted(data.items()):
        vt, vt_s, vi, vr = _encode_scalar(val)
        out.append((key, str(field), vt, vt_s, vi, vr))
    return out


CACHE_DB_NAME = "cache-2.db"


class SqliteSourceCache:
    name = "sqlite-cache"

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        cap_bytes: int = DEFAULT_CACHE_CAP_BYTES,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self.db_path = self.cache_dir / CACHE_DB_NAME
        self.cap_bytes = max(1, int(cap_bytes))
        self._shared: Writing | None = None
        self._ensure_db()
        self._trim_lru()

    def _ensure_dir_mode(self) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.cache_dir, 0o700)
        except OSError:
            pass

    def _ensure_file_mode(self) -> None:
        if self.db_path.exists():
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    @contextmanager
    def reading(self) -> Iterator[None]:
        """Reuses one connection across repeated `get`/`put` calls in a block; closes on exit."""
        if self._shared is not None:
            yield
            return
        self._ensure_dir_mode()
        with unquoted(self.db_path), closing(sqlite3.connect(str(self.db_path), isolation_level=None)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA secure_delete=ON")
            self._ensure_file_mode()
            self._shared = Writing(conn)
            try:
                yield
            finally:
                self._shared = None

    @contextmanager
    def _opened(self) -> Iterator[Writing]:
        """One connection for one step. The models stay unbound: each statement is handed this database."""
        if self._shared is not None:
            yield self._shared
            return
        self._ensure_dir_mode()
        with unquoted(self.db_path), closing(sqlite3.connect(str(self.db_path), isolation_level=None)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA secure_delete=ON")  # a dropped text is overwritten, not only marked as free
            self._ensure_file_mode()
            yield Writing(conn)

    def _ensure_db(self) -> None:
        with self._opened() as db:
            for model in (CacheEntry, CacheEntryAnchor, CacheMeta, CacheStats):
                pw.SchemaManager(model, db).create_all(safe=True)
            with db.atomic("IMMEDIATE"):
                # What is there already stays; unlike OR IGNORE, this passes over no other broken rule.
                CacheMeta.insert(key="read_seq", value="0").on_conflict(
                    conflict_target=[CacheMeta.key], preserve=[CacheMeta.value], where=pw.SQL("0")
                ).execute(db)
                CacheStats.insert_many([(k, 0) for k in _STAT_KEYS], fields=[CacheStats.key, CacheStats.value]).on_conflict(
                    conflict_target=[CacheStats.key], preserve=[CacheStats.value], where=pw.SQL("0")
                ).execute(db)
        self._ensure_file_mode()

    def _inc(self, db: Writing, stat_key: str, delta: int = 1) -> None:
        CacheStats.insert(key=stat_key, value=delta).on_conflict(
            conflict_target=[CacheStats.key], update={CacheStats.value: CacheStats.value + pw.EXCLUDED.value}
        ).execute(db)

    def _count(self, stat_key: str) -> None:
        with self._opened() as db:
            self._inc(db, stat_key)

    def _meta(self, db: Writing, key: str) -> Any:
        row = db.execute(CacheMeta.select(CacheMeta.value).where(CacheMeta.key == key)).fetchone()
        return row[0] if row else None

    def _set_meta(self, db: Writing, key: str, value: str) -> None:
        CacheMeta.insert(key=key, value=value).on_conflict(conflict_target=[CacheMeta.key], preserve=[CacheMeta.value]).execute(db)

    def _next_seq(self, db: Writing) -> int:
        last = self._meta(db, "read_seq")
        nxt = 1 if last is None else int(last) + 1
        self._set_meta(db, "read_seq", str(nxt))
        return nxt

    def _refuse(self, db: Writing, key: str, stat_key: str) -> None:
        """Count the refusal and drop what is stored under the key."""
        with db.atomic("IMMEDIATE"):
            self._inc(db, stat_key)
            CacheEntry.delete().where(CacheEntry.key == key).execute(db)

    def _forget(self, db: Writing, keys: list[str], stat_key: str) -> int:
        if keys:
            with db.atomic("IMMEDIATE"):
                for some in pw.chunked(keys, 1000):
                    CacheEntry.delete().where(CacheEntry.key.in_(some)).execute(db)
                self._inc(db, stat_key, len(keys))
        return len(keys)

    def _size(self, db: Writing) -> tuple[int, int]:
        """(entries, bytes of their texts)."""
        total = pw.fn.COALESCE(pw.fn.SUM(CacheEntry.byte_size), 0)
        count, size = db.execute(CacheEntry.select(pw.fn.COUNT(pw.SQL("*")), total)).fetchone()
        return int(count), int(size)

    def _trim_lru(self) -> int:
        with self._opened() as db:
            total = self._size(db)[1]
            if total <= self.cap_bytes:
                return 0
            oldest = CacheEntry.select(CacheEntry.key, CacheEntry.byte_size).order_by(CacheEntry.last_read_seq, CacheEntry.key)
            to_delete: list[str] = []
            for key, byte_size in db.execute(oldest).fetchall():
                if total <= self.cap_bytes:
                    break
                to_delete.append(str(key))
                total -= int(byte_size)
            return self._forget(db, to_delete, "evicted")

    def get(self, key: str, locator_path: str) -> str | None:
        # Re-check filter 2 before serving.
        if is_denied_cache_path(locator_path) is not None:
            with self._opened() as db:
                self._refuse(db, key, "refused_name")
            return None

        with self._opened() as db:
            query = CacheEntry.select(CacheEntry.text, CacheEntry.locator_path).where(CacheEntry.key == key)
            row = db.execute(query).fetchone()
            if row is None:
                self._inc(db, "misses")
                return None
            text, stored_path = str(row[0]), str(row[1])
            # Re-check filters 2 & 3 on stored entry before serving.
            if is_denied_cache_path(stored_path) is not None:
                self._refuse(db, key, "refused_name")
                return None
            if has_secret_content(text, stored_path):
                self._refuse(db, key, "refused_secret")
                return None
            with db.atomic("IMMEDIATE"):
                seq = self._next_seq(db)
                CacheEntry.update(last_read_seq=seq).where(CacheEntry.key == key).execute(db)
                self._inc(db, "hits")
            return text

    def put(
        self,
        key: str,
        locator_path: str,
        text: str,
        meta: dict[str, Any],
        *,
        full_text: str | None = None,
    ) -> tuple[bool, str]:
        scan_blob = full_text if full_text is not None else text
        # Filters 1 & 2: allowlist + denylist.
        denied = is_denied_cache_path(locator_path)
        if denied is not None:
            self._count("refused_name")
            return False, denied

        ok_path, path_reason = check_cache_path_admission(locator_path)
        if not ok_path:
            self._count("refused_ext")
            return False, path_reason

        # Size cap (complete file).
        if len(scan_blob.encode("utf-8")) > MAX_CACHE_BYTES:
            self._count("refused_size")
            return False, f"file exceeds {MAX_CACHE_BYTES} bytes"

        # Filter 3: whole-file secret scan (never log matched text).
        if has_secret_content(scan_blob, locator_path):
            self._count("refused_secret")
            return False, "refused_secret"

        byte_size = len(text.encode("utf-8"))
        with self._opened() as db, db.atomic("IMMEDIATE"):
            CacheEntry.insert(
                key=key,
                source=str(meta.get("source", "")),
                kind=str(meta.get("kind", "")),
                locator_path=locator_path,
                text=text,
                byte_size=byte_size,
                last_read_seq=self._next_seq(db),
            ).on_conflict(
                conflict_target=[CacheEntry.key],
                preserve=[field for field in CacheEntry._meta.sorted_fields if field is not CacheEntry.key],
            ).execute(db)
            CacheEntryAnchor.delete().where(CacheEntryAnchor.entry_key == key).execute(db)
            if anchor_rows := _anchor_rows(key, meta.get("anchor_json", "{}")):
                CacheEntryAnchor.insert_many(
                    anchor_rows,
                    fields=[
                        CacheEntryAnchor.entry_key,
                        CacheEntryAnchor.field,
                        CacheEntryAnchor.val_type,
                        CacheEntryAnchor.val_text,
                        CacheEntryAnchor.val_int,
                        CacheEntryAnchor.val_real,
                    ],
                ).execute(db)
        self._trim_lru()
        return True, "cached"

    def prune(self, is_servable_fn: Any) -> int:
        with self._opened() as db:
            query = CacheEntry.select(CacheEntry.key, CacheEntry.source, CacheEntry.kind)
            entries = db.execute(query).fetchall()
            anchors: dict[str, dict[str, Any]] = {}
            keys = sorted({str(key) for key, _, _ in entries})
            for some in pw.chunked(keys, 500):
                aq = CacheEntryAnchor.select(
                    CacheEntryAnchor.entry_key,
                    CacheEntryAnchor.field,
                    CacheEntryAnchor.val_type,
                    CacheEntryAnchor.val_text,
                    CacheEntryAnchor.val_int,
                    CacheEntryAnchor.val_real,
                ).where(CacheEntryAnchor.entry_key.in_(some))
                for entry_key, field, vt, vt_s, vi, vr in db.execute(aq).fetchall():
                    anchors.setdefault(str(entry_key), {})[str(field)] = _decode_scalar(str(vt), vt_s, vi, vr)
            to_delete = [
                str(key)
                for key, source, kind in entries
                if not is_servable_fn(str(source), str(kind), canonical_json(anchors.get(str(key), {})))
            ]
            return self._forget(db, to_delete, "pruned")

    def purge(self) -> int:
        with self._opened() as db:
            with db.atomic("IMMEDIATE"):
                count = int(CacheEntry.delete().execute(db))
            db.execute_sql("VACUUM")  # by hand: Peewee has no word for it; the free pages may still hold dropped texts
            return count

    def stats(self) -> dict[str, Any]:
        with self._opened() as db:
            entries, total_bytes = self._size(db)
            out: dict[str, Any] = {
                "backend": "sqlite-cache",
                "path": str(self.db_path),
                "entries": entries,
                "bytes": total_bytes,
                "cap_bytes": self.cap_bytes,
            }
            query = CacheStats.select(CacheStats.key, CacheStats.value).where(CacheStats.key.in_(_STAT_KEYS))
            counted = dict(db.execute(query).fetchall())
            for k in _STAT_KEYS:
                out[k] = int(counted[k]) if k in counted else 0
            return out

    def mark_pruned(self, stamp_iso: str) -> None:
        with self._opened() as db:
            self._set_meta(db, "last_pruned", stamp_iso)

    def last_pruned(self) -> str | None:
        with self._opened() as db:
            value = self._meta(db, "last_pruned")
        return None if value is None else str(value)
