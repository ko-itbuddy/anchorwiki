"""What a function takes and gives back, as its text says it: stored as one JSON text in the field `signature` of its node.

The tool alone writes the field, and it is no part of what a review judged. `"params": []` says that there are none; a node
without the field was not read. A default value is never part of it."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.model import Rows, canonical_json
from gungye_wiki.domain.node_id import source_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.qualified_name import without_types
from gungye_wiki.domain.redaction import find_values
from gungye_wiki.domain.row_hash import SIGNATURE
from gungye_wiki.domain.writer_rules import attrs_of

_TYPE_LONGEST = 120  # letters of one type


def param(name: str, kind: str = "", *, optional: bool = False, variadic: bool = False, keywords: bool = False) -> dict[str, Any]:
    marks = {"optional": optional, "variadic": variadic, "keywords": keywords}
    return {"name": name, **({"type": kind} if kind else {}), **{mark: True for mark, held in marks.items() if held}}


def encode(params: Sequence[Mapping[str, Any]], returns: str = "") -> str:
    """The stored text; "" (not read) when a name or a type holds a private value."""
    words = [returns, *(str(p.get(part, "")) for p in params for part in ("name", "type"))]
    if any(find_values(word, code=True) for word in words if word):
        return ""

    def cut(word: str) -> str:
        return word if len(word) <= _TYPE_LONGEST else word[:_TYPE_LONGEST - 1] + "…"

    kept = [{k: cut(v) if k == "type" else v for k, v in p.items()} for p in params]
    return canonical_json({"params": kept, **({"returns": cut(returns)} if returns else {})})


def shown(name: str, stored: str) -> str:
    """`Price.of(int cents, String... more): Price`; "" when the signature was not read."""
    if not stored:
        return ""
    data = json.loads(stored)
    words = []
    for one in data["params"]:
        stars = "**" if one.get("keywords") else "..." if one.get("variadic") else ""
        kind = one.get("type", "")
        word = f"{kind}{stars} {one['name']}" if kind else f"{stars}{one['name']}"
        words.append(word + ("?" if one.get("optional") else ""))
    returns = f": {data['returns']}" if data.get("returns") else ""
    more = f" (+{data['overloads']} overloads)" if data.get("overloads") else ""
    return f"{without_types(name)}({', '.join(words)}){returns}{more}"


def signature_of(node: Mapping[str, Any]) -> str:
    """The signature of a function row as an answer shows it; "" for anything else."""
    if node.get("type") != "function":
        return ""
    attrs = attrs_of(dict(node))
    return shown(str(attrs.get("symbol") or node.get("label") or ""), str(attrs.get(SIGNATURE) or ""))


def one_per_name(symbols: Iterable[SymbolFact]) -> list[SymbolFact]:
    """One definition for each name of a file: the first one with a body. Signatures that stand without one beside it
    are counted in its signature."""
    groups: dict[tuple[str, str], list[SymbolFact]] = {}
    for symbol in symbols:
        groups.setdefault((symbol.kind, symbol.qualname), []).append(symbol)
    found = []
    for group in groups.values():
        chosen = next((s for s in group if not s.bodyless), group[0])
        headers = [s for s in group if s.bodyless]
        if len(group) > 1 and headers:
            # What the comment above says often stands at the first of the headers.
            chosen = replace(chosen, doc=chosen.doc or next((s.doc for s in headers if s.doc), ""))
            if chosen.signature:
                chosen = replace(chosen, signature=canonical_json({**json.loads(chosen.signature), "overloads": len(headers)}))
        found.append(chosen)
    return found


def stores(pack: Pack) -> bool:
    spec = pack.node_types.get("function")
    return spec is not None and SIGNATURE in spec.fields


def _with(row: Mapping[str, Any], said: str | None) -> dict[str, Any]:
    attrs = {k: v for k, v in attrs_of(dict(row)).items() if k != SIGNATURE}
    if said is not None:
        attrs[SIGNATURE] = said
    return {**row, "attrs_json": canonical_json(attrs)}


def _said(row: Mapping[str, Any] | None) -> str | None:
    return attrs_of(dict(row)).get(SIGNATURE) if row else None


def with_signatures(
    rows: Rows, before: Rows, pack: Pack, known: Mapping[str, str], read: Collection[tuple[str, str]],
    looked_at: Collection[tuple[str, str]] = (),
) -> Rows:
    """`rows` with the signature of every function: of a file in `read` what stands there now, of another what was stored.

    `known`: id of a definition -> its signature. `looked_at`: files that did not change and that no language server was asked
    about now; what is stored may hold types the text does not say, so it stays, and only what is missing is added. Nothing else of a row changes, so how sure it is stays as it was."""
    if not stores(pack):
        return rows
    kept = {str(r["id"]): _said(r) for r in before.table("node") if r["type"] == "function"}
    nodes, changed = [], False
    for row in rows.table("node"):
        if row["type"] == "function":
            node_id = str(row["id"])
            file = (source_of(node_id), attrs_of(row).get("path"))
            said = known.get(node_id) if file in read else kept.get(node_id) or (known.get(node_id) if file in looked_at else None)
            if said != _said(row):
                row, changed = _with(row, said), True
        nodes.append(row)
    if not changed:
        return rows
    out = rows.copy()
    out.set_table("node", nodes)
    return out


def signed(row: Mapping[str, Any], said: str) -> dict[str, Any]:
    """A function row with the signature read from the code; any other row, or with none read, as it is."""
    return _with(row, said) if said and row.get("type") == "function" else dict(row)


def carried(row: Mapping[str, Any], current: Mapping[str, Any] | None) -> dict[str, Any]:
    """`row` keeps the stored signature of `current` when it brings none of its own."""
    if row.get("type") != "function" or _said(row) is not None or (had := _said(current)) is None:
        return dict(row)
    return _with(row, had)


def hand_problem(row: Mapping[str, Any], current: Mapping[str, Any] | None) -> str:
    """Why a hand-written function row is refused for its signature; "" when it may be written."""
    given = _said(row) if row.get("type") == "function" else None
    if given is None or given == _said(current):
        return ""
    return f"the field {SIGNATURE!r} is written by tools only, from the code; leave it out"
