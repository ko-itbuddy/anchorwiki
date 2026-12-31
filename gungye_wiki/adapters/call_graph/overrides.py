"""Find concrete overrides with explicit inheritance and matching signatures."""

from __future__ import annotations

from collections.abc import Mapping

from gungye_wiki.adapters.call_graph.sites import Definition, FileCode
from gungye_wiki.adapters.route_map.syntax import field, parse_loosely, text
from gungye_wiki.domain.code_facts import RefFact
from gungye_wiki.domain.code_jobs import python_inheritance
from gungye_wiki.domain.qualified_name import around, last_with_types
from gungye_wiki.domain.signatures import shown


def _local_bases(files: Mapping[str, str]) -> dict[tuple[str, str], tuple[tuple[str, str], ...]]:
    result: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {}
    for path, source in files.items():
        ext = path.rsplit(".", 1)[-1]
        grammar = {"ts": "typescript", "tsx": "tsx", "js": "javascript", "java": "java"}.get(ext)
        if not grammar or "extends" not in source:
            continue
        root = parse_loosely(grammar, source.encode())
        declarations = [field(node, "declaration") if node.type == "export_statement" else node
                        for node in root.named_children]
        classes = [node for node in declarations if node is not None and node.type == "class_declaration"]
        for node in classes:
            name = field(node, "name")
            if name is None:
                continue
            bases = []
            for part in node.named_children:
                if part.type == "superclass":
                    bases.extend(part.named_children)
                elif part.type == "class_heritage":
                    for clause in part.named_children:
                        if clause.type == "extends_clause":
                            bases.extend(clause.named_children)
                    if not bases:
                        bases.extend(part.named_children)
            if len(bases) == 1 and bases[0].type in {"identifier", "type_identifier"}:
                base = text(bases[0])
                if base != text(name) and sum(
                    (label := field(candidate, "name")) is not None and text(label) == base for candidate in classes
                ) == 1:
                    result[path, text(name)] = ((path, base),)
    return result


def concrete(files: Mapping[str, str], codes: Mapping[str, FileCode]) -> dict[str, list[RefFact]]:
    parents, _ = python_inheritance(files)
    parents.update(_local_bases(files))
    methods: dict[tuple[str, str, str], list[Definition]] = {}
    for path, code in codes.items():
        for item in code.definitions:
            owner = around(item.symbol.qualname)
            name = last_with_types(item.symbol.qualname)
            if owner and item.symbol.kind == "function" and not item.abstract and not item.symbol.bodyless:
                methods.setdefault((path, owner, name), []).append(item)
    result: dict[str, list[RefFact]] = {}
    for (path, owner, name), items in methods.items():
        if len(items) != 1 or name in {"constructor", "__init__", "__new__"}:
            continue
        body = items[0].symbol
        for other, parent in parents.get((path, owner), ()):
            choices = methods.get((other, parent, name), [])
            if len(choices) != 1:
                continue
            declaration = choices[0].symbol
            if shown("", body.signature) != shown("", declaration.signature):
                continue
            result.setdefault(path, []).append(RefFact("implements", body.qualname, (other, declaration.qualname),
                                                       body.line, body.signature_end or body.line))
    return result
