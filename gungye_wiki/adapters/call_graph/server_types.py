"""Parameters and types as the language server gives them, laid over what the text says.

The names come from the text. Where both say a type and mean the same, the words of the text stay, so that a computer with a
server and one without write the same; where they differ, the server counts and the difference is told.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from gungye_wiki.adapters.call_graph.signatures import is_known, said_of
from gungye_wiki.adapters.call_graph.sites import Definition
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.qualified_name import last, without_types
from gungye_wiki.domain.signatures import encode, param
from gungye_wiki.ports.lsp import LanguageServer, Symbol

_MOST_TOLD = 5  # functions named one by one for each source
Said = tuple[Sequence[Mapping[str, Any]], str]


def _meaning(kind: str) -> str:
    """The same for `java.util.List<A,B>` and `List<A, B>`, `'a'` and `"a"`, `string|null` and `?string`."""
    kept = word = ""
    for letter in kind.replace("'", '"').replace(";", ","):
        if letter in ".\\":
            word = ""
        elif letter.isalnum() or letter in "_$":
            word += letter
        else:
            kept, word = kept + word + letter.strip(), ""
    kept = (kept + word).replace(",}", "}")
    if kept.startswith("?"):
        kept = f"{kept[1:]}|null"
    return "|".join(sorted(kept.split("|")))


def _kind(own: str, said: str, grammar: str) -> tuple[str, bool]:
    """(the type that counts, whether the two differ)."""
    if not own:
        return (said if said and (grammar in ("java", "php") or is_known(said)) else ""), False
    if own == "static" and grammar == "php":
        return own, False  # the server names the class it stands in, which says less
    if not said or own.endswith("…") or _meaning(own) == _meaning(said):
        return own, False
    return said, True


def laid_over(own: str, said: Said, grammar: str) -> tuple[str, bool]:
    """(the signature that counts, whether the two differ). `own`: as `signatures.encode` wrote it from the text."""
    had, (params, returns) = json.loads(own), said
    if differ := len(had["params"]) != len(params):
        if grammar == "java":  # it names none
            return own, False
        merged = [{k: v for k, v in p.items() if k != "type" or _kind("", v, grammar)[0]} for p in params]
    else:
        merged = []
        for mine, theirs in zip(had["params"], params, strict=True):
            kind, other = _kind(mine.get("type", ""), theirs.get("type", ""), grammar)
            merged.append({**mine, **({"type": kind} if kind else {})})
            differ |= other
    back, other = _kind(had.get("returns", ""), returns, grammar)
    if new := encode(merged, back):
        return new, differ or other
    return own, False  # a type of the server holds a private value


def _apart(listed: str) -> list[str]:
    """`Map<String, int[]>, int` -> [`Map<String, int[]>`, `int`]"""
    parts, depth = [""], 0
    for letter in listed:
        depth += (letter == "<") - (letter == ">")
        if letter == "," and not depth:
            parts.append("")
        else:
            parts[-1] += letter
    return [p.strip() for p in parts if p.strip()]


def _all(symbols: Sequence[Symbol]) -> Iterator[Symbol]:
    for one in symbols:
        yield one
        yield from _all(one.children)


def _said_by_java(symbols: Sequence[Symbol], item: Definition, name: str) -> Said | None:
    """From `of(int, String...)` with ` : Price` beside it. It names no parameters. None when it is not certain which is meant."""
    around = [s for s in _all(symbols) if s.name.startswith(f"{name}(") and s.row <= item.row <= s.end_row]
    inner = [s for s in around if s.row == max(a.row for a in around)]
    if len(inner) != 1:
        return None
    kinds = _apart(inner[0].name[len(name) + 1:].partition(")")[0])
    return [param("", k.removesuffix("..."), variadic=k.endswith("...")) for k in kinds], inner[0].detail.strip().removeprefix(":").strip()


def _said(server: LanguageServer, file: str, item: Definition, grammar: str) -> Said | None:
    name = last(without_types(item.symbol.qualname))
    if grammar == "java":
        return _said_by_java(server.symbols(file), item, name)
    if grammar == "php" and not item.symbol.qualname.count("."):
        return None  # Phpactor refuses the question at the declaration of a function outside a class
    said = server.declaration(file, item.row, item.column)
    return said_of(said, name, grammar) if said else None


def typed(server: LanguageServer, file: str, definitions: Sequence[Definition], grammar: str) -> tuple[tuple[SymbolFact, ...], list[str]]:
    """(the definitions of a file with what the server knows of their types, the names of those for which it differs from the text)."""
    symbols, differ = [], []
    for item in definitions:
        symbol = item.symbol
        if symbol.kind == "function" and symbol.signature and (said := _said(server, file, item, grammar)) is not None:
            counts, other = laid_over(symbol.signature, said, grammar)
            symbol = replace(symbol, signature=counts)
            if other:
                differ.append(symbol.qualname)
        symbols.append(symbol)
    return tuple(symbols), differ


def difference(differ: Mapping[str, Sequence[str]]) -> str:
    """One sentence about the functions whose types differ, by file; "" when there are none."""
    names = [f"{name} in {file}" for file, found in differ.items() for name in found]
    more = f" and {len(names) - _MOST_TOLD} more" if len(names) > _MOST_TOLD else ""
    return f"it gives other types than the text, and counts: {', '.join(names[:_MOST_TOLD])}{more}" if names else ""
