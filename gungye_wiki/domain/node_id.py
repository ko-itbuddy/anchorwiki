"""Code node ids.

Current form: `<kind>.<source>/<path>::<qualified name>` (`mod.<source>/<path>` for a module),
made of nothing but the source name, the path and the full name. Ids of the old form have
no `/` and depend on which other sources and files there were; `old_ids` lists what the old
rule could have produced, so leftovers are recognised from the rows themselves.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

from gungye_wiki.domain.model import Rows, canonical_json
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.qualified_name import without_types
from gungye_wiki.domain.row_hash import format_row_key, parse_row_key, row_key_for_row

KIND_PREFIX = {"function": "fn", "class": "cla", "module": "mod", "binding": "bind", "source_index": "idx"}
# Tables whose rows point at nodes, with the columns that do.
NODE_REFERENCES = {"edge": ("src", "dst"), "node_concept": ("node_id",), "chunk_node": ("node_id",)}
# Where the node ids sit in the primary key of a node or of a row that points at one.
NODE_POSITIONS = {"node": (0,), "edge": (0, 2), "node_concept": (0,), "chunk_node": (1,)}


# Signs with a meaning in an id or in a row, and control characters.
_ESCAPED = {ord(sign): f"%{ord(sign):02X}" for sign in ("%", "|", ":", "\x7f", *map(chr, range(0x20)))}
_ESCAPED_IN_SOURCE = _ESCAPED | {ord("/"): "%2F"}


def _escape(text: str) -> str:
    return text.translate(_ESCAPED)


def _unescape(text: str) -> str:
    return unquote(text, encoding="latin-1")  # one sign for each `%..`, as it was written


def _dashed(text: str, also: str = "") -> str:
    """ASCII letters, digits, `_`, `-` and the signs of `also`; one `-` for whatever stands between."""
    return "-".join("".join(c if c.isascii() and c.isalnum() or c in "_-" + also else " " for c in text).split())


def new_id(node_type: str, source: str, path: str, qualname: str = "") -> str:
    head = f"{KIND_PREFIX.get(node_type, node_type)}.{source.translate(_ESCAPED_IN_SOURCE)}/{_escape(path)}"
    return f"{head}::{_escape(qualname)}" if qualname else head


def source_of(node_id: str) -> str:
    """The source named in an id made by `new_id`; "" for one that names none, as a person may write it."""
    head, slash, _ = node_id.partition("/")
    return _unescape(head.partition(".")[2]) if slash else ""


def place_of(node_id: str) -> tuple[str, str, str, str] | None:
    """(kind, source, path, name inside the file) of an id made by `new_id`; None: it names no file."""
    kind, dot, rest = node_id.partition(".")
    source, slash, rest = rest.partition("/")
    if not dot or not slash:
        return None
    path, _, name = rest.partition("::")
    return kind, _unescape(source), _unescape(path), _unescape(name)


def in_file(node_id: str, source: str, old_path: str, new_path: str) -> str | None:
    """The id after its file moved; None: it is of another file."""
    kind = node_id.partition(".")[0]
    old, new = (f"{kind}.{source.translate(_ESCAPED_IN_SOURCE)}/{_escape(path)}" for path in (old_path, new_path))
    return new + node_id[len(old):] if node_id == old or node_id.startswith(f"{old}::") else None


def gap_id(source: str, path: str, qualname: str, kind: str, key: dict[str, str]) -> str:
    """Where it is and what is missing, never the line: the id survives moved lines."""
    digest = hashlib.sha256(canonical_json(key).encode("utf-8")).hexdigest()[:8]
    return f"{new_id('gap', source, path, qualname)}#{_escape(kind)}:{digest}"


def search_text(node_id: str) -> str:
    """The part of an id worth searching: the file name and the full name, not the source."""
    if "/" not in node_id:
        return node_id
    path, _, qualname = node_id.partition("::")
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return f"{stem} {without_types(qualname)}".strip()


def old_ids(node_type: str, source: str, path: str, name: str) -> set[str]:
    """Every id the old rule could give the definition `name` of `source`'s `path`."""
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    clean_source = _dashed(source).strip("-") or "src"
    parent = ""
    if "/" in path:
        parent = _dashed(path.rsplit("/", 1)[0].replace("/", "."), ".").strip(".-")
    found: set[str] = set()
    for first in ("", clean_source):
        for second in ("", parent):
            scope = ".".join(p for p in (first, second) if p)
            scope = _dashed(scope, ".").strip(".-")
            base = f"{scope}.{stem}" if scope else stem
            if node_type == "module":
                found.add(f"mod.{base}")
            else:
                prefix = "fn" if node_type == "function" else node_type[:3]
                found.add(f"{prefix}.{base}.{name}")
    return found


def is_code_evidence(evidence: dict[str, Any], pack: Pack) -> bool:
    spec = pack.evidence_kinds.get(str(evidence["kind"]))
    return (spec.adapter if spec else evidence["kind"]) == "code"


def evidence_by_key(rows: Rows) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for evidence in rows.table("evidence"):
        grouped.setdefault(str(evidence["row_key"]), []).append(evidence)
    for items in grouped.values():
        items.sort(key=lambda e: int(e["seq"]))
    return grouped


def old_form_nodes(rows: Rows, pack: Pack) -> dict[str, dict[str, Any]]:
    """Node id -> its first evidence, for every node still named by the old rule."""
    evidence = evidence_by_key(rows)
    found: dict[str, dict[str, Any]] = {}
    for node in rows.table("node"):
        node_id = str(node["id"])
        if "/" in node_id:
            continue
        first = next(
            (e for e in evidence.get(format_row_key("node", (node_id,)), []) if int(e["seq"]) == 1),
            None,
        )
        if first is None or not is_code_evidence(first, pack):
            continue
        path = str(json.loads(first["locator_json"]).get("path", ""))
        name = str(json.loads(node["attrs_json"] or "{}").get("symbol", ""))
        if path and node_id in old_ids(str(node["type"]), str(first["source"]), path, name):
            found[node_id] = first
    return found


def absent_old_refs(rows: Rows, pack: Pack) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """(links, history keys) naming an old-form code node that has no node row.

    `links` are (row key, row); history keys have evidence or reviews but no row.
    """
    present = {str(n["id"]) for n in rows.table("node")}
    kinds = [r.node_type for r in pack.extractors if r.source_kind == "code" and r.node_type]
    prefixes = {*KIND_PREFIX.values(), *(KIND_PREFIX.get(k, k) for k in kinds)}

    def absent(node_id: str) -> bool:
        prefix, dot, _ = node_id.partition(".")
        return bool(dot) and "/" not in node_id and node_id not in present and prefix in prefixes

    links = [
        (row_key_for_row(table, row), row)
        for table, columns in NODE_REFERENCES.items()
        for row in rows.table(table)
        if any(absent(str(row[c])) for c in columns)
    ]
    linked = {key for key, _ in links}
    history: set[str] = set()
    for table in ("evidence", "review"):
        for item in rows.table(table):
            key = str(item["row_key"])
            if key in linked:
                continue
            try:
                target, parts = parse_row_key(key)
            except ValueError:
                continue
            positions = NODE_POSITIONS.get(target, ())
            if any(absent(parts[p]) for p in positions) and rows.get(target, parts) is None:
                history.add(key)
    return links, sorted(history)


def held_rows(rows: Rows, pack: Pack, listed_held: frozenset[str], copies: frozenset[str]) -> list[str]:
    """The rows still kept under an old id because nobody chose yet: the `held:` lines of a run.

    `copies` are old nodes that did move and only stay for a relation that is held.
    """
    old, kept = set(old_form_nodes(rows, pack)), []
    for key in sorted(listed_held):
        table, parts = parse_row_key(key)
        names = {parts[p] for p in NODE_POSITIONS.get(table, ())} & old
        if names and rows.get(table, parts) is not None and not (table == "node" and names <= copies):
            kept.append(key)
    return kept


def renamed_key(row_key: str, new_ids: Mapping[str, str]) -> str:
    """The key of the same row after its nodes got `new_ids`."""
    table, parts = parse_row_key(row_key)
    at = NODE_POSITIONS.get(table, ())
    return format_row_key(table, tuple(new_ids.get(p, p) if i in at else p for i, p in enumerate(parts)))


def pending_old_ids(
    rows: Rows,
    pack: Pack,
    listed_held: frozenset[str] = frozenset(),
    listed_reviews: frozenset[tuple[str, int]] = frozenset(),
) -> tuple[list[str], list[str]]:
    """Old ids as (to be migrated, kept on purpose).

    An old node is kept only while a migration table lists it, or a row pointing at it, as
    held. Links and reviews on an absent old id are pending until a table has listed them.
    """
    old = set(old_form_nodes(rows, pack))
    needed: set[str] = set()
    for key in listed_held:
        table, parts = parse_row_key(key)
        needed.update(parts[p] for p in NODE_POSITIONS.get(table, ()))
    links, history = absent_old_refs(rows, pack)
    stray = {key for key, _ in links if key not in listed_held}
    orphaned = set(history) - listed_held
    stray.update(
        str(r["row_key"])
        for r in rows.table("review")
        if r["row_key"] in orphaned and (str(r["row_key"]), int(r["round"])) not in listed_reviews
    )
    return sorted(old - needed) + sorted(stray), sorted(old & needed)
