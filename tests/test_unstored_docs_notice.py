"""Notices for unstored documents and legacy database copies."""

import unittest
from unittest.mock import MagicMock, patch

import tests  # noqa: F401
from gungye_wiki.application.unstored_docs_uc import notice, unstored_docs
from gungye_wiki.domain.pack_schema import ChunkerRule
from gungye_wiki.domain.personal_data import Settings


class UnstoredDocs(unittest.TestCase):
    def scan(self, files: list[str], settings: Settings = Settings()) -> list[tuple[str, str, str]]:
        codec, fs, pack, reader = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        raw = dict(name="docs", kind="doc", location="docs")
        codec.look.return_value.__enter__.return_value.find.side_effect = lambda table: [raw] if table == "source" else []
        fs.resolve_path.return_value = "docs"
        pack.adapter_of.return_value = "doc"
        pack.chunkers = [ChunkerRule("sections", "doc", ("*.md",), "markdown_sections")]
        reader.list_files.return_value = files
        reader.real_path.side_effect = lambda src, path: path
        reader.show.side_effect = lambda src, rev, path: "phone 010-1234-5678" if path == "call.md" else "plain"
        self.reader = reader
        return unstored_docs(fs, codec, pack, {"doc": reader}, ".", ".", settings, ())

    def test_personal_and_allowed(self) -> None:
        self.assertEqual(self.scan(["call.md"]), [("docs", "call.md", "kr_mobile")])
        self.assertEqual(self.scan(["call.md"], Settings(allowed=frozenset({("docs", "call.md")}))), [])

    def test_closed_personal_name_never_read_or_repeated(self) -> None:
        entries = self.scan(["010-1234-5678.pem"])
        self.reader.show.assert_not_called()
        self.assertEqual(entries[0][2], "skipped_name")
        self.assertNotIn("010", str(entries))
        self.assertTrue(notice(entries).startswith("1 document(s) not stored"))

    def test_inaccessible_file(self) -> None:
        with patch("gungye_wiki.application.unstored_docs_uc.SourceAt.text", side_effect=PermissionError):
            self.assertEqual(self.scan(["closed.md"]), [])

    def test_value_is_never_printed(self) -> None:
        with patch("gungye_wiki.application.unstored_docs_uc.find_values", side_effect=lambda text, **kw: text == "plain"):
            self.assertEqual(self.scan(["x.md"]), [("docs", "x.md", "secret_value")])
