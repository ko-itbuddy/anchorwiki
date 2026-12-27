"""Stdlib text extraction for education and office document formats.

Extracts deterministic Markdown sections from open XML archives (.hwpx, .docx,
.pptx, .xlsx), plain-text tabular/subtitle formats (.csv, .tsv, .srt, .vtt),
and optionally .pdf when `pypdf` is installed. No filesystem or network I/O.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

from kagkit.domain.doc_formats import MOST_EXTRACTED_LETTERS, extension_of

_MAX_ENTRIES = 2000
_MAX_ENTRY_BYTES = 16 * 1024 * 1024
_MAX_TOTAL_BYTES = 64 * 1024 * 1024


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


_EXTRACTORS = {".hwpx": _extract_hwpx, ".docx": _extract_docx, ".pptx": _extract_pptx, ".xlsx": _extract_xlsx, ".pdf": _extract_pdf}


def extract_document_text(path: str, data: bytes) -> str:
    ext = extension_of(path)
    if extract := _EXTRACTORS.get(ext):
        return _read(lambda: extract(data))
    if ext == ".hwp":
        raise ValueError("Legacy binary .hwp is not supported directly; save as .hwpx or .pdf")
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
