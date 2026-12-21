"""Pure data-driven symbol/call/import/article extractor driven by pack `extract.toml`."""

from __future__ import annotations

import re
from dataclasses import dataclass

from kagkit.domain.chunking import glob_matches
from kagkit.domain.pack_schema import ExtractorRule

_PY_KEYWORDS = frozenset(
    {
        "if",
        "elif",
        "else",
        "for",
        "while",
        "return",
        "class",
        "def",
        "with",
        "assert",
        "raise",
        "print",
        "len",
        "max",
        "min",
        "str",
        "int",
        "float",
        "bool",
        "dict",
        "list",
        "set",
        "tuple",
        "range",
        "enumerate",
        "sorted",
        "sum",
        "any",
        "all",
        "isinstance",
        "ValueError",
        "TypeError",
        "KeyError",
        "RuntimeError",
    }
)


@dataclass(frozen=True)
class ExtractedSymbol:
    node_id: str
    node_type: str
    label: str
    summary: str
    attrs: dict[str, object]
    rel_path: str
    line: int
    line_end: int
    symbol: str


@dataclass(frozen=True)
class ExtractedEdge:
    src: str
    rel: str
    dst: str


def _module_stem(rel_path: str) -> str:
    base = rel_path.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[0]


def _language_for(rel_path: str) -> str:
    ext = rel_path.rsplit(".", 1)[-1].lower() if "." in rel_path else ""
    return {
        "py": "python",
        "js": "javascript",
        "ts": "typescript",
        "go": "go",
        "rs": "rust",
        "java": "java",
        "kt": "kotlin",
    }.get(ext, ext or "text")


def _first_doc_line(lines: list[str], start_idx: int) -> str:
    """Grab docstring or comment line immediately after a def/class header."""
    for j in range(start_idx + 1, min(start_idx + 4, len(lines))):
        stripped = lines[j].strip()
        if not stripped:
            continue
        if stripped.startswith(('"""', "'''")):
            cleaned = stripped.strip("\"' ")
            if cleaned:
                return cleaned
            if j + 1 < len(lines):
                return lines[j + 1].strip().strip("\"' ")
        if stripped.startswith("#"):
            return stripped.lstrip("# ").strip()
        break
    return ""


def _symbol_block_end(lines: list[str], start_idx: int) -> int:
    """Find end line (1-indexed inclusive) of a Python-like indented symbol block."""
    base_indent = len(lines[start_idx]) - len(lines[start_idx].lstrip())
    end = start_idx + 1
    for j in range(start_idx + 1, len(lines)):
        raw = lines[j]
        if not raw.strip():
            continue
        cur_indent = len(raw) - len(raw.lstrip())
        if cur_indent <= base_indent:
            break
        end = j + 1
    return end


def extract_code_file(
    rel_path: str,
    text: str,
    rules: tuple[ExtractorRule, ...],
    *,
    namespace: str = "",
) -> tuple[ExtractedSymbol, list[ExtractedSymbol], list[tuple[str, str, str]]]:
    """Extract module node, symbol nodes, and raw (src_id, rel, target_name) tuples."""
    lines = text.replace("\r\n", "\n").split("\n")
    stem = _module_stem(rel_path)
    ns_clean = re.sub(r"[^A-Za-z0-9_.-]+", "-", namespace.strip()).strip(".-") if namespace else ""
    scoped_stem = f"{ns_clean}.{stem}" if ns_clean else stem
    mod_id = f"mod.{scoped_stem}"
    summary = ""
    if lines and lines[0].strip().startswith(('"""', "'''")):
        summary = lines[0].strip().strip("\"' ")
    module_sym = ExtractedSymbol(
        node_id=mod_id,
        node_type="module",
        label=rel_path.rsplit("/", 1)[-1],
        summary=summary or f"Module {rel_path}",
        attrs={"path": rel_path, "language": _language_for(rel_path)},
        rel_path=rel_path,
        line=1,
        line_end=max(1, len(lines)),
        symbol=stem,
    )

    symbols: list[ExtractedSymbol] = []
    raw_edges: list[tuple[str, str, str]] = []  # (src_id, rel, target_sym_or_mod)
    sym_ranges: list[tuple[str, int, int]] = []

    active_rules = [
        r
        for r in rules
        if r.source_kind == "code" and any(glob_matches(rel_path, g) for g in r.globs)
    ]

    # Pass 1: symbols (functions / classes)
    for r in active_rules:
        if r.kind != "symbol":
            continue
        pat = re.compile(r.pattern)
        for idx, line in enumerate(lines):
            m = pat.match(line)
            if not m:
                continue
            name = m.group(1)
            prefix = "fn" if r.node_type == "function" else r.node_type[:3]
            nid = f"{prefix}.{scoped_stem}.{name}"
            line_no = idx + 1
            end_no = _symbol_block_end(lines, idx)
            doc = _first_doc_line(lines, idx) or f"{r.node_type} {name} in {rel_path}"
            symbols.append(
                ExtractedSymbol(
                    node_id=nid,
                    node_type=r.node_type,
                    label=name,
                    summary=doc,
                    attrs={
                        "path": rel_path,
                        "symbol": name,
                        "language": _language_for(rel_path),
                    },
                    rel_path=rel_path,
                    line=line_no,
                    line_end=end_no,
                    symbol=name,
                )
            )
            sym_ranges.append((nid, line_no, end_no))
            raw_edges.append((mod_id, "contains", nid))

    # Pass 2: imports and calls
    for r in active_rules:
        pat = re.compile(r.pattern)
        if r.kind == "import" and r.rel:
            for line in lines:
                m = pat.match(line.strip())
                if not m:
                    continue
                target = next((g for g in m.groups() if g), "")
                if target and target != "__future__":
                    raw_edges.append((mod_id, r.rel, f"mod.{target.split('.')[0]}"))
        elif r.kind == "call" and r.rel:
            for nid, start_no, end_no in sym_ranges:
                # Skip the def header line itself.
                body_lines = lines[start_no:end_no]
                for b_line in body_lines:
                    stripped = b_line.strip()
                    if stripped.startswith("#"):
                        continue
                    for m in pat.finditer(b_line):
                        callee = m.group(1)
                        if callee not in _PY_KEYWORDS:
                            raw_edges.append((nid, r.rel, callee))

    return module_sym, symbols, raw_edges
