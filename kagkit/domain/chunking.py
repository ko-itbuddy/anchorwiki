"""Deterministic text/code/regulation/paper/web chunkers with stable chunk IDs."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from kagkit.domain.design_unit import parse_unit_markdown
from kagkit.domain.markdown import Heading, headings_by_line, outline_of


@dataclass(frozen=True)
class RawChunk:
    chunk_id: str
    locator: dict[str, Any]
    parent_id: str | None
    text: str


def stable_chunk_id(source: str, locator_hint: str, text: str) -> str:
    h = hashlib.sha256()
    h.update(source.encode("utf-8"))
    h.update(b"\0")
    h.update(locator_hint.encode("utf-8"))
    h.update(b"\0")
    h.update(text.strip().encode("utf-8"))
    return f"chk.{h.hexdigest()[:16]}"


def says_something(text: str) -> bool:
    """A rule, a table's separator line or bare punctuation is a paragraph to count, but nothing to find or show."""
    return any(ch.isalnum() for ch in text)


def glob_matches(rel_path: str, pattern: str) -> bool:
    """Pure-Python simple glob matcher (`*`, `?`, `**`)."""
    norm_path = rel_path.replace("\\", "/")
    norm_pat = pattern.replace("\\", "/")
    # Convert glob to regex.
    if "/" not in norm_pat:
        target = norm_path.rsplit("/", 1)[-1]
    else:
        target = norm_path
    i = 0
    out = ["^"]
    n = len(norm_pat)
    while i < n:
        ch = norm_pat[i]
        if ch == "*":
            if i + 1 < n and norm_pat[i + 1] == "*":
                out.append(".*")
                i += 2
                if i < n and norm_pat[i] == "/":
                    i += 1
            else:
                out.append("[^/]*")
                i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(ch))
            i += 1
    out.append("$")
    return re.match("".join(out), target) is not None


def chunk_markdown_sections(source: str, doc_id: str, text: str) -> list[RawChunk]:
    """Split markdown into heading-scoped paragraph chunks. Each line that is no heading and not empty stands in one."""
    return _sections(source, doc_id, text, outline_of(text).headings)


def places_by_line(source: str, doc_id: str, text: str) -> dict[tuple[str, int, str], dict[str, Any]]:
    """(section, paragraph, text) of a passage, where each line with a # counts as a heading -> where that passage stands.

    A place recorded below a comment in a block of code names that comment. It is the same passage only when the
    document has its text as often both ways.
    """
    def by_text(chunks: list[RawChunk]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {}
        for chunk in chunks:
            found.setdefault(chunk.text, []).append(chunk.locator)
        return found

    now = by_text(chunk_markdown_sections(source, doc_id, text))
    return {
        (before["section"], before["paragraph"], words): after
        for words, places in by_text(_sections(source, doc_id, text, headings_by_line(text))).items()
        if len(places) == len(now.get(words, ()))
        for before, after in zip(places, now[words], strict=True)
    }


def _sections(source: str, doc_id: str, text: str, headings_at: Mapping[int, Heading]) -> list[RawChunk]:
    lines = text.replace("\r\n", "\n").split("\n")
    heading_until = 0
    headings: list[str] = []
    chunks: list[RawChunk] = []
    para_lines: list[str] = []
    para_idx = 0

    def flush() -> None:
        nonlocal para_lines, para_idx
        body = "\n".join(para_lines).strip()
        para_lines = []
        if not body:
            return
        para_idx += 1
        sec_path = " > ".join(headings) if headings else "root"
        loc = {"doc_id": doc_id, "section": sec_path, "paragraph": para_idx}
        cid = stable_chunk_id(source, f"{doc_id}#{sec_path}:{para_idx}", body)
        chunks.append(RawChunk(chunk_id=cid, locator=loc, parent_id=None, text=body))

    for number, line in enumerate(lines, start=1):
        if heading := headings_at.get(number):
            flush()
            headings = [*headings[: heading.level - 1], heading.title]
            para_idx = 0
            heading_until = heading.last
        elif number <= heading_until:
            continue
        elif not line.strip():
            flush()
        else:
            para_lines.append(line)
    flush()
    return chunks


def chunk_list_lines(source: str, doc_id: str, text: str) -> list[RawChunk]:
    """Like `chunk_markdown_sections`, but one item of a list is one block, and a block is named by its first line.

    What stands below an item without an empty line between belongs to it, also a list of its own that is indented.
    The id of a block does not hold its line, so a new line above it leaves it as it is.
    """
    headings: list[tuple[int, str]] = []
    chunks: list[RawChunk] = []
    block: list[str] = []
    start = item_until = heading_until = 0

    def flush(before: int) -> None:
        nonlocal block
        body = "\n".join(block).strip()
        block = []
        if not body:
            return
        section = " > ".join(title for _, title in headings) or "root"
        place: dict[str, Any] = {"doc_id": doc_id, "section": section, "line": start}
        if before - 1 > start:
            place["line_end"] = before - 1
        chunks.append(RawChunk(stable_chunk_id(source, f"{doc_id}#{section}", body), place, None, body))

    outline = outline_of(text)
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").split("\n")
    for number, line in enumerate(lines, start=1):
        if heading := outline.headings.get(number):
            flush(number)
            headings = [*(h for h in headings if h[0] < heading.level), (heading.level, heading.title)]
            heading_until = heading.last
        if number <= heading_until:
            continue
        item = outline.items.get(number, 0)
        # Below plain text an indented item belongs to it, below an item each one that is not inside of it stands alone.
        alone = item > 0 and number > item_until and (item_until > 0 or not line[:1].isspace())
        if alone or not line.strip() and number not in outline.fenced:
            flush(number)
        if block or line.strip():
            if not block:
                start, item_until = number, item
            block.append(line)
    flush(len(lines) + 1)
    return chunks


_PY_DEF_RE = re.compile(r"^(def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_GENERIC_DEF_RE = re.compile(
    r"^(?:export\s+)?(?:async\s+)?(?:def|class|function|func|fn)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)


def chunk_code_symbols(source: str, rel_path: str, text: str) -> list[RawChunk]:
    """Chunk source code into top-level symbol blocks (or whole file if no symbols)."""
    lines = text.replace("\r\n", "\n").split("\n")
    starts: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        m = _PY_DEF_RE.match(line)
        if m:
            starts.append((idx, m.group(2)))
            continue
        mg = _GENERIC_DEF_RE.match(line)
        if mg:
            starts.append((idx, mg.group(1)))

    if not starts:
        body = "\n".join(lines).strip()
        if not body:
            return []
        loc = {"path": rel_path, "line": 1, "line_end": len(lines), "symbol": None}
        return [
            RawChunk(
                chunk_id=stable_chunk_id(source, f"{rel_path}:module", body),
                locator=loc,
                parent_id=None,
                text=body,
            )
        ]

    chunks: list[RawChunk] = []
    for pos, (start_line, sym) in enumerate(starts):
        end_line = (starts[pos + 1][0] - 1) if pos + 1 < len(starts) else len(lines)
        while end_line > start_line and not lines[end_line - 1].strip():
            end_line -= 1
        body = "\n".join(lines[start_line - 1 : end_line]).strip()
        if not body:
            continue
        loc = {
            "path": rel_path,
            "line": start_line,
            "line_end": end_line,
            "symbol": sym,
        }
        cid = stable_chunk_id(source, f"{rel_path}:{sym}", body)
        chunks.append(RawChunk(chunk_id=cid, locator=loc, parent_id=None, text=body))
    return chunks


_ACT_HEADER_RE = re.compile(r"^#(?!#)\s*(.+?)\s*$")
_EFFECTIVE_RE = re.compile(r"effective_from\s*[:=]\s*(\d{4}-\d{2}-\d{2})")
_VERSION_RE = re.compile(r"version\s*[:=]\s*([A-Za-z0-9._-]+)")
_ARTICLE_RE = re.compile(r"^##\s*(제\d+조(?:의\d+)?)\s*(?:\(([^)]*)\)|(.*?))?\s*$")


def chunk_law_articles(source: str, act_file: str, text: str) -> list[RawChunk]:
    """Chunk Korean regulation/law markdown into article chunks."""
    lines = text.replace("\r\n", "\n").split("\n")
    act = act_file.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    effective_from = ""
    version = "v1"
    for line in lines[:10]:
        me = _EFFECTIVE_RE.search(line)
        if me:
            effective_from = me.group(1)
        mv = _VERSION_RE.search(line)
        if mv:
            version = mv.group(1)
        mh = _ACT_HEADER_RE.match(line)
        if mh:
            act = mh.group(1).strip()

    articles: list[tuple[str, str, int, list[str]]] = []
    cur_art = ""
    cur_title = ""
    cur_start = 1
    cur_lines: list[str] = []

    def flush() -> None:
        nonlocal cur_lines
        if cur_art:
            body = "\n".join(cur_lines).strip()
            if body:
                articles.append((cur_art, cur_title, cur_start, [body]))
        cur_lines = []

    for idx, line in enumerate(lines, start=1):
        ma = _ARTICLE_RE.match(line)
        if ma:
            flush()
            cur_art = ma.group(1).strip()
            cur_title = (ma.group(2) or ma.group(3) or "").strip()
            cur_start = idx
            cur_lines = [line]
        elif cur_art:
            cur_lines.append(line)
    flush()

    chunks: list[RawChunk] = []
    for art, title, _, body_list in articles:
        body = "\n".join(body_list).strip()
        loc = {
            "act": act,
            "article": art,
            "clause": 1,
            "item": "",
            "file": act_file,
            "title": title,
            "effective_from": effective_from,
            "version": version,
        }
        cid = stable_chunk_id(source, f"{act_file}:{art}:{effective_from}:{version}", body)
        chunks.append(RawChunk(chunk_id=cid, locator=loc, parent_id=None, text=body))
    return chunks


def chunk_paper_paragraphs(source: str, paper_id: str, text: str) -> list[RawChunk]:
    """Chunk extracted paper text marked with `[[page N]]` markers into paragraphs."""
    page = 1
    para = 0
    chunks: list[RawChunk] = []
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf, para
        body = "\n".join(buf).strip()
        buf = []
        if not body:
            return
        para += 1
        loc = {"doi": paper_id, "page": page, "paragraph": para}
        cid = stable_chunk_id(source, f"{paper_id}:p{page}:para{para}", body)
        chunks.append(RawChunk(chunk_id=cid, locator=loc, parent_id=None, text=body))

    for line in text.replace("\r\n", "\n").split("\n"):
        mp = re.match(r"^\[\[page\s+(\d+)\]\]$", line.strip(), re.IGNORECASE)
        if mp:
            flush()
            page = int(mp.group(1))
            para = 0
        elif not line.strip():
            flush()
        else:
            buf.append(line)
    flush()
    return chunks


def chunk_web_sections(source: str, url: str, text: str) -> list[RawChunk]:
    """Chunk a committed web text snapshot into paragraph chunks with text fragments."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if p.strip()]
    chunks: list[RawChunk] = []
    for p in paras:
        fragment = " ".join(p.split())[:80]
        loc = {"url": url, "fragment": fragment}
        cid = stable_chunk_id(source, f"{url}#{fragment}", p)
        chunks.append(RawChunk(chunk_id=cid, locator=loc, parent_id=None, text=p))
    return chunks


def chunk_design_units(source: str, rel_path: str, text: str) -> list[RawChunk]:
    """Chunk a `.unit.md` design/Figma unit file into a single deterministic unit chunk."""
    fallback_id = rel_path.rsplit("/", 1)[-1].split(".", 1)[0]
    spec = parse_unit_markdown(text, fallback_unit_id=fallback_id)
    chunk_text = f"# {spec.title}\n{spec.body}".strip() if spec.title else spec.body.strip()
    if not chunk_text:
        return []
    loc = {
        "file": rel_path,
        "unit_id": spec.unit_id,
        "unit_kind": spec.unit_kind,
        "connector": spec.connector,
        "origin_url": spec.origin_url,
        "file_key": spec.file_key,
        "node_id": spec.node_id,
        "page_id": spec.page_id,
        "ticket_key": spec.ticket_key,
        "ticket_status": spec.ticket_status,
    }
    cid = stable_chunk_id(source, f"{rel_path}:{spec.unit_id}", chunk_text)
    return [RawChunk(chunk_id=cid, locator=loc, parent_id=None, text=chunk_text)]
