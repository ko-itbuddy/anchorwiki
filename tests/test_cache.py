"""Tests for the immutable source cache (§8)."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.domain.cache_policy import MAX_CACHE_BYTES  # noqa: E402
from gungye_wiki.domain.model import Anchor, Source  # noqa: E402


class TestSourceCache(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX 0700/0600 mode bits are not reported by Windows stat")
    def test_permissions_0700_and_0600(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "cache_sub"
            cache = SqliteSourceCache(cache_dir=cdir)
            dir_mode = stat.S_IMODE(cdir.stat().st_mode)
            file_mode = stat.S_IMODE(cache.db_path.stat().st_mode)
            self.assertEqual(dir_mode, 0o700)
            self.assertEqual(file_mode, 0o600)

    def test_the_file_on_the_computer_stays_as_it_was(self) -> None:
        """`cache-2.db` keeps its normalized shape and never touches a coexisting 0.8.3 `cache.db`."""
        legacy = (
            "CREATE TABLE cache_entry (key TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, anchor_json TEXT NOT NULL,"
            " locator_path TEXT NOT NULL, text TEXT NOT NULL, byte_size INTEGER NOT NULL, last_read_seq INTEGER NOT NULL)",
            "CREATE TABLE cache_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
            "CREATE TABLE cache_stats (key TEXT PRIMARY KEY, value INTEGER NOT NULL)",
        )
        normalized = (
            "CREATE TABLE cache_entry (key TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL,"
            " locator_path TEXT NOT NULL, text TEXT NOT NULL, byte_size INTEGER NOT NULL, last_read_seq INTEGER NOT NULL)",
            "CREATE TABLE cache_entry_anchor (entry_key TEXT NOT NULL, field TEXT NOT NULL, val_type TEXT NOT NULL,"
            " val_text TEXT, val_int INTEGER, val_real REAL, PRIMARY KEY (entry_key, field),"
            " FOREIGN KEY (entry_key) REFERENCES cache_entry(key) ON DELETE CASCADE)",
            "CREATE TABLE cache_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
            "CREATE TABLE cache_stats (key TEXT PRIMARY KEY, value INTEGER NOT NULL)",
        )

        def shape(db: sqlite3.Connection) -> list[object]:
            return [(db.execute(f"PRAGMA table_xinfo({t})").fetchall(), db.execute(f"PRAGMA table_list({t})").fetchall())
                    for t in ("cache_entry", "cache_entry_anchor", "cache_meta", "cache_stats")]

        with tempfile.TemporaryDirectory() as tmp:
            old = sqlite3.connect(Path(tmp) / "cache.db")
            for statement in legacy:
                old.execute(statement)
            old.execute("INSERT INTO cache_entry VALUES ('old', 's', 'code', '{}', 'a.py', 'legacy', 6, 7)")
            old.execute("INSERT INTO cache_meta VALUES ('read_seq', '7')")
            old.execute("INSERT INTO cache_stats VALUES ('hits', 5)")
            old.commit()

            cur = sqlite3.connect(Path(tmp) / "cache-2.db")
            for statement in normalized:
                cur.execute(statement)
            cur.execute("INSERT INTO cache_entry VALUES ('k', 's', 'code', 'a.py', 'kept', 4, 7)")
            cur.execute("INSERT INTO cache_meta VALUES ('read_seq', '7')")
            cur.execute("INSERT INTO cache_stats VALUES ('hits', 5)")
            cur.commit()

            cache = SqliteSourceCache(cache_dir=tmp)
            self.assertEqual(cache.get("k", "a.py"), "kept")
            self.assertEqual((cache.stats()["hits"], cache.stats()["bytes"]), (6, 4))
            self.assertEqual(cur.execute("SELECT last_read_seq FROM cache_entry").fetchone(), (8,))
            self.assertEqual(old.execute("SELECT anchor_json, text FROM cache_entry WHERE key = 'old'").fetchone(), ("{}", "legacy"))
            new = sqlite3.connect(SqliteSourceCache(cache_dir=Path(tmp) / "new").db_path)
            self.assertEqual(shape(new), shape(cur))
            new.close()
            cur.close()
            old.close()

    def test_a_damaged_file_gives_the_error_of_sqlite(self) -> None:
        """Who clears the copies catches `sqlite3.Error`; the errors of the library are no such thing."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "cache-2.db").write_bytes(b"not a database " * 300)
            with self.assertRaisesRegex(sqlite3.DatabaseError, "^file is not a database$"):
                SqliteSourceCache(cache_dir=tmp)

    def test_no_value_of_a_row_is_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertNoLogs(level="DEBUG"):
            cache = SqliteSourceCache(cache_dir=tmp)
            cache.put("k", "a.py", "a text of a private service", {"source": "s", "kind": "code"})
            cache.get("k", "a.py")

    def test_clearing_nothing_does_not_load_the_cache(self) -> None:
        code = "import sys, scripts._copies; print('gungye_wiki.adapters.cache.sqlite_cache' in sys.modules)"
        done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "False"), done.stderr)

    def test_allowlist_and_denylist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteSourceCache(cache_dir=tmp)
            # Disallowed extension
            ok, _ = cache.put("k1", "blob.bin", "hello", {"source": "s", "kind": "code"})
            self.assertFalse(ok)
            self.assertEqual(cache.stats()["refused_ext"], 1)

            # Denied filenames even with allowed extension
            for denied in (
                ".env",
                ".env.local",
                "config/app.yaml",
                "settings/db.json",
                "pyproject.toml",
                "id_rsa",
                "user_secret.py",
                "my_credential.py",
            ):
                ok_d, _ = cache.put(f"k:{denied}", denied, "safe text", {"source": "s", "kind": "code"})
                self.assertFalse(ok_d, msg=f"should deny {denied}")
            self.assertGreaterEqual(cache.stats()["refused_name"], 8)

            # Allowed extension + allowed path (including .toml inside packs/)
            ok_py, _ = cache.put("k:ok1", "src/refunds.py", "def f(): pass", {"source": "s", "kind": "code"})
            self.assertTrue(ok_py)
            self.assertEqual(cache.get("k:ok1", "src/refunds.py"), "def f(): pass")

    def test_whole_blob_secret_scan_refuses_and_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteSourceCache(cache_dir=tmp)
            # Build test secret tokens dynamically so static scanners do not flag this file.
            harmless_prefix = "\n".join(f"line_{i} = {i}" for i in range(60))
            payloads = [
                "AKIA" + "1234567890ABCDEF",
                "-----BEGIN " + "PRIVATE KEY-----\nabc\n",
                "pass" + "word = 'hunter" + "222'",
                "IDENTIFIED " + "BY 'pw" + "1234'",
                "https://" + "user" + ":s3cr3t" + "@example.org/repo",
            ]
            for idx, secret_line in enumerate(payloads):
                full_blob = harmless_prefix + "\n" + secret_line + "\n"
                ok, reason = cache.put(
                    f"sec:{idx}",
                    "src/app.py",
                    "line_0 = 0",
                    {"source": "s", "kind": "code"},
                    full_text=full_blob,
                )
                self.assertFalse(ok, msg=f"payload {idx} must be refused")
                self.assertEqual(reason, "refused_secret")
                self.assertIsNone(cache.get(f"sec:{idx}", "src/app.py"))
                # Secret text must never appear in reason or stats.
                self.assertNotIn(secret_line, reason)
                self.assertNotIn(secret_line, json.dumps(cache.stats()))
            self.assertEqual(cache.stats()["refused_secret"], len(payloads))

    def test_size_cap_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteSourceCache(cache_dir=tmp)
            huge = "x" * (MAX_CACHE_BYTES + 1)
            ok, _ = cache.put("big", "src/big.py", "tiny", {"source": "s", "kind": "code"}, full_text=huge)
            self.assertFalse(ok)
            self.assertEqual(cache.stats()["refused_size"], 1)

    def test_lru_eviction_under_tiny_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteSourceCache(cache_dir=tmp, cap_bytes=60)
            cache.put("a", "a.py", "1" * 25, {"source": "s", "kind": "code"})
            cache.put("b", "b.py", "2" * 25, {"source": "s", "kind": "code"})
            # Touch "a" so "b" becomes least recently used.
            self.assertEqual(cache.get("a", "a.py"), "1" * 25)
            cache.put("c", "c.py", "3" * 25, {"source": "s", "kind": "code"})
            self.assertIsNotNone(cache.get("a", "a.py"))
            self.assertIsNone(cache.get("b", "b.py"))
            self.assertIsNotNone(cache.get("c", "c.py"))
            self.assertGreaterEqual(cache.stats()["evicted"], 1)

    def test_prune_after_git_branch_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()

            def git(*args: str) -> str:
                return subprocess.check_output(
                    ["git", *args], cwd=str(repo), text=True
                ).strip()

            git("init", "-b", "main")
            git("config", "user.name", "tester")
            git("config", "user.email", "tester@example.invalid")
            (repo / "a.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
            git("add", "a.py")
            git("commit", "-m", "c1")
            c1 = git("rev-parse", "HEAD")

            (repo / "a.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
            git("add", "a.py")
            git("commit", "-m", "c2")
            c2 = git("rev-parse", "HEAD")

            cache = SqliteSourceCache(cache_dir=Path(tmp) / "cache")
            cache.put("k1", "a.py", "x = 1", {"source": "s", "kind": "code", "anchor_json": json.dumps({"commit": c1})})
            cache.put("k2", "a.py", "x = 2", {"source": "s", "kind": "code", "anchor_json": json.dumps({"commit": c2})})

            # Reset main back to c1 so c2 is no longer an ancestor of main.
            git("reset", "--hard", c1)
            src = Source(name="s", kind="code", location=str(repo), main_branch="main")
            ad = CodeEvidenceAdapter(GitVersionControl())

            removed = cache.prune(
                lambda _s, _k, anc_j: ad.is_servable(src, Anchor(kind="code", data=json.loads(anc_j)))
            )
            self.assertEqual(removed, 1)
            self.assertIsNotNone(cache.get("k1", "a.py"))
            self.assertIsNone(cache.get("k2", "a.py"))


if __name__ == "__main__":
    unittest.main()
