"""SQLite immutable source cache (§8: allowlist, deny list, whole-blob secret scan, LRU, prune)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.cache.models import CacheEntry, CacheMeta, CacheStats
from kagkit.domain.cache_policy import (
    DEFAULT_CACHE_CAP_BYTES,
    MAX_CACHE_BYTES,
    check_cache_path_admission,
    has_secret_content,
    is_denied_cache_path,
)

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


class SqliteSourceCache:
    name = "sqlite-cache"

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        cap_bytes: int = DEFAULT_CACHE_CAP_BYTES,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self.db_path = self.cache_dir / "cache.db"
        self.cap_bytes = max(1, int(cap_bytes))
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
    def _opened(self) -> Iterator[pw.SqliteDatabase]:
        """One connection for one step. The models stay unbound: each statement is handed this database."""
        self._ensure_dir_mode()
        # secure_delete: a dropped text is overwritten, not only marked as free
        db = pw.SqliteDatabase(str(self.db_path), pragmas={"secure_delete": "ON"}, autoconnect=False)
        try:
            db.connect()
            self._ensure_file_mode()
            yield db
        except pw.PeeweeException as exc:
            raise getattr(exc, "orig", exc) from None  # callers know the errors of SQLite
        finally:
            db.close()

    def _ensure_db(self) -> None:
        with self._opened() as db:
            for model in (CacheEntry, CacheMeta, CacheStats):
                pw.SchemaManager(model, db).create_table(safe=True)
            with db.atomic("IMMEDIATE"):
                # What is there already stays; unlike OR IGNORE, this passes over no other broken rule.
                CacheMeta.insert(key="read_seq", value="0").on_conflict(
                    conflict_target=[CacheMeta.key], preserve=[CacheMeta.value], where=pw.SQL("0")
                ).execute(db)
                CacheStats.insert_many([(k, 0) for k in _STAT_KEYS], fields=[CacheStats.key, CacheStats.value]).on_conflict(
                    conflict_target=[CacheStats.key], preserve=[CacheStats.value], where=pw.SQL("0")
                ).execute(db)
        self._ensure_file_mode()

    def _inc(self, db: pw.SqliteDatabase, stat_key: str, delta: int = 1) -> None:
        CacheStats.insert(key=stat_key, value=delta).on_conflict(
            conflict_target=[CacheStats.key], update={CacheStats.value: CacheStats.value + pw.EXCLUDED.value}
        ).execute(db)

    def _count(self, stat_key: str) -> None:
        with self._opened() as db:
            self._inc(db, stat_key)

    def _meta(self, db: pw.SqliteDatabase, key: str) -> Any:
        row = db.execute(CacheMeta.select(CacheMeta.value).where(CacheMeta.key == key)).fetchone()
        return row[0] if row else None

    def _set_meta(self, db: pw.SqliteDatabase, key: str, value: str) -> None:
        CacheMeta.insert(key=key, value=value).on_conflict(conflict_target=[CacheMeta.key], preserve=[CacheMeta.value]).execute(db)

    def _next_seq(self, db: pw.SqliteDatabase) -> int:
        last = self._meta(db, "read_seq")
        nxt = 1 if last is None else int(last) + 1
        self._set_meta(db, "read_seq", str(nxt))
        return nxt

    def _refuse(self, db: pw.SqliteDatabase, key: str, stat_key: str) -> None:
        """Count the refusal and drop what is stored under the key."""
        with db.atomic("IMMEDIATE"):
            self._inc(db, stat_key)
            CacheEntry.delete().where(CacheEntry.key == key).execute(db)

    def _forget(self, db: pw.SqliteDatabase, keys: list[str], stat_key: str) -> int:
        if keys:
            with db.atomic("IMMEDIATE"):
                for some in pw.chunked(keys, 1000):
                    CacheEntry.delete().where(CacheEntry.key.in_(some)).execute(db)
                self._inc(db, stat_key, len(keys))
        return len(keys)

    def _size(self, db: pw.SqliteDatabase) -> tuple[int, int]:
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
                anchor_json=str(meta.get("anchor_json", "{}")),
                locator_path=locator_path,
                text=text,
                byte_size=byte_size,
                last_read_seq=self._next_seq(db),
            ).on_conflict(
                conflict_target=[CacheEntry.key],
                preserve=[field for field in CacheEntry._meta.sorted_fields if field is not CacheEntry.key],
            ).execute(db)
        self._trim_lru()
        return True, "cached"

    def prune(self, is_servable_fn: Any) -> int:
        with self._opened() as db:
            query = CacheEntry.select(CacheEntry.key, CacheEntry.source, CacheEntry.kind, CacheEntry.anchor_json)
            to_delete = [
                str(key)
                for key, source, kind, anchor_json in db.execute(query).fetchall()
                if not is_servable_fn(str(source), str(kind), str(anchor_json))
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
