"""Stdlib text extraction for education and office document formats.

Extracts deterministic Markdown from office documents, Anki packages, and
plain-text tables and subtitles. PDF support uses the optional `pypdf` package.
"""

from __future__ import annotations

import csv
import html
import importlib.util
import io
import json
import sqlite3
import struct
import tempfile
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

from gungye_wiki.domain.doc_formats import MOST_EXTRACTED_LETTERS, extension_of

_MAX_ENTRIES = 2000
_MAX_ENTRY_BYTES = 16 * 1024 * 1024
_MAX_TOTAL_BYTES = 64 * 1024 * 1024
_MAX_PDF_CONTENT = 16 * 1024 * 1024  # of all pages together, unpacked: the time to read a PDF grows with it, not with the file


class _Room:
    """The letters that one document may still give. What is produced is taken from it piece by piece, before it is joined."""

    def __init__(self) -> None:
        self.left = MOST_EXTRACTED_LETTERS

    def take(self, piece: str) -> str:
        self.left -= len(piece) + 1  # a piece without letters is a piece too
        if self.left < 0:
            raise ValueError(f"the document gives more than {MOST_EXTRACTED_LETTERS} letters of text, so it is not read")
        return piece


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr_value(elem: ET.Element, name: str) -> str:
    for key, val in elem.attrib.items():
        if key == name or _local(key) == name:
            return val
    return ""


def _numeric_suffix(name: str, prefix: str) -> int:
    stem = Path(name).stem
    tail = stem[len(prefix):] if stem.lower().startswith(prefix.lower()) else stem
    digits = "".join(ch for ch in tail if ch.isdigit())
    return int(digits) if digits else 0


def _open_safe_zip(data: bytes) -> zipfile.ZipFile:
    buf = io.BytesIO(data)
    if not zipfile.is_zipfile(buf):
        raise ValueError("document is not a valid zip archive")
    buf.seek(0)
    archive = zipfile.ZipFile(buf, "r")
    infos = archive.infolist()
    if len(infos) > _MAX_ENTRIES:
        archive.close()
        raise ValueError(f"archive has too many entries ({len(infos)})")
    total = 0
    for info in infos:
        normalized = info.filename.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            archive.close()
            raise ValueError(f"archive holds an unsafe path: {info.filename!r}")
        if info.file_size > _MAX_ENTRY_BYTES:
            archive.close()
            raise ValueError(f"archive entry is too large: {info.filename!r}")
        total += info.file_size
        if total > _MAX_TOTAL_BYTES:
            archive.close()
            raise ValueError("archive uncompressed size exceeds safety limit")
    return archive


def _read_zip_bytes(archive: zipfile.ZipFile, name: str) -> bytes:
    with archive.open(name, "r") as handle:
        raw = handle.read(_MAX_ENTRY_BYTES + 1)
    if len(raw) > _MAX_ENTRY_BYTES:
        raise ValueError(f"archive entry exceeds safety limit: {name!r}")
    return raw


_OLE_END = 0xFFFFFFFE
_OLE_FREE = 0xFFFFFFFF
_OLE_FAT = 0xFFFFFFFD
_OLE_DIFAT = 0xFFFFFFFC
_OLE_MINI_SIZE = 64
_OLE_MINI_CUTOFF = 4096


class _CompoundFile:
    """Read the sector allocations and named streams needed by an HWP 5 file."""

    def __init__(self, data: bytes) -> None:
        if len(data) < 512 or not data.startswith(bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")):
            raise ValueError("HWP is not an OLE2 compound file")
        major, byte_order, shift, mini_shift = struct.unpack_from("<4H", data, 26)
        if (major, shift) not in ((3, 9), (4, 12)) or byte_order != 0xFFFE or mini_shift != 6:
            raise ValueError("invalid OLE2 sector format")
        self.data = data
        self.sector_size = 1 << shift
        if len(data) > _MAX_TOTAL_BYTES or len(data) % self.sector_size:
            raise ValueError("invalid OLE2 sector count or file size exceeds safety limit")
        self.sector_count = len(data) // self.sector_size - 1
        self.words = self.sector_size // 4
        dir_count, fat_count, first_dir, _, cutoff, first_mini, mini_count, first_difat, difat_count = struct.unpack_from("<9I", data, 40)
        if cutoff != _OLE_MINI_CUTOFF or (major == 3 and dir_count):
            raise ValueError("invalid OLE2 directory header")
        self.fat = self._fat(fat_count, first_difat, difat_count)
        dir_limit = (_MAX_ENTRIES * 128 + self.sector_size - 1) // self.sector_size
        self.directory = self._read_sectors(first_dir, dir_limit, "directory", dir_count if major == 4 else None)
        if len(self.directory) < 128 or self.directory[66] != 5:
            raise ValueError("OLE2 root directory entry is missing")
        self.minifat_header = first_mini, mini_count
        self.minifat: tuple[int, ...] = ()
        self.mini_stream: bytes | None = None

    def _sector(self, sector: int) -> bytes:
        if sector >= self.sector_count:
            raise ValueError("OLE2 sector is outside the file")
        start = (sector + 1) * self.sector_size
        return self.data[start:start + self.sector_size]

    def _fat(self, count: int, difat: int, difat_count: int) -> tuple[int, ...]:
        if not 0 < count <= (self.sector_count + self.words - 1) // self.words:
            raise ValueError("invalid OLE2 FAT sector count")
        max_difat = (max(0, count - 109) + self.words - 2) // (self.words - 1)
        if difat_count != max_difat:
            raise ValueError("invalid OLE2 DIFAT sector count")
        sectors = list(struct.unpack_from("<109I", self.data, 76))
        seen: set[int] = set()
        for _ in range(difat_count):
            if difat in seen:
                raise ValueError("loop in OLE2 DIFAT")
            seen.add(difat)
            *entries, difat = struct.unpack(f"<{self.words}I", self._sector(difat))
            sectors.extend(entries)
        if difat != _OLE_END or any(sector != _OLE_FREE for sector in sectors[count:]):
            raise ValueError("invalid OLE2 DIFAT chain")
        sectors = sectors[:count]
        if len(set(sectors)) != count or seen.intersection(sectors):
            raise ValueError("duplicate OLE2 FAT allocation")
        raw = b"".join(self._sector(sector) for sector in sectors)
        fat = struct.unpack(f"<{len(raw) // 4}I", raw)
        if len(fat) < self.sector_count or any(fat[s] != _OLE_FAT for s in sectors) or any(fat[s] != _OLE_DIFAT for s in seen):
            raise ValueError("invalid OLE2 FAT allocation")
        return fat

    @staticmethod
    def _chain(start: int, table: tuple[int, ...], limit: int, count: int | None, label: str) -> list[int]:
        chain: list[int] = []
        seen: set[int] = set()
        while start != _OLE_END:
            if start >= len(table) or start in seen or len(chain) >= limit:
                raise ValueError(f"invalid or looped OLE2 {label} chain")
            chain.append(start)
            seen.add(start)
            start = table[start]
        if count is not None and len(chain) != count:
            raise ValueError(f"wrong length of OLE2 {label} chain")
        return chain

    def _read_sectors(self, start: int, limit: int, label: str, count: int | None = None) -> bytes:
        chain = self._chain(start, self.fat, limit, count, label)
        return b"".join(self._sector(sector) for sector in chain)

    def _read_large_stream(self, start: int, size: int, label: str) -> bytes:
        count = (size + self.sector_size - 1) // self.sector_size
        return self._read_sectors(start, count, label, count)[:size]

    def _load_mini_stream(self) -> bytes:
        start, size = struct.unpack_from("<IQ", self.directory, 116)
        first, count = self.minifat_header
        if size > _MAX_TOTAL_BYTES or count > (_MAX_TOTAL_BYTES // _OLE_MINI_SIZE + self.words - 1) // self.words:
            raise ValueError("OLE2 mini stream exceeds safety limit")
        raw = self._read_sectors(first, count, "mini FAT", count)
        self.minifat = struct.unpack(f"<{len(raw) // 4}I", raw)
        return self._read_large_stream(start, size, "root mini stream")

    def stream(self, entry: int) -> bytes:
        start, size = struct.unpack_from("<IQ", self.directory, entry * 128 + 116)
        if size > _MAX_ENTRY_BYTES:
            raise ValueError("HWP stream exceeds safety limit")
        if size == 0:
            return b""
        if size >= _OLE_MINI_CUTOFF:
            return self._read_large_stream(start, size, "FAT stream")
        if self.mini_stream is None:
            self.mini_stream = self._load_mini_stream()
        count = (size + _OLE_MINI_SIZE - 1) // _OLE_MINI_SIZE
        sectors = self._chain(start, self.minifat, count, count, "mini FAT")
        if (max(sectors) + 1) * _OLE_MINI_SIZE > len(self.mini_stream):
            raise ValueError("OLE2 mini sector is outside the stream")
        return b"".join(
            self.mini_stream[sector * _OLE_MINI_SIZE:(sector + 1) * _OLE_MINI_SIZE] for sector in sectors
        )[:size]

    def children(self, parent: int) -> dict[str, tuple[int, int]]:
        child, = struct.unpack_from("<I", self.directory, parent * 128 + 76)
        pending = [child]
        seen: set[int] = {0, parent}
        found: dict[str, tuple[int, int]] = {}
        while pending:
            entry = pending.pop()
            if entry == _OLE_FREE:
                continue
            offset = entry * 128
            if entry in seen or entry >= _MAX_ENTRIES or offset + 128 > len(self.directory):
                raise ValueError("invalid or looped OLE2 directory")
            seen.add(entry)
            length, kind, _, left, right = struct.unpack_from("<HBBII", self.directory, offset + 64)
            if kind not in (1, 2) or not 2 <= length <= 64 or length % 2 or self.directory[offset + length - 2:offset + length] != b"\0\0":
                raise ValueError("invalid OLE2 directory entry")
            name = self.directory[offset:offset + length - 2].decode("utf-16le").casefold()
            if name in found:
                raise ValueError("duplicate OLE2 directory name")
            found[name] = entry, kind
            pending.extend((left, right))
        return found


def _inflate_hwp(raw: bytes, limit: int) -> bytes:
    decoder = zlib.decompressobj(-15)
    result = decoder.decompress(raw, limit + 1)
    if len(result) > limit:
        raise ValueError("inflated HWP section exceeds safety limit")
    if not decoder.eof or decoder.unused_data:
        raise ValueError("invalid compressed HWP section")
    return result


def _hwp_paragraph(raw: memoryview) -> str:
    if len(raw) % 2:
        raise ValueError("odd size of HWP paragraph text")
    letters = bytearray()
    start = offset = 0
    while offset < len(raw):
        low, high = raw[offset], raw[offset + 1]
        if high or low >= 32:
            offset += 2
            continue
        letters.extend(raw[start:offset])
        if low == 9:
            letters.extend(b"\t\0")
        elif low in (10, 13):
            letters.extend(b"\n\0")
        elif low in (30, 31):
            letters.extend(b" \0")
        offset += 16 if 1 <= low <= 23 and low not in (10, 13) else 2
        if offset > len(raw):
            raise ValueError("truncated HWP paragraph control")
        start = offset
    letters.extend(raw[start:])
    return letters.decode("utf-16le").strip()


def _hwp_paragraphs(raw: bytes, room: _Room) -> list[str]:
    parts: list[str] = []
    view = memoryview(raw)
    offset = 0
    while offset < len(raw):
        if offset + 4 > len(raw):
            raise ValueError("truncated HWP record header")
        header, = struct.unpack_from("<I", raw, offset)
        offset += 4
        size = header >> 20
        if size == 0xFFF:
            if offset + 4 > len(raw):
                raise ValueError("truncated HWP extended record header")
            size, = struct.unpack_from("<I", raw, offset)
            offset += 4
        end = offset + size
        if end > len(raw):
            raise ValueError("truncated HWP record")
        if header & 0x3FF == 67 and (text := _hwp_paragraph(view[offset:end])):
            parts.append(room.take(text))
        offset = end
    return parts


def _extract_hwp(data: bytes) -> str:
    compound = _CompoundFile(data)
    root = compound.children(0)
    header, kind = root.get("fileheader", (0, 0))
    if kind != 2:
        raise ValueError("HWP FileHeader stream is missing")
    header_data = compound.stream(header)
    if len(header_data) < 40 or header_data[:32].rstrip(b"\0") != b"HWP Document File" or header_data[35] != 5:
        raise ValueError("invalid HWP 5 FileHeader")
    flags, = struct.unpack_from("<I", header_data, 36)
    if flags & 2:
        raise ValueError("encrypted HWP is not supported")
    if flags & 4:
        raise ValueError("distribution-protected HWP is not supported")
    body, kind = root.get("bodytext", (0, 0))
    if kind != 1:
        raise ValueError("HWP BodyText storage is missing")
    sections = [
        (int(suffix), entry) for name, (entry, kind) in compound.children(body).items()
        if kind == 2 and (suffix := name.removeprefix("section")) != name and suffix.isascii() and suffix.isdecimal()
    ]
    room, remaining = _Room(), _MAX_TOTAL_BYTES
    output: list[str] = []
    for index, entry in sorted(sections):
        raw = compound.stream(entry)
        if flags & 1:
            raw = _inflate_hwp(raw, min(remaining, _MAX_ENTRY_BYTES))
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("HWP sections exceed total safety limit")
        heading = room.take(f"## Section {index}")
        output.append("\n\n".join([heading, *_hwp_paragraphs(raw, room)]))
    return "\n\n".join(output)


def _anki_plain(text: str) -> str:
    """Strip HTML in one scan, including tags whose quoted attributes contain '>'."""
    parts: list[str] = []
    start = offset = 0
    while (offset := text.find("<", offset)) != -1:
        opening = offset
        offset += 1
        if offset == len(text) or not (text[offset].isascii() and (text[offset].isalpha() or text[offset] in "/!?")):
            continue
        parts.append(text[start:opening])
        if text.startswith("<!--", opening):
            end = text.find("-->", offset + 3)
            offset = len(text) if end < 0 else end + 3
        else:
            quote = ""
            while offset < len(text):
                ch = text[offset]
                offset += 1
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in "\"'":
                    quote = ch
                elif ch == ">":
                    break
        start = offset
    parts.append(text[start:])
    return html.unescape("".join(parts)).strip()


def _anki_names(raw: object, room: _Room) -> list[str]:
    if not isinstance(raw, str) or len(raw) > 1_048_576:
        return []
    try:
        entries = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(entries, dict):
        return []
    names = {
        room.take(text) for entry in entries.values()
        if isinstance(entry, dict) and isinstance(name := entry.get("name"), str) and (text := _anki_plain(name))
    }
    return sorted(names)


def _anki_fields(fields: str) -> Iterator[str]:
    start = 0
    while (end := fields.find("\x1f", start)) != -1:
        yield fields[start:end]
        start = end + 1
    yield fields[start:]


def _anki_authorize(action: int, table: str | None, column: str | None, database: str | None, source: str | None) -> int:
    if source is None and (
        action == sqlite3.SQLITE_SELECT
        or (action == sqlite3.SQLITE_READ and database == "main"
            and ((table == "col" and column in ("decks", "models")) or (table == "notes" and column in ("id", "flds"))))
    ):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


_ANKI_META_COLLECTIONS = {1: "collection.anki2", 2: "collection.anki21", 3: "collection.anki21b"}


def _read_varint(raw: bytes, offset: int) -> tuple[int, int]:
    value = shift = 0
    while offset < len(raw):
        byte = raw[offset]
        offset += 1
        if shift == 63 and byte > 1:
            raise ValueError("invalid Anki package metadata")
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, offset
        shift += 7
    raise ValueError("invalid Anki package metadata")


def _anki_meta_version(raw: bytes) -> int:
    if len(raw) > 4096:
        raise ValueError("invalid Anki package metadata")
    offset = 0
    version = 0
    while offset < len(raw):
        tag, offset = _read_varint(raw, offset)
        if tag > 0xFFFFFFFF:
            raise ValueError("invalid Anki package metadata")
        field_num, wire_type = tag >> 3, tag & 0x07
        if not (1 <= field_num <= 536_870_911) or 19000 <= field_num <= 19999:
            raise ValueError("invalid Anki package metadata")
        if field_num == 1 and wire_type != 0:
            raise ValueError("invalid Anki package metadata")
        if wire_type == 0:
            val, offset = _read_varint(raw, offset)
            if field_num == 1:
                version = val
        elif wire_type == 1:
            offset += 8
        elif wire_type == 2:
            length, offset = _read_varint(raw, offset)
            offset += length
        elif wire_type == 5:
            offset += 4
        else:
            raise ValueError("invalid Anki package metadata")
        if offset > len(raw):
            raise ValueError("invalid Anki package metadata")
    if version <= 0:
        raise ValueError("invalid Anki package metadata")
    if version not in _ANKI_META_COLLECTIONS:
        raise ValueError(f"unsupported Anki package metadata version: {version}")
    return version


def _anki_collection(path: Path) -> str:
    room = _Room()
    sections: list[str] = []
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA query_only = ON")
            db.set_authorizer(_anki_authorize)
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_ENTRY_BYTES)
            steps_left = 10_000

            def budget() -> int:
                nonlocal steps_left
                steps_left -= 1
                return int(steps_left <= 0)

            db.set_progress_handler(budget, 1000)
            try:
                metadata = db.execute("SELECT decks, models FROM col LIMIT 1").fetchone()
            except sqlite3.OperationalError:
                metadata = None  # Some collection schemas do not store these names in col.
            if metadata:
                for title, raw in zip(("Decks", "Models"), metadata):
                    if names := _anki_names(raw, room):
                        sections.append(room.take(f"## {title}") + "\n\n" + "\n".join(names))
            notes = [room.take("## Notes")]
            for (fields,) in db.execute("SELECT flds FROM notes ORDER BY id"):
                if not isinstance(fields, str):
                    raise ValueError("invalid Anki note fields")
                lines = [room.take(text) for field in _anki_fields(fields) if (text := _anki_plain(field))]
                if lines:
                    room.take("")  # blank line before this note
                    notes.append("\n".join(lines))
            if len(notes) > 1:
                sections.append("\n\n".join(notes))
    except sqlite3.Error as exc:
        raise ValueError(f"invalid or oversized Anki database ({exc})") from exc
    return "\n\n".join(sections)


def _inflate_anki(raw: bytes) -> bytes:
    try:
        zstd = importlib.import_module("compression.zstd")
    except ImportError as exc:
        raise ValueError("modern Anki package (collection.anki21b) requires Zstandard; re-export from Anki with 'Support older Anki versions' enabled") from exc
    decoder = zstd.ZstdDecompressor(options={zstd.DecompressionParameter.window_log_max: _MAX_ENTRY_BYTES.bit_length() - 1})
    try:
        result = decoder.decompress(raw, max_length=_MAX_ENTRY_BYTES + 1)
    except zstd.ZstdError as exc:
        raise ValueError("invalid or oversized compressed Anki collection") from exc
    if len(result) > _MAX_ENTRY_BYTES:
        raise ValueError("inflated Anki collection exceeds safety limit")
    if not decoder.eof or decoder.unused_data:
        raise ValueError("invalid compressed Anki collection")
    return result


def _extract_apkg(data: bytes) -> str:
    with _open_safe_zip(data) as archive:
        members = set(archive.namelist())
        if "meta" in members:
            version = _anki_meta_version(_read_zip_bytes(archive, "meta"))
            expected = _ANKI_META_COLLECTIONS[version]
            if expected not in members:
                raise ValueError(f"Anki package metadata (v{version}) declares {expected}, which is missing")
            name = expected
        else:
            name = next((name for name in ("collection.anki21b", "collection.anki21", "collection.anki2") if name in members), "")
            if not name:
                raise ValueError("Anki package has no collection database")
        raw = _read_zip_bytes(archive, name)
    if name == "collection.anki21b":
        raw = _inflate_anki(raw)
    path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as handle:
            path = Path(handle.name).resolve()
            handle.write(raw)
        return _anki_collection(path)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def _parse_xml(raw: bytes) -> ET.Element:
    checker = expat.ParserCreate()

    def _forbid(*_: object) -> None:
        raise ValueError("XML entity declarations are not allowed")

    checker.StartDoctypeDeclHandler = _forbid
    checker.EntityDeclHandler = _forbid
    try:
        checker.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ET.ParseError(str(exc)) from exc
    return ET.fromstring(raw)


def _strip_inline_tags(line: str) -> str:
    out: list[str] = []
    inside = False
    for ch in line:
        if ch == "<":
            inside = True
        elif ch == ">" and inside:
            inside = False
        elif not inside:
            out.append(ch)
    return "".join(out)


def _paragraphs(root: ET.Element, room: _Room, blocks: tuple[str, ...] = ("p",)) -> list[str]:
    """The text of each paragraph, in the order of the document. A paragraph inside another, as in a table, is one of its own."""
    found: list[list[str]] = []
    ahead: list[tuple[ET.Element, int | None]] = [(root, None)]
    while ahead:
        elem, at = ahead.pop()
        tag = _local(elem.tag)
        if tag in blocks:
            at = len(found)
            found.append([])
        elif tag == "t" and elem.text and at is not None:
            found[at].append(elem.text)
        ahead += [(child, at) for child in reversed(elem)]
    return [room.take(text) for parts in found if (text := "".join(parts).strip())]


def _extract_hwpx(data: bytes) -> str:
    sections: list[str] = []
    room = _Room()
    with _open_safe_zip(data) as archive:
        names = list(dict.fromkeys(
            name for name in archive.namelist()
            if name.startswith("Contents/section") and name.endswith(".xml")
        ))
        names.sort(key=lambda n: (_numeric_suffix(n, "section"), n))
        for idx, name in enumerate(names, start=1):
            if lines := _paragraphs(_parse_xml(_read_zip_bytes(archive, name)), room):
                sections.append(room.take(f"# Section {idx}") + "\n\n" + "\n\n".join(lines))
    return "\n\n".join(sections)


def _docx_paragraph_text(para: ET.Element) -> str:
    parts: list[str] = []
    for elem in para.iter():
        tag = _local(elem.tag)
        if tag == "t" and elem.text:
            parts.append(elem.text)
        elif tag == "tab":
            parts.append("\t")
        elif tag == "br":
            parts.append("\n")
    return "".join(parts).strip()


def _docx_heading_level(para: ET.Element) -> int:
    for elem in para.iter():
        if _local(elem.tag) == "pStyle":
            val = _attr_value(elem, "val")
            if val == "Title":
                return 1
            if val.startswith("Heading") and val[7:].isdigit():
                level = int(val[7:])
                return max(1, min(6, level))
    return 0


def _extract_docx(data: bytes) -> str:
    with _open_safe_zip(data) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("docx archive is missing word/document.xml")
        root = _parse_xml(_read_zip_bytes(archive, "word/document.xml"))
    body = next((elem for elem in root.iter() if _local(elem.tag) == "body"), root)
    blocks: list[str] = []
    room = _Room()
    for child in body:
        tag = _local(child.tag)
        if tag == "p":
            text = _docx_paragraph_text(child)
            if not text:
                continue
            level = _docx_heading_level(child)
            blocks.append(room.take(f"{'#' * level} {text}" if level else text))
        elif tag == "tbl":
            for row in child:
                if _local(row.tag) != "tr":
                    continue
                cells = [
                    " ".join(
                        p_text for p in cell if _local(p.tag) == "p" and (p_text := _docx_paragraph_text(p))
                    )
                    for cell in row
                    if _local(cell.tag) == "tc"
                ]
                if any(cells):
                    blocks.append(room.take(" | ".join(cells)))
    return "\n\n".join(blocks)


def _extract_pptx(data: bytes) -> str:
    blocks: list[str] = []
    room = _Room()
    with _open_safe_zip(data) as archive:
        names = set(archive.namelist())
        slides = [
            name for name in names
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        ]
        slides.sort(key=lambda n: (_numeric_suffix(n, "slide"), n))
        for name in slides:
            num = _numeric_suffix(name, "slide")
            slide_lines = _paragraphs(_parse_xml(_read_zip_bytes(archive, name)), room)
            note_name = f"ppt/notesSlides/notesSlide{num}.xml"
            note_lines: list[str] = []
            if note_name in names:
                note_lines = _paragraphs(_parse_xml(_read_zip_bytes(archive, note_name)), room)
            if slide_lines or note_lines:
                parts = [room.take(f"# Slide {num}")]
                if slide_lines:
                    parts.append("\n\n".join(slide_lines))
                if note_lines:
                    parts.append("## Notes\n\n" + "\n\n".join(note_lines))
                blocks.append("\n\n".join(parts))
    return "\n\n".join(blocks)


def _xlsx_shared_strings(archive: zipfile.ZipFile, names: set[str]) -> list[str]:
    if "xl/sharedStrings.xml" not in names:
        return []
    root = _parse_xml(_read_zip_bytes(archive, "xl/sharedStrings.xml"))
    out: list[str] = []
    for item in root:
        if _local(item.tag) == "si":
            parts = [child.text for child in item.iter() if _local(child.tag) == "t" and child.text]
            out.append("".join(parts))
    return out


def _xlsx_sheets(archive: zipfile.ZipFile, names: set[str]) -> list[tuple[str, str]]:
    if "xl/workbook.xml" not in names:
        return []
    rels: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
        rels_root = _parse_xml(_read_zip_bytes(archive, "xl/_rels/workbook.xml.rels"))
        for rel in rels_root:
            if _local(rel.tag) == "Relationship":
                rid = _attr_value(rel, "Id")
                target = _attr_value(rel, "Target").lstrip("/")
                if target and not target.startswith("xl/"):
                    target = f"xl/{target}"
                rels[rid] = target
    wb_root = _parse_xml(_read_zip_bytes(archive, "xl/workbook.xml"))
    sheets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for elem in wb_root.iter():
        if _local(elem.tag) == "sheet":
            title = _attr_value(elem, "name") or "Sheet"
            rid = _attr_value(elem, "id")
            target = rels.get(rid, "")
            if target in names and target not in seen:  # a sheet that is listed again says nothing new
                seen.add(target)
                sheets.append((title, target))
    return sheets


def _xlsx_cell_text(cell: ET.Element, shared: list[str]) -> str:
    kind = _attr_value(cell, "t")
    if kind == "inlineStr":
        return "".join(ch.text for ch in cell.iter() if _local(ch.tag) == "t" and ch.text).strip()
    val_elem = next((ch for ch in cell if _local(ch.tag) == "v"), None)
    raw = (val_elem.text or "").strip() if val_elem is not None else ""
    if kind == "s" and raw.isdigit():
        idx = int(raw)
        return shared[idx].strip() if 0 <= idx < len(shared) else ""
    if kind == "b":
        return "TRUE" if raw == "1" else "FALSE" if raw == "0" else raw
    return raw


def _extract_xlsx(data: bytes) -> str:
    sections: list[str] = []
    room = _Room()
    with _open_safe_zip(data) as archive:
        names = set(archive.namelist())
        shared = _xlsx_shared_strings(archive, names)
        for title, target in _xlsx_sheets(archive, names):
            root = _parse_xml(_read_zip_bytes(archive, target))
            rows: list[str] = []
            for elem in root.iter():
                if _local(elem.tag) == "row":
                    values = [room.take(_xlsx_cell_text(cell, shared)) for cell in elem if _local(cell.tag) == "c"]
                    if any(values):
                        rows.append(" | ".join(values))
            if rows:
                sections.append(room.take(f"# {title}") + "\n\n" + "\n".join(rows))
    return "\n\n".join(sections)


def _extract_pdf(data: bytes) -> str:
    if importlib.util.find_spec("pypdf") is None:
        raise ValueError("PDF reading requires optional package `pypdf`")
    import pypdf  # type: ignore[import-not-found]

    reader = pypdf.PdfReader(io.BytesIO(data))
    content = 0
    for page in reader.pages:
        if (stream := page.get_contents()) is not None:
            content += len(stream.get_data())
        if content > _MAX_PDF_CONTENT:
            raise ValueError(f"the pages of this PDF hold more than {_MAX_PDF_CONTENT // (1024 * 1024)} MB of content, too much to read")
    pages: list[str] = []
    room = _Room()
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(room.take(f"# Page {idx}\n\n{text}"))
    return "\n\n".join(pages)


def _normalize_csv(path: str, text: str, delimiter: str) -> str:
    cleaned = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    before = csv.field_size_limit(MOST_EXTRACTED_LETTERS)  # a long field is ordinary data
    try:
        rows = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(cleaned), delimiter=delimiter)]
    finally:
        csv.field_size_limit(before)
    rows = [row for row in rows if any(row)]
    if not rows:
        return ""
    title = Path(path).stem or path
    room = _Room()
    if len(rows) >= 2 and sum(1 for cell in rows[0] if cell) >= 2:
        headers = rows[0]
        lines = []
        for row in rows[1:]:
            pairs = [
                room.take(f"{headers[i]}: {val}" if i < len(headers) and headers[i] else val)
                for i, val in enumerate(row)
                if val
            ]
            if pairs:
                lines.append("; ".join(pairs))
        if lines:
            return f"# {title}\n\n" + "\n".join(lines)
    return f"# {title}\n\n" + "\n".join(room.take(" | ".join(row)) for row in rows)


def _normalize_subtitles(text: str) -> str:
    cleaned = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[str] = []
    for raw_block in cleaned.split("\n\n"):
        lines = [line.strip() for line in raw_block.split("\n") if line.strip()]
        if not lines:
            continue
        first = lines[0].upper()
        if first.startswith("WEBVTT") or first.startswith("NOTE") or first.startswith("STYLE"):
            continue
        ts_idx = next((idx for idx, line in enumerate(lines) if "-->" in line), -1)
        if ts_idx < 0:
            continue
        timestamp = lines[ts_idx]
        spoken = [_strip_inline_tags(line).strip() for line in lines[ts_idx + 1:]]
        spoken = [line for line in spoken if line]
        if spoken:
            blocks.append(f"# {timestamp}\n\n" + "\n".join(spoken))
    return "\n\n".join(blocks)


def _read(extract: Callable[[], str]) -> str:
    """What a parser raises for a damaged document is a ValueError here, so that one file that cannot be read is named and the rest is."""
    try:
        return extract()
    except ValueError:
        raise
    except Exception as exc:  # zipfile, zlib, expat, csv and pypdf each have errors of their own
        raise ValueError(f"the document cannot be read ({type(exc).__module__}.{type(exc).__name__})") from exc


def normalize_text_doc(path: str, text: str) -> str:
    ext = extension_of(path)
    if ext in (".srt", ".vtt"):
        return _read(lambda: _normalize_subtitles(text))
    if ext == ".csv":
        return _read(lambda: _normalize_csv(path, text, ","))
    if ext == ".tsv":
        return _read(lambda: _normalize_csv(path, text, "\t"))
    return text


_EXTRACTORS = {
    ".hwpx": _extract_hwpx, ".docx": _extract_docx, ".pptx": _extract_pptx,
    ".xlsx": _extract_xlsx, ".pdf": _extract_pdf, ".hwp": _extract_hwp, ".apkg": _extract_apkg,
}


def extract_document_text(path: str, data: bytes) -> str:
    ext = extension_of(path)
    if extract := _EXTRACTORS.get(ext):
        return _read(lambda: extract(data))
    return normalize_text_doc(path, data.decode("utf-8"))


def every_text(data: bytes) -> str:
    """The text of every XML part of a zipped document, a paragraph on a line: also what the extractors leave out
    (headers, notes, comments, text boxes, charts). For a search; the lines are no places in the document."""
    return _read(lambda: _every_text(data))


def _every_text(data: bytes) -> str:
    lines: list[str] = []
    room = _Room()
    with _open_safe_zip(data) as archive:
        for name in sorted(set(archive.namelist())):
            if not name.endswith(".xml"):
                continue
            root = _parse_xml(_read_zip_bytes(archive, name))
            if any(_local(elem.tag) in ("p", "si") for elem in root.iter()):
                lines += _paragraphs(root, room, ("p", "si"))
            else:
                lines += [room.take(elem.text) for elem in root.iter() if elem.text and elem.text.strip()]
    return "\n".join(lines)


def pages_without_text(data: bytes) -> int:
    """The pages of a PDF that give no text, a scan for one; `extract_document_text` passes over them in silence."""
    if importlib.util.find_spec("pypdf") is None:
        raise ValueError("PDF reading requires optional package `pypdf`")
    import pypdf  # type: ignore[import-not-found]

    return sum(not (page.extract_text() or "").strip() for page in pypdf.PdfReader(io.BytesIO(data)).pages)
