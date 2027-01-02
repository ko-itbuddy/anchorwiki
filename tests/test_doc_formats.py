"""Education and office document format extraction, safety checks, and adapter integration."""

from __future__ import annotations

import io
import os
import sqlite3
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
import zlib
from contextlib import closing
from importlib import import_module
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated test settings
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from gungye_wiki.application.cut_files import Cutting, StoredPieces, cut_files, rules_for  # noqa: E402
from gungye_wiki.adapters.doc_formats import extract_document_text, normalize_text_doc  # noqa: E402
from gungye_wiki.domain.doc_formats import EXTRA_DOC_GLOBS, is_binary_doc  # noqa: E402
from gungye_wiki.domain.model import DriftStatus, Locator, Rows, Source  # noqa: E402
from gungye_wiki.domain.personal_data import Settings  # noqa: E402


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buf.getvalue()


def _sample_hwp(flags: int = 0, *, loop: str = "", regular: bool = False, paragraph: bytes | None = None) -> bytes:
    end, free = 0xFFFFFFFE, 0xFFFFFFFF
    header = bytearray(512)
    header[:8] = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
    struct.pack_into("<HHHHH", header, 24, 62, 3, 0xFFFE, 9, 6)
    struct.pack_into("<9I", header, 40, 0, 1, 1, 0, 4096, 2, 1, end, 0)
    struct.pack_into("<109I", header, 76, 0, *([free] * 108))
    file_header = bytearray(256)
    file_header[:17] = b"HWP Document File"
    struct.pack_into("<II", file_header, 32, 0x05000000, flags)
    if paragraph is None:
        extended = struct.pack("<8H", 3, *([65] * 6), 3)
        paragraph = "첫 ".encode("utf-16le") + extended + "단락 😀\r".encode("utf-16le")
    record = struct.pack("<I", len(paragraph) << 20 | 67) + paragraph
    if regular:
        record += struct.pack("<II", 0xFFF00042, 4100) + bytes(4100)
    if flags & 1:
        compressor = zlib.compressobj(wbits=-15)
        record = compressor.compress(record) + compressor.flush()
    regular = len(record) >= 4096

    def entry(name: str, kind: int, first: int, size: int, child: int = free) -> bytes:
        result = bytearray(128)
        encoded = (name + "\0").encode("utf-16le")
        result[:len(encoded)] = encoded
        struct.pack_into("<HBBIII", result, 64, len(encoded), kind, 1, free, free, child)
        struct.pack_into("<IQ", result, 116, first, size)
        return bytes(result)

    directory = b"".join((
        entry("Root Entry", 5, 3, 512, 1),
        entry("BodyText", 1, end, 0, 3),
        entry("FileHeader", 2, 0, 256),
        entry("Section0", 2, 4, len(record)),
    ))
    directory = bytearray(directory)
    struct.pack_into("<I", directory, 128 + 72, 2)
    if loop == "directory":
        struct.pack_into("<I", directory, 128 + 72, 1)
    mini_fat = [1, 2, 3, 0 if loop == "mini FAT" else end, end, *([free] * 123)]
    body = b""
    if regular:
        body = record.ljust((len(record) + 511) // 512 * 512, b"\0")
    count = len(body) // 512
    fat = [0xFFFFFFFD, 1 if loop == "FAT" else end, end, end]
    fat += [*range(5, 4 + count), end] if count else []
    fat += [free] * (128 - len(fat))
    mini_stream = (file_header + (b"" if regular else record)).ljust(512, b"\0")
    return bytes(header) + struct.pack("<128I", *fat) + directory + struct.pack("<128I", *mini_fat) + mini_stream + body


def _anki_database(folder: Path, fields: str, *, second: bool = True) -> bytes:
    path = folder / "collection.db"
    with closing(sqlite3.connect(path)) as database, database:
        database.executescript("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT); CREATE TABLE col (decks TEXT, models TEXT);")
        database.execute("INSERT INTO notes VALUES (1, ?)", (fields,))
        if second:
            database.execute("INSERT INTO notes VALUES (2, 'Second')")
        database.execute("INSERT INTO col VALUES (?, ?)", ('{"1":{"name":"Unit &amp; Review"}}', '{"2":{"name":"Basic"}}'))
    return path.read_bytes()


def _sample_hwpx() -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
        'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">'
        "<hp:p><hp:run><hp:t>Unit 1 Vocabulary</hp:t></hp:run></hp:p>"
        "<hp:p><hp:run><hp:t>perseverance means steady effort.</hp:t></hp:run></hp:p>"
        "</hs:sec>"
    ).encode("utf-8")
    return _zip_bytes({"Contents/section0.xml": xml})


def _sample_docx(body_note: str = "Review chapter 3.") -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Grammar Guide</w:t></w:r></w:p>'
        f"<w:p><w:r><w:t>{body_note}</w:t></w:r></w:p>"
        "<w:tbl><w:tr>"
        "<w:tc><w:p><w:r><w:t>Tense</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Example</w:t></w:r></w:p></w:tc>"
        "</w:tr><w:tr>"
        "<w:tc><w:p><w:r><w:t>Past</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>She studied.</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
        "</w:body></w:document>"
    ).encode("utf-8")
    return _zip_bytes({"word/document.xml": xml})


def _sample_pptx() -> bytes:
    slide = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:cSld><p:spTree><p:sp><p:txBody>"
        "<a:p><a:r><a:t>Listening Practice</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    ).encode("utf-8")
    notes = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:cSld><p:spTree><p:sp><p:txBody>"
        "<a:p><a:r><a:t>Play audio twice.</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:notes>"
    ).encode("utf-8")
    return _zip_bytes({"ppt/slides/slide1.xml": slide, "ppt/notesSlides/notesSlide1.xml": notes})


def _sample_xlsx() -> bytes:
    wb = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Vocab" sheetId="1" r:id="rId1"/>'
        '<sheet name="Schedule" sheetId="2" r:id="rId2"/></sheets></workbook>'
    ).encode("utf-8")
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Target="/xl/worksheets/sheet2.xml"/></Relationships>'
    ).encode("utf-8")
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>Word</t></si><si><t>Meaning</t></si><si><t>vivid</t></si></sst>"
    ).encode("utf-8")
    sheet1 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
        '<row r="2"><c t="s"><v>2</v></c><c t="inlineStr"><is><t>bright and clear</t></is></c></row>'
        "</sheetData></worksheet>"
    ).encode("utf-8")
    sheet2 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c t="inlineStr"><is><t>Week</t></is></c><c><v>1</v></c></row>'
        "</sheetData></worksheet>"
    ).encode("utf-8")
    return _zip_bytes({
        "xl/workbook.xml": wb,
        "xl/_rels/workbook.xml.rels": rels,
        "xl/sharedStrings.xml": shared,
        "xl/worksheets/sheet1.xml": sheet1,
        "xl/worksheets/sheet2.xml": sheet2,
    })


class TestDocFormats(unittest.TestCase):
    def test_hwp_reads_mini_and_regular_sectors_and_raw_deflate(self) -> None:
        self.assertIn("*.hwp", EXTRA_DOC_GLOBS)
        for data in (_sample_hwp(), _sample_hwp(1), _sample_hwp(regular=True)):
            with self.subTest(size=len(data)):
                self.assertEqual(extract_document_text("lesson.hwp", data), "## Section 0\n\n첫 단락 😀")

    def test_hwp_preserves_line_breaks_spaces_and_tab(self) -> None:
        tab = "\t" + "x" * 6 + "\t"  # A tab's extended control occupies eight UTF-16 units.
        raw = f"신청\x0a기한\x0d연장\x1e가능\x1f여부{tab}확인".encode("utf-16le")
        self.assertEqual(extract_document_text("lesson.hwp", _sample_hwp(paragraph=raw)), "## Section 0\n\n신청\n기한\n연장 가능 여부\t확인")

    def test_hwp_rejects_protection_and_malformed_chains(self) -> None:
        for data, error in (
            (_sample_hwp(2), "encrypted"),
            (_sample_hwp(4), "distribution"),
            (_sample_hwp(loop="FAT"), "looped OLE2 directory chain"),
            (_sample_hwp(loop="mini FAT"), "mini FAT"),
            (_sample_hwp(loop="directory"), "directory"),
            (_sample_hwp()[:-1], "sector"),
            (b"truncated", "OLE2"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                extract_document_text("bad.hwp", data)
        with mock.patch("gungye_wiki.adapters.doc_formats._MAX_ENTRY_BYTES", 256):
            inflater_bomb = _sample_hwp(1, regular=True)
            with self.assertRaisesRegex(ValueError, "limit"):
                extract_document_text("bomb.hwp", inflater_bomb)

    def test_apkg_prefers_anki21_and_reads_fields_in_note_order(self) -> None:
        self.assertTrue(is_binary_doc("lesson.apkg"))
        self.assertIn("*.apkg", EXTRA_DOC_GLOBS)
        with tempfile.TemporaryDirectory() as tmp:
            database = _anki_database(Path(tmp), '<b title="a > b">First &amp; foremost</b>\x1fSecond field')
        for member in ("collection.anki21", "collection.anki2"):
            entries = {member: database}
            if member == "collection.anki21":
                entries["collection.anki2"] = b"legacy placeholder"
            output = extract_document_text("deck.apkg", _zip_bytes(entries))
            self.assertEqual(output, "## Decks\n\nUnit & Review\n\n## Models\n\nBasic\n\n## Notes\n\nFirst & foremost\nSecond field\n\nSecond")

    def test_apkg_modern_collection_takes_precedence_over_legacy_members(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dummy = _anki_database(Path(tmp), "최신 버전의 Anki로 업데이트해 주세요.", second=False)
        with tempfile.TemporaryDirectory() as tmp:
            real = _anki_database(Path(tmp), "Note from the modern collection", second=False)
        entries = {"meta": b"\x08\x03", "collection.anki21b": b"", "collection.anki21": b"unused", "collection.anki2": dummy}
        with mock.patch("gungye_wiki.adapters.doc_formats.importlib.import_module", side_effect=ImportError):
            with self.assertRaisesRegex(ValueError, "requires Zstandard; re-export"):
                extract_document_text("deck.apkg", _zip_bytes(entries))
        try:
            zstd = import_module("compression.zstd")
        except ImportError:
            return
        entries["collection.anki21b"] = zstd.compress(real)
        output = extract_document_text("deck.apkg", _zip_bytes(entries))
        self.assertIn("Note from the modern collection", output)
        self.assertNotIn("업데이트", output)

    def test_apkg_rejects_oversized_inflated_modern_collection(self) -> None:
        try:
            zstd = import_module("compression.zstd")
        except ImportError:
            self.skipTest("stdlib Zstandard is unavailable")
        entry = zstd.compress(b"x" * 16385, options={zstd.CompressionParameter.window_log: 12})
        with mock.patch("gungye_wiki.adapters.doc_formats._MAX_ENTRY_BYTES", 16384):
            with self.assertRaisesRegex(ValueError, "exceeds safety limit"):
                extract_document_text("deck.apkg", _zip_bytes({"collection.anki21b": entry}))

    def test_apkg_checks_meta_version_and_accepts_legacy_note_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            korean_stub = _anki_database(Path(tmp), "최신 버전의 Anki로 업데이트해 주세요.", second=False)
        with tempfile.TemporaryDirectory() as tmp:
            english_note = _anki_database(Path(tmp), "Please update to the latest Anki version to import this deck.", second=False)
        with self.assertRaisesRegex(ValueError, "collection.anki21b"):
            extract_document_text("deck.apkg", _zip_bytes({"meta": b"\x08\x03", "collection.anki2": korean_stub}))
        with self.assertRaisesRegex(ValueError, "collection.anki21"):
            extract_document_text("deck.apkg", _zip_bytes({"meta": b"\x08\x02", "collection.anki2": korean_stub}))
        self.assertIn("Please update to the latest Anki version", extract_document_text("v2.apkg", _zip_bytes({
            "meta": b"\x08\x02", "collection.anki21": english_note,
        })))
        with self.assertRaisesRegex(ValueError, "unsupported Anki package metadata version: 4"):
            extract_document_text("v4.apkg", _zip_bytes({"meta": b"\x08\x04", "collection.anki21b": b"ignored"}))
        for bad_meta in (b"\xff", b"\x08\x00", b"\x08\x80", b"\x08" + b"\x83" + b"\x80" * 8 + b"\x02", b"\x0a\x01\x03"):
            with self.subTest(bad_meta=bad_meta), self.assertRaisesRegex(ValueError, "invalid Anki package metadata"):
                extract_document_text("deck.apkg", _zip_bytes({"meta": bad_meta, "collection.anki21b": b"ignored"}))
        for entries in ({"collection.anki2": english_note}, {"meta": b"\x08\x01", "collection.anki2": english_note}):
            with self.subTest(has_meta="meta" in entries):
                self.assertIn("Please update to the latest Anki version", extract_document_text("legacy.apkg", _zip_bytes(entries)))

    def test_apkg_rejects_missing_bad_and_oversized_databases(self) -> None:
        for entries, error in (
            ({"media": b"{}"}, "collection"),
            ({"collection.anki2": b"bad database"}, "Anki database"),
            ({"collection.anki21": b"x" * 16385}, "too large"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                with mock.patch("gungye_wiki.adapters.doc_formats._MAX_ENTRY_BYTES", 16384):
                    extract_document_text("bad.apkg", _zip_bytes(entries))

    def test_apkg_never_reads_through_a_view_and_cleans_up_its_temporary_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "collection.db"
            with closing(sqlite3.connect(path)) as database:
                database.executescript("CREATE TABLE other (id INTEGER, flds TEXT); CREATE VIEW notes AS SELECT id, flds FROM other;")
            package = _zip_bytes({"collection.anki2": path.read_bytes()})
            with mock.patch("gungye_wiki.adapters.doc_formats.tempfile.tempdir", tmp):
                with self.assertRaisesRegex(ValueError, "Anki database"):
                    extract_document_text("view.apkg", package)
            self.assertEqual(list(folder.iterdir()), [path])

    def test_extracts_hwpx_docx_pptx_xlsx_and_text_formats(self) -> None:
        hwpx = extract_document_text("lesson.hwpx", _sample_hwpx())
        self.assertIn("# Section 1", hwpx)
        self.assertIn("Unit 1 Vocabulary", hwpx)
        self.assertIn("perseverance means steady effort.", hwpx)

        docx = extract_document_text("grammar.docx", _sample_docx())
        self.assertIn("# Grammar Guide", docx)
        self.assertIn("Review chapter 3.", docx)
        self.assertIn("Past | She studied.", docx)

        pptx = extract_document_text("deck.pptx", _sample_pptx())
        self.assertIn("# Slide 1", pptx)
        self.assertIn("Listening Practice", pptx)
        self.assertIn("## Notes", pptx)
        self.assertIn("Play audio twice.", pptx)

        xlsx = extract_document_text("words.xlsx", _sample_xlsx())
        self.assertIn("# Vocab", xlsx)
        self.assertIn("vivid | bright and clear", xlsx)
        self.assertIn("# Schedule", xlsx)
        self.assertIn("Week | 1", xlsx)

        csv_text = normalize_text_doc("vocab.csv", "\ufeffword,meaning\nconcise,brief and clear\n")
        self.assertIn("# vocab", csv_text)
        self.assertIn("word: concise; meaning: brief and clear", csv_text)

        tsv_text = normalize_text_doc("vocab.tsv", "word\tpos\ncandid\tadj\n")
        self.assertIn("word: candid; pos: adj", tsv_text)

        srt = normalize_text_doc("track.srt", "1\n00:00:01,000 --> 00:00:03,500\n<i>Hello</i> class.\n")
        self.assertIn("# 00:00:01,000 --> 00:00:03,500", srt)
        self.assertIn("Hello class.", srt)
        self.assertNotIn("<i>", srt)

        vtt = normalize_text_doc("track.vtt", "WEBVTT\n\nNOTE ignore\n\n00:01.000 --> 00:02.000\n<v Teacher>Welcome!</v>\n")
        self.assertNotIn("WEBVTT", vtt)
        self.assertNotIn("ignore", vtt)
        self.assertIn("# 00:01.000 --> 00:02.000", vtt)
        self.assertIn("Welcome!", vtt)

    def test_security_and_optional_pdf_guards(self) -> None:
        zip_slip = _zip_bytes({"../evil.xml": b"<x/>"})
        with self.assertRaises(ValueError):
            extract_document_text("bad.docx", zip_slip)

        xxe = _zip_bytes({"word/document.xml": b'<!DOCTYPE foo [<!ENTITY x "y">]><w:document/>'})
        with self.assertRaises(ValueError):
            extract_document_text("xxe.docx", xxe)

        xxe_utf16 = _zip_bytes({
            "word/document.xml": (
                '<?xml version="1.0" encoding="UTF-16"?>'
                '<!DOCTYPE foo [<!ENTITY b "boom">]><w:document>&b;</w:document>'
            ).encode("utf-16"),
        })
        with self.assertRaises(ValueError):
            extract_document_text("xxe-utf16.docx", xxe_utf16)

        big_info = zipfile.ZipInfo("word/document.xml")
        big_info.file_size = 20 * 1024 * 1024
        with mock.patch("gungye_wiki.adapters.doc_formats._open_safe_zip") as open_mock:
            archive = mock.MagicMock()
            archive.__enter__.return_value = archive
            archive.namelist.return_value = ["word/document.xml"]
            archive.open.return_value.__enter__.return_value.read.return_value = b"a" * (16 * 1024 * 1024 + 1)
            open_mock.return_value = archive
            with self.assertRaises(ValueError):
                extract_document_text("bomb.docx", b"pk")

        with self.assertRaises(ValueError):
            extract_document_text("old.hwp", b"\x00\x01")

        with mock.patch("importlib.util.find_spec", return_value=None):
            with self.assertRaisesRegex(ValueError, "pypdf"):
                extract_document_text("handout.pdf", b"%PDF-1.4")

        fake_page = mock.Mock(extract_text=mock.Mock(return_value="Page one text"), get_contents=mock.Mock(return_value=None))
        fake_pypdf = types.SimpleNamespace(PdfReader=lambda _buf: types.SimpleNamespace(pages=[fake_page]))
        with mock.patch("importlib.util.find_spec", return_value=object()), mock.patch.dict(sys.modules, {"pypdf": fake_pypdf}):
            pdf_text = extract_document_text("handout.pdf", b"%PDF-1.4")
        self.assertIn("# Page 1", pdf_text)
        self.assertIn("Page one text", pdf_text)

    def test_a_pdf_whose_pages_hold_too_much_is_refused_before_a_page_is_read(self) -> None:
        content = mock.Mock(get_data=mock.Mock(return_value=b"x" * (6 * 1024 * 1024)))
        page = mock.Mock(get_contents=mock.Mock(return_value=content), extract_text=mock.Mock(return_value="text"))
        fake_pypdf = types.SimpleNamespace(PdfReader=lambda _buf: types.SimpleNamespace(pages=[page] * 3))
        with mock.patch("importlib.util.find_spec", return_value=object()), mock.patch.dict(sys.modules, {"pypdf": fake_pypdf}):
            with self.assertRaisesRegex(ValueError, "16 MB"):
                extract_document_text("heavy.pdf", b"%PDF-1.4")
        page.extract_text.assert_not_called()

    def test_doc_adapter_anchor_read_and_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            docx_path = folder / "grammar.docx"
            docx_path.write_bytes(_sample_docx("Review chapter 3."))
            src = Source(name="docs", kind="doc", location=str(folder))
            adapter = DocEvidenceAdapter(vcs=NoneVersionControl())  # type: ignore[arg-type]
            loc = Locator(kind="doc", data={"doc_id": "grammar.docx", "section": "Grammar Guide", "paragraph": 1})
            gye = adapter.anchor(src, loc)
            self.assertIn("Review chapter 3.", adapter.read(src, loc, gye))
            self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.SAME)

            docx_path.write_bytes(_sample_docx("Review chapter 4."))
            self.assertNotEqual(adapter.is_current(src, loc, gye).status, DriftStatus.SAME)

    def test_cut_files_ingests_folder_and_git_repo_and_keeps_lfs_pointer(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "policy-docs"))
        rules = rules_for(pack, "doc")
        stored = StoredPieces(Rows(), Settings(), frozenset())

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "materials"
            repo.mkdir()
            (repo / "lesson.hwpx").write_bytes(_sample_hwpx())
            (repo / "legacy.hwp").write_bytes(_sample_hwp())
            (repo / "cards.apkg").write_bytes(_zip_bytes({"collection.anki2": _anki_database(Path(tmp), "Anki note")}))
            (repo / "grammar.docx").write_bytes(_sample_docx())
            (repo / "deck.pptx").write_bytes(_sample_pptx())
            (repo / "words.xlsx").write_bytes(_sample_xlsx())
            (repo / "track.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nListen carefully.\n", encoding="utf-8")
            (repo / "vocab.csv").write_text("word,meaning\nkeen,eager\n", encoding="utf-8")
            (repo / "handout.pdf").write_text(
                "version https://git-lfs.github.com/spec/v1\noid sha256:0123456789abcdef\nsize 123\n",
                encoding="utf-8",
            )

            folder_src = Source(name="folder", kind="doc", location=str(repo))
            folder_cut = Cutting()
            cut_files(folder_cut, stored, folder_src, "doc", rules, NoneVersionControl(), {})
            folder_text = "\n".join(f"{piece['locator_json']} {piece['text']}" for piece in folder_cut.pieces)
            for needle in ("Unit 1 Vocabulary", "Grammar Guide", "Listening Practice", "bright and clear", "Listen carefully.", "word: keen"):
                self.assertIn(needle, folder_text)
            self.assertFalse(any("handout.pdf" in file for _, file in folder_cut.unread))

            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            for cmd in (["git", "init"], ["git", "add", "."], ["git", "commit", "-m", "init"]):
                subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True)
            git_src = Source(name="repo", kind="doc", location=str(repo))
            for vcs, src in ((NoneVersionControl(), folder_src), (GitVersionControl(), git_src)):
                revision = vcs.head(src)
                self.assertIn("첫 단락", vcs.show_doc(src, revision, "legacy.hwp"))
                self.assertIn("Anki note", vcs.show_doc(src, revision, "cards.apkg"))
            git_cut = Cutting()
            cut_files(git_cut, stored, git_src, "doc", rules, GitVersionControl(), {})
            git_text = "\n".join(f"{piece['locator_json']} {piece['text']}" for piece in git_cut.pieces)
            for needle in ("Unit 1 Vocabulary", "Grammar Guide", "Listening Practice", "bright and clear", "Listen carefully.", "word: keen"):
                self.assertIn(needle, git_text)
    def test_a_damaged_document_is_one_that_cannot_be_read(self) -> None:
        broken = {
            "a.docx": _zip_bytes({"word/document.xml": b"<a><"}),
            "a.xlsx": b"PK\x05\x06" + b"\x00" * 4,
        }
        for name, data in broken.items():
            with self.subTest(name), self.assertRaises(ValueError):
                extract_document_text(name, data)
        self.assertIn("x" * 200_000, normalize_text_doc("a.csv", "a,b\n" + "x" * 200_000 + ",1\n"))

    def test_a_document_gives_a_bounded_text_and_says_each_part_once(self) -> None:
        with mock.patch("gungye_wiki.adapters.doc_formats.MOST_EXTRACTED_LETTERS", 1_000):
            with self.assertRaisesRegex(ValueError, "letters of text"):
                normalize_text_doc("a.csv", "H" * 100 + ",K\n" + "x,\n" * 20)
            with self.assertRaisesRegex(ValueError, "letters of text"):
                extract_document_text("a.hwpx", _zip_bytes({"Contents/section0.xml": b"<s>" + b"<p><t>abcdefgh</t></p>" * 200 + b"</s>"}))
        table = b"<s><p><t>before</t><tbl><tc><p><t>cell</t></p></tc></tbl></p></s>"
        self.assertEqual(extract_document_text("a.hwpx", _zip_bytes({"Contents/section0.xml": table})), "# Section 1\n\nbefore\n\ncell")
        sheets = b'<workbook><sheets><sheet name="s" id="r1"/><sheet name="t" id="r1"/></sheets></workbook>'
        rels = b'<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>'
        sheet = b"<worksheet><sheetData><row><c><v>7</v></c></row></sheetData></worksheet>"
        book = {"xl/workbook.xml": sheets, "xl/_rels/workbook.xml.rels": rels, "xl/worksheets/sheet1.xml": sheet}
        self.assertEqual(extract_document_text("a.xlsx", _zip_bytes(book)), "# s\n\n7")


if __name__ == "__main__":
    unittest.main()
