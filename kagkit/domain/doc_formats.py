"""Pure stdlib text extraction for education and office document formats.

Extracts deterministic Markdown sections from open XML archives (.hwpx, .docx,
.pptx, .xlsx), plain-text tabular/subtitle formats (.csv, .tsv, .srt, .vtt),
and optionally .pdf when `pypdf` is installed. No filesystem or network I/O.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

BINARY_DOC_EXTENSIONS = frozenset({".hwpx", ".docx", ".pptx", ".xlsx", ".pdf", ".hwp"})
TEXT_DOC_EXTENSIONS = frozenset({".srt", ".vtt", ".csv", ".tsv"})
EXTRA_DOC_EXTENSIONS = BINARY_DOC_EXTENSIONS | TEXT_DOC_EXTENSIONS
EXTRA_DOC_GLOBS = ("*.hwpx", "*.docx", "*.pptx", "*.xlsx", "*.csv", "*.tsv", "*.srt", "*.vtt", "*.pdf")

_MAX_ENTRIES = 2000
_MAX_ENTRY_BYTES = 16 * 1024 * 1024
_MAX_TOTAL_BYTES = 64 * 1024 * 1024


def extension_of(path: str) -> str:
    return Path(path).suffix.lower()


def is_binary_doc(path: str) -> bool:
    return extension_of(path) in BINARY_DOC_EXTENSIONS


def is_extra_doc(path: str) -> bool:
    return extension_of(path) in EXTRA_DOC_EXTENSIONS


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
    head = raw.upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise ValueError("XML entity declarations are not allowed")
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


def _extract_hwpx(data: bytes) -> str:
    sections: list[str] = []
    with _open_safe_zip(data) as archive:
        names = [
            name for name in archive.namelist()
            if name.startswith("Contents/section") and name.endswith(".xml")
        ]
        names.sort(key=lambda n: (_numeric_suffix(n, "section"), n))
        for idx, name in enumerate(names, start=1):
            root = _parse_xml(_read_zip_bytes(archive, name))
            lines: list[str] = []
            for elem in root.iter():
                if _local(elem.tag) == "p":
                    parts = [
                        child.text for child in elem.iter()
                        if _local(child.tag) == "t" and child.text
                    ]
                    text = "".join(parts).strip()
                    if text:
                        lines.append(text)
            if lines:
                sections.append(f"# Section {idx}\n\n" + "\n\n".join(lines))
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
    for child in body:
        tag = _local(child.tag)
        if tag == "p":
            text = _docx_paragraph_text(child)
            if not text:
                continue
            level = _docx_heading_level(child)
            blocks.append(f"{'#' * level} {text}" if level else text)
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
                    blocks.append(" | ".join(cells))
    return "\n\n".join(blocks)


def _drawing_paragraphs(root: ET.Element) -> list[str]:
    lines: list[str] = []
    for elem in root.iter():
        if _local(elem.tag) == "p":
            parts = [child.text for child in elem.iter() if _local(child.tag) == "t" and child.text]
            text = "".join(parts).strip()
            if text:
                lines.append(text)
    return lines


def _extract_pptx(data: bytes) -> str:
    blocks: list[str] = []
    with _open_safe_zip(data) as archive:
        names = set(archive.namelist())
        slides = [
            name for name in names
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        ]
        slides.sort(key=lambda n: (_numeric_suffix(n, "slide"), n))
        for name in slides:
            num = _numeric_suffix(name, "slide")
            slide_lines = _drawing_paragraphs(_parse_xml(_read_zip_bytes(archive, name)))
            note_name = f"ppt/notesSlides/notesSlide{num}.xml"
            note_lines: list[str] = []
            if note_name in names:
                note_lines = _drawing_paragraphs(_parse_xml(_read_zip_bytes(archive, note_name)))
            if slide_lines or note_lines:
                parts = [f"# Slide {num}"]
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
    for elem in wb_root.iter():
        if _local(elem.tag) == "sheet":
            title = _attr_value(elem, "name") or "Sheet"
            rid = _attr_value(elem, "id")
            target = rels.get(rid, "")
            if target in names:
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
    with _open_safe_zip(data) as archive:
        names = set(archive.namelist())
        shared = _xlsx_shared_strings(archive, names)
        for title, target in _xlsx_sheets(archive, names):
            root = _parse_xml(_read_zip_bytes(archive, target))
            rows: list[str] = []
            for elem in root.iter():
                if _local(elem.tag) == "row":
                    values = [_xlsx_cell_text(cell, shared) for cell in elem if _local(cell.tag) == "c"]
                    if any(values):
                        rows.append(" | ".join(values))
            if rows:
                sections.append(f"# {title}\n\n" + "\n".join(rows))
    return "\n\n".join(sections)


def _extract_pdf(data: bytes) -> str:
    if importlib.util.find_spec("pypdf") is None:
        raise ValueError("PDF reading requires optional package `pypdf`")
    import pypdf  # type: ignore[import-not-found]

    reader = pypdf.PdfReader(io.BytesIO(data))
    pages: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"# Page {idx}\n\n{text}")
    return "\n\n".join(pages)


def _normalize_csv(path: str, text: str, delimiter: str) -> str:
    cleaned = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    rows = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(cleaned), delimiter=delimiter)]
    rows = [row for row in rows if any(row)]
    if not rows:
        return ""
    title = Path(path).stem or path
    if len(rows) >= 2 and sum(1 for cell in rows[0] if cell) >= 2:
        headers = rows[0]
        lines = []
        for row in rows[1:]:
            pairs = [
                f"{headers[i]}: {val}" if i < len(headers) and headers[i] else val
                for i, val in enumerate(row)
                if val
            ]
            if pairs:
                lines.append("; ".join(pairs))
        if lines:
            return f"# {title}\n\n" + "\n".join(lines)
    return f"# {title}\n\n" + "\n".join(" | ".join(row) for row in rows)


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


def normalize_text_doc(path: str, text: str) -> str:
    ext = extension_of(path)
    if ext in (".srt", ".vtt"):
        return _normalize_subtitles(text)
    if ext == ".csv":
        return _normalize_csv(path, text, ",")
    if ext == ".tsv":
        return _normalize_csv(path, text, "\t")
    return text


def extract_document_text(path: str, data: bytes) -> str:
    ext = extension_of(path)
    if ext == ".hwpx":
        return _extract_hwpx(data)
    if ext == ".docx":
        return _extract_docx(data)
    if ext == ".pptx":
        return _extract_pptx(data)
    if ext == ".xlsx":
        return _extract_xlsx(data)
    if ext == ".pdf":
        return _extract_pdf(data)
    if ext == ".hwp":
        raise ValueError("Legacy binary .hwp is not supported directly; save as .hwpx or .pdf")
    return normalize_text_doc(path, data.decode("utf-8"))
