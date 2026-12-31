"""Pure mapping from analyzer facts to node and edge candidates (current id form)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.code_facts import FileFacts, SymbolFact
from gungye_wiki.domain.definition_text import plain_summary, with_comment
from gungye_wiki.domain.model import canonical_json
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.domain.qualified_name import around
from gungye_wiki.domain.row_hash import SIGNATURE
from gungye_wiki.domain.signatures import one_per_name, stores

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


@dataclass(frozen=True)
class Candidate:
    row: dict[str, Any]
    locator: dict[str, Any]
    source_path: str


@dataclass(frozen=True)
class CodeCandidates:
    nodes: list[Candidate]
    edges: list[Candidate]
    unresolved: int  # calls and imports whose target could not be confirmed
    redefined: int  # names defined again; the first definition is used
    unparsed: list[str]


def rule_relation(pack: Pack, path: str, kind: str) -> str:
    """The relation the pack wants for `call` or `import` references of `path` ("" = none)."""
    return next(
        (
            r.rel
            for r in pack.extractors
            if r.source_kind == "code" and r.kind == kind and r.rel and any(path_matches(path, g) for g in r.globs)
        ),
        "",
    )


def code_candidates(source: str, files: list[FileFacts], pack: Pack) -> CodeCandidates:
    """Node and edge rows for one source. References with no confirmed target make no edge."""
    nodes: list[Candidate] = []
    edges: dict[tuple[str, str, str], Candidate] = {}
    ids: dict[tuple[str, str], str] = {}  # (path, qualified name) -> node id; "" is the module
    kinds: dict[tuple[str, str], str] = {}
    parsed = [f for f in files if not f.error]
    redefined = unresolved = 0

    def node(node_id: str, node_type: str, label: str, summary: str, attrs: dict[str, object], locator: dict[str, Any]) -> None:
        row = {
            "id": node_id,
            "type": node_type,
            "label": label,
            "summary": summary,
            "attrs_json": canonical_json(attrs),
            "origin": "extract",
            "confidence": "heuristic",
        }
        nodes.append(Candidate(row, locator, locator["path"]))

    def edge(src: str, rel: str, dst: str, locator: dict[str, Any]) -> None:
        if src != dst and rel in pack.rels:
            row = {"src": src, "rel": rel, "dst": dst, "origin": "extract", "confidence": "heuristic"}
            edges.setdefault((src, rel, dst), Candidate(row, locator, locator["path"]))

    for facts in parsed:
        path = facts.path
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        language = _language_for(path)
        module_id = new_id("module", source, path)
        ids[(path, "")] = module_id
        if "module" in pack.node_types:
            node(
                module_id,
                "module",
                path.rsplit("/", 1)[-1],
                with_comment(f"Module {path}", facts.doc),
                {"path": path, "language": language},
                {"path": path, "line": 1, "line_end": max(1, facts.line_count), "symbol": stem},
            )
        symbols: list[SymbolFact] = []
        chosen = one_per_name(facts.symbols)
        redefined += len(facts.symbols) - len(chosen)
        for symbol in chosen:
            if symbol.kind not in pack.node_types:
                continue
            symbols.append(symbol)
            node_id = new_id(symbol.kind, source, path, symbol.qualname)
            ids.setdefault((path, symbol.qualname), node_id)
            kinds.setdefault((path, symbol.qualname), symbol.kind)
            node(
                node_id,
                symbol.kind,
                symbol.qualname,
                with_comment(plain_summary(symbol.kind, symbol.qualname, path), symbol.doc),
                {"path": path, "symbol": symbol.qualname, "language": language,
                 **({SIGNATURE: symbol.signature} if symbol.signature and symbol.kind == "function" and stores(pack) else {})},
                {"path": path, "line": symbol.line, "line_end": symbol.line_end, "symbol": symbol.qualname},
            )
        contains = pack.rels.get("contains")
        for symbol in symbols:
            parent = around(symbol.qualname)
            owner = module_id
            if parent and contains and kinds.get((path, parent)) in contains.src:
                owner = ids[(path, parent)]
            header = {
                "path": path,
                "line": symbol.line,
                "line_end": max(symbol.line, symbol.signature_end),
                "symbol": symbol.qualname,
            }
            edge(owner, "contains", new_id(symbol.kind, source, path, symbol.qualname), header)

    for facts in parsed:
        path = facts.path
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        relations = {"calls": rule_relation(pack, path, "call"), "imports": rule_relation(pack, path, "import")}
        for ref in facts.refs:
            rel = relations.get(ref.rel, "")
            if not rel:
                continue
            if ref.target is None:
                unresolved += 1
                continue
            src_id = ids.get((path, ref.from_qualname))
            if ref.rel == "imports":
                src_id = ids.get((path, ""))
            dst_id = ids.get(ref.target)
            if src_id and dst_id:
                locator = {"path": path, "line": ref.line, "line_end": ref.line_end, "symbol": ref.from_qualname or stem}
                edge(src_id, rel, dst_id, locator)

    unparsed = [f.path for f in files if f.error]
    return CodeCandidates(nodes, list(edges.values()), unresolved, redefined, unparsed)


def definition_span(text: str, qualname: str) -> tuple[int, int] | None:
    """(first, last) line of the Python definition with this dotted name, if `text` has it."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None

    def walk(node: ast.AST, scope: str) -> tuple[int, int] | None:
        for child in ast.iter_child_nodes(node):
            name = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{scope}.{child.name}" if scope else child.name
                if name == qualname:
                    return child.lineno, child.end_lineno or child.lineno
            if found := walk(child, name):
                return found
        return None

    return walk(tree, "")
