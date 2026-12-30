"""The merge gate checks files without SQLite."""

import tempfile
import unittest
from pathlib import Path

from kagkit.adapters.codec import sqldump6
from kagkit.adapters.codec.compression import encode
from kagkit.adapters.codec.light_check import STAMP, check_merged, stamp_text
from tests.rows_contract import A, B, edge, node
from tests.test_fresh_read import git


class LightCITest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        git(self.top, "init", "-qb", "main")
        self.kb = self.top / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        (self.kb / "kb.toml").write_text('codec = "sqldump-6"\n', encoding="utf-8")

    def put(self, table: str, data: bytes) -> None:
        (self.kb / "dumps" / f"{table}.sql").write_bytes(encode(data, "gzip"))

    def test_compressed_sql_and_advisory_stamp(self) -> None:
        files = sqldump6.encode_tables({"node": [node(A), node(B)], "edge": [edge(A, B)]}, {"node": [1, 2], "edge": [3]})
        for name, data in files.items():
            self.put(name, data)
        self.assertFalse(check_merged(self.kb, "installed"))
        (self.kb / STAMP).write_text(stamp_text(self.kb, "installed"), encoding="ascii")
        self.assertTrue(check_merged(self.kb, "installed"))
        self.put("edge", b"")
        self.assertFalse(check_merged(self.kb, "installed"))
        self.put("edge", files["edge"])
        self.put("node", b"")
        with self.assertRaisesRegex(ValueError, "missing node"):
            check_merged(self.kb, "installed")

    def test_bad_rows_and_database(self) -> None:
        files = sqldump6.encode_tables({"node": [node(A)]}, {"node": [1]})
        token = "ghp_" + "Ab1c" * 9
        for data, why in (
            (files["node"] * 2, "duplicate primary key"),
            (b"<<<<<<< HEAD\n", "invalid SQL"),
            (files["node"].replace(b"'run'", f"'{token}'".encode()), "possible"),
            (files["node"].replace(b"'run'", b"'someone@contoso.com'"), "possible"),
        ):
            with self.subTest(why=why):
                self.put("node", data)
                with self.assertRaisesRegex(ValueError, why):
                    check_merged(self.kb, "installed")
        self.put("node", b"")
        (self.top / "kb.db-wal").touch()
        git(self.top, "add", "kb.db-wal")
        with self.assertRaisesRegex(ValueError, "forbidden"):
            check_merged(self.kb, "installed")
