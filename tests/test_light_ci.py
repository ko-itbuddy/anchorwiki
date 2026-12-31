"""The merge gate checks files without SQLite."""

import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.codec.compression import encode
from gungye_wiki.adapters.codec.light_check import STAMP, check_merged, stamp_text
from gungye_wiki.domain.model import canonical_json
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

    def test_normalized_details_require_their_composite_key_parents(self) -> None:
        signature = canonical_json({"params": [{"name": "item"}], "overloads": 1})
        rows = [
            node(A, attrs_json=canonical_json({"path": "orders.py", "symbol": "run", "signature": signature})),
            node(B, id="table.main/app/items", type="table",
                 attrs_json=canonical_json({"database": "main", "schema": "app", "indexes": "primary(id); index ix_name(name)"})),
        ]
        files = sqldump6.encode_tables({"node": rows}, {"node": [1, 2]})
        for name, data in files.items():
            self.put(name, data)
        self.assertFalse(check_merged(self.kb, "installed"))
        for parent, child in (
            ("node_function_signature", "node_function_param"),
            ("node_table_key", "node_table_key_column"),
        ):
            with self.subTest(parent=parent):
                first, _, other_parents = files[parent].partition(b"\n")
                self.assertTrue(first and other_parents)
                self.put(parent, other_parents)
                with self.assertRaisesRegex(ValueError, rf"dumps/{child}\.sql:1: missing {parent} endpoint"):
                    check_merged(self.kb, "installed")
                self.put(parent, files[parent])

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
                location = "kb.toml:2" if file == config else f"{file.relative_to(self.top).as_posix()}:3"
                try:
                    file.write_text(haystack, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, rf"^{re.escape(location)}: possible {why}") as caught:
                        check_merged(self.kb, "installed")
                finally:
                    file.write_text(clean, encoding="utf-8")
                self.assertNotIn(token, str(caught.exception))
                self.assertNotIn("someone@contoso.com", str(caught.exception))

    def test_shallow_checkout_scans_committed_external_files_without_a_resolvable_base(self) -> None:
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "base")
        base = git(self.top, "rev-parse", "HEAD")
        release = self.top / "release.md"
        release.write_text("key: " + "ghp_" + "Ab1c" * 9 + "\n", encoding="utf-8")
        git(self.top, "add", release.name)
        git(self.top, "commit", "-qm", "external file")
        clone = Path(self.enterContext(tempfile.TemporaryDirectory()))
        git(self.top, "clone", "-q", "--depth", "1", self.top.as_uri(), str(clone))
        git(clone, "remote", "remove", "origin")
        self.assertEqual(git(clone, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(git(clone, "status", "--porcelain"), "")
        for base_ref in ("", base):
            with self.subTest(base_ref=base_ref):
                with self.assertRaisesRegex(ValueError, r"^release\.md:1: possible secret"):
                    check_merged(clone / "kb", "installed", base_ref=base_ref)

    def test_gitlab_merge_checks_all_mr_commits_against_the_target(self) -> None:
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "base")
        git(self.top, "switch", "-qc", "mr")
        (self.top / "release.md").write_text("key: " + "ghp_" + "Ab1c" * 9 + "\n", encoding="utf-8")
        git(self.top, "add", "release.md")
        git(self.top, "commit", "-qm", "first MR change")
        git(self.top, "commit", "-q", "--allow-empty", "-m", "last MR change")
        git(self.top, "switch", "-q", "main")
        git(self.top, "commit", "-q", "--allow-empty", "-m", "target moved")
        target = git(self.top, "rev-parse", "HEAD")
        git(self.top, "switch", "-q", "mr")
        git(self.top, "merge", "-q", "--no-edit", target)
        self.assertEqual(git(self.top, "diff", "--name-only", "HEAD^1", "HEAD"), "")
        with self.assertRaisesRegex(ValueError, r"^release\.md:1: possible secret"):
            check_merged(self.kb, "installed", base_ref=target)

    def test_custom_patterns_scan_config_values_and_skip_the_declarations(self) -> None:
        config = self.kb / "kb.toml"
        stem = 'codec = "sqldump-6"\n'
        for declaration in (
            '[personal_data."patterns"]\ninternal = "staff-12345"\n',
            'personal_data = {patterns = {internal = "staff-12345"}}\n',
        ):
            with self.subTest(declaration=declaration):
                config.write_text(stem + declaration, encoding="utf-8")
                self.assertFalse(check_merged(self.kb, "installed"))
                config.write_text(stem + 'label = ["staff-\\u00312345"]\n' + declaration, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, r"^kb\.toml:2: possible personal data \(configured pattern\)$"):
                    check_merged(self.kb, "installed")

    def test_custom_patterns_scan_crlf_config_with_original_line_numbers(self) -> None:
        config = self.kb / "kb.toml"
        stem = b'codec = "sqldump-6"\r\n'
        declaration = b'[personal_data.patterns]\r\ninternal = "staff-12345"\r\n'
        config.write_bytes(stem + declaration)
        self.assertFalse(check_merged(self.kb, "installed"))
        config.write_bytes(stem + b'\r\nlabel = "staff-12345"\r\n' + declaration)
        with self.assertRaisesRegex(ValueError, r"^kb\.toml:3: possible personal data \(configured pattern\)$"):
            check_merged(self.kb, "installed")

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
        with patch("gungye_wiki.adapters.codec.light_check._PATTERN_TIMEOUT", 2):
            with self.assertRaisesRegex(ValueError, "pattern scan exceeded its time limit"):
                check_merged(self.kb, "installed")

    def test_compressed_sql_and_advisory_stamp(self) -> None:
        files = sqldump6.encode_tables({"node": [node(A), node(B)], "edge": [edge(A, B)]}, {"node": [1, 2], "edge": [3]})
        for name, data in files.items():
            self.put(name, data)
        self.assertFalse(check_merged(self.kb, "installed"))
        (self.kb / STAMP).write_bytes(stamp_text(self.kb, "installed").encode("ascii"))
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
