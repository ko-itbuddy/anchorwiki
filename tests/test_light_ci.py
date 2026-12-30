"""The merge gate checks files without SQLite."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kagkit.adapters.codec import sqldump6
from kagkit.adapters.codec.compression import encode
from kagkit.adapters.codec.light_check import STAMP, check_merged, stamp_text
from tests.rows_contract import A, B, chunk, edge, node
from tests.test_fresh_read import git


class LightCITest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        git(self.top, "init", "-qb", "main")
        self.kb = self.top / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        (self.kb / "kb.toml").write_text('codec = "sqldump-6"\n', encoding="utf-8")

    def put(self, table: str, data: bytes) -> None:
        path = self.kb / "dumps" / f"{table}.sql"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(encode(data, "gzip"))

    def test_incomplete_and_mixed_shards_are_refused(self) -> None:
        self.put("node/0", b"")
        with self.assertRaisesRegex(ValueError, "node/1.sql.*is not there"):
            check_merged(self.kb, "installed")
        for digit in "123456789abcdef":
            self.put(f"node/{digit}", b"")
        self.assertFalse(check_merged(self.kb, "installed"))
        self.put("node", b"")
        with self.assertRaisesRegex(ValueError, "table node is there twice"):
            check_merged(self.kb, "installed")

    def test_chunk_parent_and_normalized_detail_owner_are_required(self) -> None:
        parent = {**chunk("parent", None), "locator_json": '{"doc_id":"rules.md","section":"Rule","paragraph":1}'}
        child = chunk("child", "parent")
        files = sqldump6.encode_tables({"chunk": [parent, child]}, {"chunk": [1, 2]})
        for name, data in files.items():
            self.put(name, data)
        self.assertFalse(check_merged(self.kb, "installed"))
        self.put("chunk", sqldump6.encode_tables({"chunk": [child]}, {"chunk": [2]})["chunk"])
        with self.assertRaisesRegex(ValueError, r"dumps/chunk\.sql:1: missing chunk endpoint"):
            check_merged(self.kb, "installed")
        self.put("chunk", b"")
        with self.assertRaisesRegex(ValueError, r"dumps/chunk_(locator|anchor)\.sql:.*missing chunk endpoint"):
            check_merged(self.kb, "installed")

    def test_config_and_tracked_text_report_location_without_the_value(self) -> None:
        config, doc, changed = self.kb / "kb.toml", self.kb / "guide.md", self.top / "release-notes.md"
        token = "ghp_" + "Ab1c" * 9
        for path in (doc, changed):
            path.write_text("# Guide\n\nAn ordinary sentence.\n", encoding="utf-8")
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "clean files")
        self.assertFalse(check_merged(self.kb, "installed"))
        for file, haystack, why in (
            (config, f'codec = "sqldump-6"\nkey = "{token}"\n', "secret"),
            (doc, f"# Guide\n\nContact {token}\n", "secret"),
            (changed, "# Release\n\nContact someone@contoso.com\n", "personal data"),
        ):
            with self.subTest(file=file.name):
                clean = file.read_text(encoding="utf-8")
                file.write_text(haystack, encoding="utf-8")
                location = "kb.toml:2" if file == config else f"{file.relative_to(self.top)}:3"
                with self.assertRaisesRegex(ValueError, f"{location}: possible {why}") as caught:
                    check_merged(self.kb, "installed")
                self.assertNotIn(token, str(caught.exception))
                self.assertNotIn("someone@contoso.com", str(caught.exception))
                file.write_text(clean, encoding="utf-8")

    def test_configured_pattern_detects_values_and_a_hostile_scan_times_out(self) -> None:
        config, doc = self.kb / "kb.toml", self.kb / "guide.md"
        stem = 'codec = "sqldump-6"\n[personal_data.patterns]\ninternal = '
        config.write_text(stem + "'staff-[0-9]{5}'\n", encoding="utf-8")
        doc.write_text("A clean sentence.\n", encoding="utf-8")
        git(self.top, "add", "-A")
        self.assertFalse(check_merged(self.kb, "installed"))
        doc.write_text("A clean sentence.\nstaff-12345\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"kb/guide\.md:2: possible personal data \(configured pattern\)$"):
            check_merged(self.kb, "installed")
        config.write_text(stem + "'(a+)+b'\n", encoding="utf-8")
        doc.write_text("a" * 64 + "!\n", encoding="utf-8")
        with patch("kagkit.adapters.codec.light_check._PATTERN_TIMEOUT", 2):
            with self.assertRaisesRegex(ValueError, "pattern scan exceeded its time limit"):
                check_merged(self.kb, "installed")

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
