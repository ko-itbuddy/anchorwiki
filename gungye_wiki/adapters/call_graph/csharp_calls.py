"""C# and Unity call-graph reader using `tree-sitter-c-sharp` and optional `csharp-ls`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from gungye_wiki.adapters.call_graph.unity_assets import build_unity_facts
from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.code_facts import FileFacts, RefFact, SymbolFact
from gungye_wiki.domain.qualified_name import last
from gungye_wiki.domain.unity_project import unity_language
from gungye_wiki.ports.lsp import LanguageServer, Servers

_TYPE_NODES = frozenset(
    {
        "class_declaration",
        "struct_declaration",
        "interface_declaration",
        "record_declaration",
        "enum_declaration",
    }
)
_METHOD_NODES = frozenset({"method_declaration", "constructor_declaration"})
_NAMESPACE_NODES = frozenset({"namespace_declaration", "file_scoped_namespace_declaration"})


@dataclass(frozen=True)
class _CsSite:
    name: str
    row: int
    column: int
    line: int
    line_end: int
    caller: str
    owner: str
    receiver: str  # "" for bare, "this" for self, "new" for constructor, else identifier/type text
    argument: str = ""


@dataclass
class _CsFile:
    path: str
    line_count: int
    symbols: list[SymbolFact] = field(default_factory=list)
    bases: dict[str, list[str]] = field(default_factory=dict)  # class_qual -> base type names
    fields: dict[str, dict[str, str]] = field(default_factory=dict)  # class_qual -> {field: type_name}
    locals_by_method: dict[str, dict[str, str]] = field(default_factory=dict)  # method_qual -> {var: type_name}
    methods_by_class: dict[str, dict[str, str]] = field(default_factory=dict)  # class_qual -> {short: method_qual}
    sites: list[_CsSite] = field(default_factory=list)


def _simple_type_name(node: Node | None) -> str:
    if node is None:
        return ""
    raw = text(node).strip()
    if "<" in raw:
        raw = raw.partition("<")[0].strip()
    if raw.endswith("?"):
        raw = raw[:-1].strip()
    if "." in raw:
        raw = raw.rsplit(".", 1)[-1].strip()
    return raw


def _declaration_list(node: Node) -> Node | None:
    return child(node, "body") or next((c for c in node.named_children if c.type == "declaration_list"), None)


def _collect_bases(type_node: Node) -> list[str]:
    out: list[str] = []
    for part in type_node.named_children:
        if part.type != "base_list":
            continue
        for item in part.named_children:
            name = _simple_type_name(item)
            if name:
                out.append(name)
    return out


def _collect_parameters(method_node: Node, target: dict[str, str]) -> None:
    params = child(method_node, "parameters")
    if params is None:
        return
    for param in params.named_children:
        if param.type != "parameter":
            continue
        t_node = child(param, "type")
        n_node = child(param, "name")
        type_name = _simple_type_name(t_node)
        if type_name and n_node is not None:
            target[text(n_node)] = type_name


def _literal_argument(node: Node) -> str:
    args = child(node, "arguments")
    if args is None or not args.named_children:
        return ""
    arg = args.named_children[0]
    value = arg.named_children[-1] if arg.named_children else arg
    if value.type == "string_literal":
        raw = text(value)
        if "\\" not in raw:
            return raw[1:-1]
    if value.type == "verbatim_string_literal":
        return text(value)[2:-1].replace('""', '"')
    return ""


def _collect_body_locals_and_sites(
    body: Node,
    caller: str,
    owner: str,
    local_types: dict[str, str],
    sites: list[_CsSite],
) -> None:
    stack = [body]
    while stack:
        node = stack.pop()
        if node.type == "variable_declaration":
            decl_type = _simple_type_name(child(node, "type"))
            for item in node.named_children:
                if item.type != "variable_declarator":
                    continue
                vname = child(item, "name")
                if vname is None:
                    continue
                if decl_type and decl_type != "var":
                    local_types[text(vname)] = decl_type
                else:
                    created = next((c for c in item.named_children if c.type == "object_creation_expression"), None)
                    if created is not None:
                        inferred = _simple_type_name(child(created, "type"))
                        if inferred:
                            local_types[text(vname)] = inferred
        elif node.type == "invocation_expression":
            fn = child(node, "function")
            if fn is not None:
                first, last = lines(node)
                if fn.type == "member_access_expression":
                    expr = child(fn, "expression")
                    name_node = child(fn, "name")
                    if name_node is not None:
                        raw_expr = text(expr).strip() if expr is not None else ""
                        if raw_expr == "" and fn.children and fn.children[0].type == "this":
                            receiver = "this"
                        elif expr is not None and expr.type in ("this_expression", "this"):
                            receiver = "this"
                        elif raw_expr == "this":
                            receiver = "this"
                        else:
                            receiver = raw_expr.rsplit(".", 1)[-1] if "." in raw_expr else raw_expr
                        unity_loader = receiver in ("Resources", "SceneManager")
                        sites.append(
                            _CsSite(
                                name=text(name_node).partition("<")[0] if unity_loader else text(name_node),
                                row=name_node.start_point.row,
                                column=name_node.start_point.column,
                                line=first,
                                line_end=last,
                                caller=caller,
                                owner=owner,
                                receiver=receiver,
                                argument=_literal_argument(node) if unity_loader else "",
                            )
                        )
                elif fn.type == "identifier":
                    sites.append(
                        _CsSite(
                            name=text(fn),
                            row=fn.start_point.row,
                            column=fn.start_point.column,
                            line=first,
                            line_end=last,
                            caller=caller,
                            owner=owner,
                            receiver="",
                        )
                    )
        elif node.type == "object_creation_expression":
            t_node = child(node, "type")
            type_name = _simple_type_name(t_node)
            if type_name and t_node is not None:
                first, last = lines(node)
                sites.append(
                    _CsSite(
                        name=type_name,
                        row=t_node.start_point.row,
                        column=t_node.start_point.column,
                        line=first,
                        line_end=last,
                        caller=caller,
                        owner=owner,
                        receiver="new",
                    )
                )
        stack.extend(reversed(node.named_children))


def _parse_cs_file(path: str, source: str) -> _CsFile:
    root = parse("csharp", source)
    line_count = source.count("\n") + (1 if source else 0)
    parsed = _CsFile(path=path, line_count=line_count)

    def visit_container(container: Node, owner_qual: str) -> None:
        for node in named(container):
            if node.type in _NAMESPACE_NODES:
                body = _declaration_list(node)
                if body is not None:
                    visit_container(body, owner_qual)
                continue
            if node.type in _TYPE_NODES:
                name_node = child(node, "name")
                if name_node is None:
                    continue
                tname = text(name_node)
                qual = f"{owner_qual}.{tname}" if owner_qual else tname
                first, last = lines(node)
                body = _declaration_list(node)
                sig_end = max(first, body.start_point.row + 1) if body is not None else first
                parsed.symbols.append(SymbolFact("class", qual, first, last, signature_end=sig_end))
                parsed.bases[qual] = _collect_bases(node)
                parsed.fields.setdefault(qual, {})
                parsed.methods_by_class.setdefault(qual, {})
                if body is not None:
                    visit_container(body, qual)
                continue
            if node.type == "field_declaration" and owner_qual:
                for sub in node.named_children:
                    if sub.type != "variable_declaration":
                        continue
                    ftype = _simple_type_name(child(sub, "type"))
                    if not ftype:
                        continue
                    for decl in sub.named_children:
                        if decl.type == "variable_declarator" and (fn := child(decl, "name")) is not None:
                            parsed.fields.setdefault(owner_qual, {})[text(fn)] = ftype
                continue
            if node.type in _METHOD_NODES:
                name_node = child(node, "name")
                if name_node is None:
                    continue
                mname = text(name_node)
                qual = f"{owner_qual}.{mname}" if owner_qual else mname
                first, last = lines(node)
                body = child(node, "body")
                sig_end = max(first, body.start_point.row + 1) if body is not None else first
                parsed.symbols.append(
                    SymbolFact("function", qual, first, last, signature_end=sig_end, bodyless=body is None)
                )
                if owner_qual:
                    parsed.methods_by_class.setdefault(owner_qual, {}).setdefault(mname, qual)
                local_types = parsed.locals_by_method.setdefault(qual, {})
                _collect_parameters(node, local_types)
                if body is not None:
                    _collect_body_locals_and_sites(body, qual, owner_qual, local_types, parsed.sites)

    visit_container(root, "")
    return parsed


class CSharpCallReader:
    """Reads C# declarations/calls and Unity `.meta`/`.unity`/`.prefab`/`.asset` links."""

    name = "csharp-calls"
    version = f"2+{grammar_version('tree-sitter-c-sharp')}+{grammar_version('PyYAML')}"
    server = "csharp"

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        suffix = Path(rel_path).suffix.lower()
        if suffix == ".cs":
            return "csharp"
        return unity_language(rel_path)

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        return []

    def declared(self, files: dict[str, str]) -> list[FileFacts]:
        out: list[FileFacts] = []
        for path, source in sorted(files.items()):
            if Path(path).suffix.lower() != ".cs":
                continue
            try:
                symbols = csharp_symbols(path, source)
            except ParseFailed as exc:
                out.append(FileFacts(path=path, error=str(exc)))
                continue
            out.append(FileFacts(path=path, symbols=symbols, line_count=source.count("\n") + 1))
        return out

    def read(self, source: str, files: dict[str, str], beside: frozenset[str] = frozenset()) -> list[FileFacts]:
        cs_files = {p: t for p, t in sorted(files.items()) if Path(p).suffix.lower() == ".cs"}
        parsed_files, errors = _parse_all_cs(cs_files)
        class_index, cs_classes, symbol_at_line = _index_cs_files(parsed_files)
        assets = _unity_load_targets(files)
        cs_facts = (
            with_server(
                self._servers,
                source,
                "csharp",
                cs_files,
                lambda server: _resolve_all_cs(parsed_files, errors, beside, class_index, symbol_at_line, server, assets),
            )
            if cs_files
            else []
        )
        cs_methods = _build_unity_methods(parsed_files, cs_classes, class_index)
        return [*cs_facts, *build_unity_facts(files, cs_classes, cs_methods)]


def csharp_symbols(path: str, source: str) -> tuple[SymbolFact, ...]:
    return tuple(_parse_cs_file(path, source).symbols)


def _parse_all_cs(cs_files: Mapping[str, str]) -> tuple[dict[str, _CsFile], dict[str, str]]:
    parsed_files: dict[str, _CsFile] = {}
    errors: dict[str, str] = {}
    for path, content in cs_files.items():
        try:
            parsed_files[path] = _parse_cs_file(path, content)
        except ParseFailed as exc:
            errors[path] = str(exc)
    return parsed_files, errors


def _index_cs_files(
    parsed_files: Mapping[str, _CsFile],
) -> tuple[dict[str, list[tuple[str, str]]], dict[str, tuple[str, ...]], dict[tuple[str, int], tuple[str, str]]]:
    class_index: dict[str, list[tuple[str, str]]] = {}
    cs_classes: dict[str, tuple[str, ...]] = {}
    symbol_at_line: dict[tuple[str, int], tuple[str, str]] = {}
    for path, pf in parsed_files.items():
        cs_classes[path] = tuple(s.qualname for s in pf.symbols if s.kind == "class")
        for sym in pf.symbols:
            symbol_at_line.setdefault((path, sym.line), (path, sym.qualname))
            if sym.kind == "class":
                class_index.setdefault(last(sym.qualname), []).append((path, sym.qualname))
    return class_index, cs_classes, symbol_at_line


def _lookup_class(class_index: Mapping[str, list[tuple[str, str]]], name: str) -> tuple[str, str] | None:
    hits = class_index.get(name, [])
    return hits[0] if len(hits) == 1 else None


def _find_method_in_hierarchy(
    parsed_files: Mapping[str, _CsFile],
    class_index: Mapping[str, list[tuple[str, str]]],
    cls_path: str,
    cls_qual: str,
    method_name: str,
    seen: set[tuple[str, str]],
) -> tuple[str, str] | None:
    if (cls_path, cls_qual) in seen:
        return None
    seen.add((cls_path, cls_qual))
    pf = parsed_files.get(cls_path)
    if pf is None:
        return None
    found = pf.methods_by_class.get(cls_qual, {}).get(method_name)
    if found:
        return (cls_path, found)
    for base_name in pf.bases.get(cls_qual, ()):
        base = _lookup_class(class_index, base_name)
        if base is not None:
            inherited = _find_method_in_hierarchy(parsed_files, class_index, base[0], base[1], method_name, seen)
            if inherited is not None:
                return inherited
    return None


def _resolve_cs_site(
    path: str,
    pf: _CsFile,
    site: _CsSite,
    parsed_files: Mapping[str, _CsFile],
    class_index: Mapping[str, list[tuple[str, str]]],
    symbol_at_line: Mapping[tuple[str, int], tuple[str, str]],
    server: LanguageServer | None,
) -> tuple[tuple[str, str] | None, bool]:
    """Return `(target, outside_by_server)` for one call site."""
    if server is not None:
        places = server.definition(path, site.row, site.column)
        if places:
            first_place = places[0]
            target = symbol_at_line.get((first_place.file, first_place.row + 1))
            if target is not None:
                return target, False
            if first_place.file not in parsed_files:
                return None, True
    if site.receiver == "new":
        cls = _lookup_class(class_index, site.name)
        if cls is None:
            return None, False
        ctor = parsed_files[cls[0]].methods_by_class.get(cls[1], {}).get(site.name)
        return ((cls[0], ctor) if ctor else cls), False
    if site.receiver in ("", "this") and site.owner:
        return _find_method_in_hierarchy(parsed_files, class_index, path, site.owner, site.name, set()), False
    if site.receiver:
        rtype = pf.locals_by_method.get(site.caller, {}).get(site.receiver)
        if not rtype and site.owner:
            rtype = pf.fields.get(site.owner, {}).get(site.receiver)
        cls = _lookup_class(class_index, rtype or site.receiver)
        if cls is not None:
            return _find_method_in_hierarchy(parsed_files, class_index, cls[0], cls[1], site.name, set()), False
    return None, False


def _unity_load_targets(files: Mapping[str, str]) -> dict[tuple[str, str], str]:
    candidates: dict[tuple[str, str], list[str]] = {}
    for path in files:
        if not unity_language(path) or path.lower().endswith(".meta"):
            continue
        name = Path(path).stem
        if path.lower().endswith(".unity"):
            for address in {name, path.rsplit(".", 1)[0]}:
                candidates.setdefault(("SceneManager", address.casefold()), []).append(path)
        if "/Resources/" in f"/{path}":
            address = f"/{path}".rsplit("/Resources/", 1)[1].rsplit(".", 1)[0]
            candidates.setdefault(("Resources", address.casefold()), []).append(path)
    return {key: paths[0] for key, paths in candidates.items() if len(paths) == 1}


def _resolve_all_cs(
    parsed_files: Mapping[str, _CsFile],
    errors: Mapping[str, str],
    beside: frozenset[str],
    class_index: Mapping[str, list[tuple[str, str]]],
    symbol_at_line: Mapping[tuple[str, int], tuple[str, str]],
    server: LanguageServer | None,
    assets: Mapping[tuple[str, str], str],
) -> list[FileFacts]:
    out = [FileFacts(path=path, error=err) for path, err in sorted(errors.items())]
    for path, pf in sorted(parsed_files.items()):
        if path in beside:
            out.append(FileFacts(path=path, symbols=tuple(pf.symbols), line_count=pf.line_count))
            continue
        refs: list[RefFact] = []
        for cls_qual, base_names in pf.bases.items():
            own_methods = pf.methods_by_class.get(cls_qual, {})
            for base_name in base_names if own_methods else ():
                base = _lookup_class(class_index, base_name)
                base_pf = parsed_files.get(base[0]) if base is not None else None
                base_methods = base_pf.methods_by_class.get(base[1], {}) if base is not None and base_pf is not None else {}
                for mname, mqual in own_methods.items():
                    if base is not None and mname in base_methods:
                        sym = next((s for s in pf.symbols if s.qualname == mqual), None)
                        line_no = sym.line if sym is not None else 1
                        refs.append(RefFact("implements", mqual, (base[0], base_methods[mname]), line_no, sym.line_end if sym else line_no, name=mname))
        outside_server = 0
        receiver_lines: list[int] = []
        for site in pf.sites:
            asset = assets.get((site.receiver, site.argument.casefold()))
            if asset and (site.receiver, site.name) in {("Resources", "Load"), ("SceneManager", "LoadScene")}:
                refs.append(RefFact("imports", "", (asset, ""), site.line, site.line_end, name=asset))
                receiver_lines.append(site.line)
                continue
            target, by_server = _resolve_cs_site(path, pf, site, parsed_files, class_index, symbol_at_line, server)
            if target is not None:
                refs.append(RefFact("calls", site.caller, target, site.line, site.line_end, name=site.name))
            elif by_server:
                outside_server += 1
            else:
                receiver_lines.append(site.line)
        out.append(
            FileFacts(
                path=path,
                symbols=tuple(pf.symbols),
                refs=tuple(refs),
                line_count=pf.line_count,
                calls_read=len(pf.sites),
                outside_by_server=outside_server,
                outside_by_receiver=len(receiver_lines), receiver_lines=tuple(receiver_lines),
            )
        )
    return out


def _build_unity_methods(
    parsed_files: Mapping[str, _CsFile],
    cs_classes: Mapping[str, tuple[str, ...]],
    class_index: Mapping[str, list[tuple[str, str]]],
) -> dict[str, dict[str, str]]:
    cs_methods: dict[str, dict[str, str]] = {}
    for path in parsed_files:
        primary = cs_classes.get(path, ())
        cls_qual = next((c for c in primary if last(c) == Path(path).stem), primary[0] if primary else "")
        if not cls_qual:
            continue
        methods: dict[str, str] = {}
        queue: list[tuple[str, str]] = [(path, cls_qual)]
        visited: set[tuple[str, str]] = set()
        while queue:
            cur_path, cur_cls = queue.pop(0)
            if (cur_path, cur_cls) in visited:
                continue
            visited.add((cur_path, cur_cls))
            cur_pf = parsed_files.get(cur_path)
            if cur_pf is None:
                continue
            for mname, mqual in cur_pf.methods_by_class.get(cur_cls, {}).items():
                methods.setdefault(mname, mqual)
            for base_name in cur_pf.bases.get(cur_cls, ()):
                base = _lookup_class(class_index, base_name)
                if base is not None:
                    queue.append(base)
        cs_methods[path] = methods
    return cs_methods
