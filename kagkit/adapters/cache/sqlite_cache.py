"""SQLite immutable source cache (§8: allowlist, deny list, whole-blob secret scan, LRU, prune)."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from kagkit.adapters.cache._paths import default_cache_dir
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

    def _connect(self) -> sqlite3.Connection:
        self._ensure_dir_mode()
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete=ON")  # a dropped text is overwritten, not only marked as free
        self._ensure_file_mode()
        return conn

    def _ensure_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cache_entry (
                    key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    anchor_json TEXT NOT NULL,
                    locator_path TEXT NOT NULL,
                    text TEXT NOT NULL,
                    byte_size INTEGER NOT NULL,
                    last_read_seq INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cache_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cache_stats (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO cache_meta (key, value) VALUES ('read_seq', '0')"
            )
            for k in _STAT_KEYS:
                conn.execute(
                    "INSERT OR IGNORE INTO cache_stats (key, value) VALUES (?, 0)", (k,)
                )
            conn.commit()
        finally:
            conn.close()
        self._ensure_file_mode()

    def _inc(self, conn: sqlite3.Connection, stat_key: str, delta: int = 1) -> None:
        conn.execute(
            "INSERT INTO cache_stats (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = value + excluded.value",
            (stat_key, delta),
        )

    def _next_seq(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT value FROM cache_meta WHERE key = 'read_seq'"
        ).fetchone()
        nxt = int(row["value"]) + 1 if row else 1
        conn.execute(
            "INSERT INTO cache_meta (key, value) VALUES ('read_seq', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(nxt),),
        )
        return nxt

    def _trim_lru(self) -> int:
        conn = self._connect()
        evicted = 0
        try:
            total = int(
                conn.execute(
                    "SELECT COALESCE(SUM(byte_size), 0) AS s FROM cache_entry"
                ).fetchone()["s"]
            )
            if total <= self.cap_bytes:
                return 0
            rows = conn.execute(
                "SELECT key, byte_size FROM cache_entry ORDER BY last_read_seq ASC, key ASC"
            ).fetchall()
            to_delete: list[str] = []
            for r in rows:
                if total <= self.cap_bytes:
                    break
                to_delete.append(str(r["key"]))
                total -= int(r["byte_size"])
            for k in to_delete:
                conn.execute("DELETE FROM cache_entry WHERE key = ?", (k,))
                evicted += 1
            if evicted:
                self._inc(conn, "evicted", evicted)
            conn.commit()
            return evicted
        finally:
            conn.close()

    def get(self, key: str, locator_path: str) -> str | None:
        # Re-check filter 2 before serving.
        if is_denied_cache_path(locator_path) is not None:
            conn = self._connect()
            try:
                self._inc(conn, "refused_name")
                conn.execute("DELETE FROM cache_entry WHERE key = ?", (key,))
                conn.commit()
            finally:
                conn.close()
            return None

        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT text, locator_path FROM cache_entry WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                self._inc(conn, "misses")
                conn.commit()
                return None
            text = str(row["text"])
            stored_path = str(row["locator_path"])
            # Re-check filters 2 & 3 on stored entry before serving.
            if is_denied_cache_path(stored_path) is not None:
                self._inc(conn, "refused_name")
                conn.execute("DELETE FROM cache_entry WHERE key = ?", (key,))
                conn.commit()
                return None
            if has_secret_content(text, stored_path):
                self._inc(conn, "refused_secret")
                conn.execute("DELETE FROM cache_entry WHERE key = ?", (key,))
                conn.commit()
                return None
            seq = self._next_seq(conn)
            conn.execute(
                "UPDATE cache_entry SET last_read_seq = ? WHERE key = ?", (seq, key)
            )
            self._inc(conn, "hits")
            conn.commit()
            return text
        finally:
            conn.close()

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
            conn = self._connect()
            try:
                self._inc(conn, "refused_name")
                conn.commit()
            finally:
                conn.close()
            return False, denied

        ok_path, path_reason = check_cache_path_admission(locator_path)
        if not ok_path:
            conn = self._connect()
            try:
                self._inc(conn, "refused_ext")
                conn.commit()
            finally:
                conn.close()
            return False, path_reason

        # Size cap (complete file).
        if len(scan_blob.encode("utf-8")) > MAX_CACHE_BYTES:
            conn = self._connect()
            try:
                self._inc(conn, "refused_size")
                conn.commit()
            finally:
                conn.close()
            return False, f"file exceeds {MAX_CACHE_BYTES} bytes"

        # Filter 3: whole-file secret scan (never log matched text).
        if has_secret_content(scan_blob, locator_path):
            conn = self._connect()
            try:
                self._inc(conn, "refused_secret")
                conn.commit()
            finally:
                conn.close()
            return False, "refused_secret"

        byte_size = len(text.encode("utf-8"))
        conn = self._connect()
        try:
            seq = self._next_seq(conn)
            conn.execute(
                """
                INSERT INTO cache_entry (
                    key, source, kind, anchor_json, locator_path, text, byte_size, last_read_seq
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    source = excluded.source,
                    kind = excluded.kind,
                    anchor_json = excluded.anchor_json,
                    locator_path = excluded.locator_path,
                    text = excluded.text,
                    byte_size = excluded.byte_size,
                    last_read_seq = excluded.last_read_seq
                """,
                (
                    key,
                    str(meta.get("source", "")),
                    str(meta.get("kind", "")),
                    str(meta.get("anchor_json", "{}")),
                    locator_path,
                    text,
                    byte_size,
                    seq,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        self._trim_lru()
        return True, "cached"

    def prune(self, is_servable_fn: Any) -> int:
        conn = self._connect()
        pruned = 0
        try:
            rows = conn.execute(
                "SELECT key, source, kind, anchor_json FROM cache_entry"
            ).fetchall()
            to_delete: list[str] = []
            for r in rows:
                if not is_servable_fn(
                    str(r["source"]), str(r["kind"]), str(r["anchor_json"])
                ):
                    to_delete.append(str(r["key"]))
            for k in to_delete:
                conn.execute("DELETE FROM cache_entry WHERE key = ?", (k,))
                pruned += 1
            if pruned:
                self._inc(conn, "pruned", pruned)
            conn.commit()
            return pruned
        finally:
            conn.close()

    def purge(self) -> int:
        conn = self._connect()
        try:
            count = int(conn.execute("SELECT COUNT(*) AS c FROM cache_entry").fetchone()["c"])
            conn.execute("DELETE FROM cache_entry")
            conn.commit()
            conn.execute("VACUUM")  # older versions left dropped texts in the free pages
            return count
        finally:
            conn.close()

    def stats(self) -> dict[str, Any]:
        conn = self._connect()
        try:
            entries = int(conn.execute("SELECT COUNT(*) AS c FROM cache_entry").fetchone()["c"])
            total_bytes = int(
                conn.execute("SELECT COALESCE(SUM(byte_size), 0) AS s FROM cache_entry").fetchone()["s"]
            )
            out: dict[str, Any] = {
                "backend": "sqlite-cache",
                "path": str(self.db_path),
                "entries": entries,
                "bytes": total_bytes,
                "cap_bytes": self.cap_bytes,
            }
            for k in _STAT_KEYS:
                row = conn.execute(
                    "SELECT value FROM cache_stats WHERE key = ?", (k,)
                ).fetchone()
                out[k] = int(row["value"]) if row else 0
            return out
        finally:
            conn.close()

    def mark_pruned(self, stamp_iso: str) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO cache_meta (key, value) VALUES ('last_pruned', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (stamp_iso,),
            )
            conn.commit()
        finally:
            conn.close()

    def last_pruned(self) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT value FROM cache_meta WHERE key = 'last_pruned'"
            ).fetchone()
            return str(row["value"]) if row else None
        finally:
            conn.close()
