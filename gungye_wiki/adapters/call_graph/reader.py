"""Who calls whom inside one source.

The only evidence taken from a language server is where a name is defined and, for a method
without a body, which methods implement it. Its call hierarchy is not used: JDT LS fills that
in by method name when it does not know a type.
"""

from __future__ import annotations

import ast
import logging
import posixpath
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path

from gungye_wiki.adapters.call_graph.overrides import concrete
from gungye_wiki.adapters.call_graph.csharp_calls import CSharpCallReader
from gungye_wiki.adapters.call_graph import luau_calls
from gungye_wiki.adapters.call_graph.receivers import Receivers
from gungye_wiki.adapters.call_graph.receivers_java import JavaReceivers, uses_lombok
from gungye_wiki.adapters.call_graph.receivers_php import PhpReceivers
from gungye_wiki.adapters.call_graph.receivers_python import PythonReceivers
from gungye_wiki.adapters.call_graph.receivers_ts import TsReceivers
from gungye_wiki.adapters.call_graph.roblox_assets import (
    ASSET_LANGUAGES, MANIFEST_LANGUAGE, EmbeddedScript, asset_facts, asset_language, manifest_facts, project_text,
)
from gungye_wiki.adapters.call_graph.roblox_map import SOURCEMAP, Modules, roblox_facts
from gungye_wiki.adapters.call_graph.server_types import difference, typed
from gungye_wiki.adapters.call_graph.sites import Definition, FileCode, Site, parse_code, syntax_code
from gungye_wiki.adapters.call_graph.templates import Component, components, template_sites
from gungye_wiki.adapters.call_graph.templates import for_server as template_server_text
from gungye_wiki.adapters.call_graph.ts_globals import copies
from gungye_wiki.adapters.call_graph.vue import vue_sites
from gungye_wiki.adapters.lsp.pool import ServerSession
from gungye_wiki.adapters.route_map import ts_calls
from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.react import FUNCTIONS, is_context, names_around, within
from gungye_wiki.adapters.route_map.server_templates import ServerTemplateCallReader
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, parse, point, recover_ts, required, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.code_facts import USES_COMPONENT, FileFacts, RefFact, SymbolFact
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.qualified_name import around, last, without_types
from gungye_wiki.domain.roblox_project import project_file, vendor_path, wally_roots
from gungye_wiki.ports.lsp import LanguageServer, Place, ServerFailed, Servers



def _is_generated(source: str) -> bool:
    """A bundle or a minified library: its calls are not the source's own."""
    return "__webpack_require__" in source or any(len(line) >= 5000 for line in source.split("\n"))


_MOST_WRAPPED = 20  # `memo(memo(...))`; more is a name that is given to itself
Target = tuple[str, str]
Fallback = Callable[[str, Site], "Target | None"]
# Of a use of a component, before and after it is looked up: (file, site, the reason it was left with) -> the reason.
Components = Callable[[str, Site, str], "str | Outside"]
_OF_CONTEXT = ("Provider", "Consumer")
# A specifier that begins so names a file of the repository.
_OWN_FILES = (".", "/", "@/", "~/", "#")
_REACT = ("react", "react-dom")  # never a short name for a folder of the source

NOT_HERE = "no such name in this source"  # a library's, or one a build generates
NO_ANSWER = "definition not certain"
SEVERAL = "more than one definition"
NOT_A_FUNCTION = "not a function of this source"  # a parameter, a field, a value
NOT_SHOWN = "its class shows no such member"  # generated, or inherited from outside


class Outside(Enum):
    """A call that certainly leaves this source, and who says so. No reference is made of it, but it is counted."""

    BY_SERVER = "server"
    BY_RECEIVER = "receiver"


@dataclass
class _Read:
    codes: dict[str, FileCode] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    broken: dict[str, tuple[tuple[int, int], ...]] = field(default_factory=dict)
    roots: dict[str, Node] = field(default_factory=dict)
    beside: frozenset[str] = frozenset()  # files that only may be called: nothing written in them is asked about

    def __post_init__(self) -> None:
        self.places: dict[tuple[str, int, int], Definition] = {}
        self.names: set[str] = set()
        self.others: dict[tuple[str, int, int], tuple[str, int, int]] = {}  # place -> the place that is meant
        self.members: dict[Target, list[Definition]] = {}  # (file, name without types) -> the definitions
        self.global_call: Callable[[str, Site], RefFact | None] | None = None

    def add(self, file: str, code: FileCode) -> None:
        self.codes[file] = code
        for item in code.definitions:
            self.places[(file, item.row, item.column)] = item
            self.names.add(last(item.symbol.qualname))
            self.members.setdefault((file, without_types(item.symbol.qualname)), []).append(item)
        for other in code.others:
            self.others[(file, other.row, other.column)] = (file, other.real_row, other.real_column)
            if other.name:
                self.names.add(other.name)

    def own_member(self, file: str, site: Site) -> Target | None:
        """`site` as a member that the class around it defines itself."""
        if not site.owner:
            return None
        name = without_types(f"{site.owner}.{site.name}")
        found = self.members.get((file, name), [])
        here = {d.symbol.qualname for d in found if around(d.symbol.qualname) == site.owner}
        if not found or found[0].symbol.kind != "function":
            return None
        return file, here.pop() if len(here) == 1 else name

    def meant(self, target: Target) -> list[Target]:
        """The definitions of a name: itself when it is one, else all that are the same without types."""
        file, name = target
        found = {d.symbol.qualname for d in self.members.get((file, without_types(name)), ())}
        if name in found or not found:
            return [target]
        return sorted((file, one) for one in found if without_types(one) == name) or [target]


def _declared(read: _Read, file: str, row: int, column: int, server: LanguageServer) -> list[Place]:
    """Where the name is declared; another name for a component leads on to that component."""
    found: list[Place] = []
    waiting, asked = [(file, row, column)], set()
    while waiting:
        at = waiting.pop()
        if at in asked:  # a name that is only given to itself
            continue
        asked.add(at)
        for place in server.definition(*at):
            meant = read.others.get((place.file, place.row, place.column))
            if meant is None:
                found.append(place)
            elif meant in read.places:
                found.append(replace(place, row=meant[1], column=meant[2]))
            else:
                waiting.append(meant)
    return found


def _own_name(node: Node | None, name: str) -> Node | None:
    """The function around `node` that calls itself `name`: `function Row() { Row() }` as a value."""
    while node is not None:
        label = child(node, "name") if node.type == "function_expression" else None
        if label is not None and text(label) == name:
            return node
        node = node.parent
    return None


def _holds(outer: Node, inner: Node) -> bool:
    return outer.start_byte <= inner.start_byte and inner.end_byte <= outer.end_byte


def _call(site: Site, target: Target | None, reason: str = "", among: Iterable[Target] = ()) -> RefFact:
    return RefFact(
        site.rel, site.caller, target, site.line, site.line_end, "" if target else reason, site.name,
        () if target else tuple(sorted(among)), site.nameless)


def _by_definitions(read: _Read, site: Site, found: RefFact) -> RefFact:
    """A text reader says `Class.of`: the one definition of that name, or all of them to choose from."""
    if found.target is None:
        return _call(site, None, found.reason, {one for t in found.among for one in read.meant(t)})
    ends = read.meant(found.target)
    return replace(found, target=ends[0]) if len(ends) == 1 else _call(site, None, SEVERAL, ends)


def _in_template(read: _Read, file: str, site: Site, written: tuple[int, int], server: LanguageServer) -> RefFact | Outside | None:
    """What the server says where the template writes the name; None when that is no definition."""
    places = _declared(read, file, *written, server)
    if places and not any(p.file for p in places):
        return Outside.BY_SERVER
    items = [(p.file, read.places.get((p.file, p.row, p.column))) for p in places]
    found = {(origin, item.symbol.qualname) for origin, item in items if item is not None}
    if not items or any(item is None for _, item in items):
        return None
    return _call(site, next(iter(found)) if len(found) == 1 else None, SEVERAL, found)


def _component(read: _Read, file: str, tag: Site, server: LanguageServer) -> RefFact | Outside | None:
    """The component a tag of a template stands for; None when the server does not say, as for a tag of HTML."""
    # A component of an object the server knows where the script names it, and not always at the tag.
    for at in (tag.written, (tag.row, tag.column) if tag.row >= 0 else None):
        places = _declared(read, file, *at, server) if at else []
        if places and not any(p.file for p in places):
            return Outside.BY_SERVER
        found: set[Target] = set()
        for place in places:
            item = read.places.get((place.file, place.row, place.column))
            if place.file.endswith(".vue") and place.file != file:
                found.add((place.file, ""))  # a component that is a whole file
            elif item is not None:
                found.add((place.file, item.symbol.qualname))
        if len(found) == 1:
            return _call(tag, found.pop())
    return None


def _resolve(
    read: _Read, file: str, site: Site, server: LanguageServer | None,
    fallback: Fallback, receivers: Receivers | None, components: Components | None,
) -> RefFact | Outside:
    if read.global_call and (copied := read.global_call(file, site)):
        return copied
    if isinstance(receivers, PhpReceivers) and (facade := receivers.facade(file, site)):
        exact, forwarding = facade
        if forwarding.external:
            return Outside.BY_RECEIVER
        targets = {one for target in forwarding.among for one in read.meant(target)}
        if exact and len(targets) == 1 and not site.unsure:
            return _call(site, targets.pop())
        return _call(site, None, NO_ANSWER if targets else NOT_SHOWN, targets)
    named_here = site.name in read.names or site.name in read.codes[file].aliases
    if server is not None and site.written is not None and server.templates and named_here:
        if (told := _in_template(read, file, site, site.written, server)) is not None:
            return told if isinstance(told, Outside) else _by_definitions(read, site, told)
    judge = components if site.rel == USES_COMPONENT else None
    # What holds a component may show that it is a library's, whatever is called the same here.
    if judge is not None and site.holder and judge(file, site, "") is Outside.BY_RECEIVER:
        return Outside.BY_RECEIVER
    if site.method_reference and isinstance(receivers, JavaReceivers):
        verdict = receivers.judge(file, site)
        candidates = {one for t in verdict.among for one in read.meant(t)} if verdict else set()
        if len(candidates) == 1:
            return _call(site, candidates.pop())
        return _call(site, None, SEVERAL if candidates else NO_ANSWER, candidates)
    found = _look_up(read, file, site, server, fallback, receivers)
    if judge is not None and not isinstance(found, Outside) and found.target is None and found.reason == NOT_HERE:
        reason = judge(file, site, NOT_HERE)  # no such name is defined here, yet the tag may hold a value of ours
        if isinstance(reason, str) and reason != NOT_HERE:
            found = replace(found, reason=reason)
    if not isinstance(found, Outside):
        found = _by_definitions(read, site, found)
        if found.target and found.exact and isinstance(receivers, JavaReceivers):
            origin, name = found.target
            siblings = read.members.get((origin, without_types(name)), [])
            if len(siblings) > 1 and (choices := receivers.uncertain_overloads(file, site, origin, siblings)):
                return _call(site, None, SEVERAL, choices)
    if isinstance(found, Outside) or not site.unsure:
        return found
    return _call(site, None, site.unsure, (found.target,) if found.target else found.among)


def _constructor(read: _Read, found: Target) -> Target:
    """The constructor that a class of PHP writes itself, for a server that names the class at `new`."""
    file, name = found
    own = f"{name}.__construct"
    return (file, own) if any(d.symbol.qualname == own for d in read.codes[file].definitions) else found


def _look_up(
    read: _Read, file: str, site: Site, server: LanguageServer | None,
    fallback: Fallback, receivers: Receivers | None,
) -> RefFact | Outside:
    """The call as a reference, or that it certainly leaves this source."""
    # A name nobody here defines or renames cannot be a call to this source.
    if server is not None and (site.name in read.names or site.name in read.codes[file].aliases):
        places = _declared(read, file, site.row, site.column, server)
        if places and not any(p.file for p in places):
            return Outside.BY_SERVER
        if places:
            found: set[Target] = set()
            unknown = False
            for place in places:
                origin = place.file
                item = read.places.get((origin, place.row, place.column))
                if item is not None:
                    found.add((origin, item.symbol.qualname))
                elif origin in read.codes and (place.row, place.column) in read.codes[origin].imported:
                    unknown = True  # the server got no further than the import
                else:
                    return _call(site, None, NOT_A_FUNCTION if len(places) == 1 else SEVERAL)
            if site.form == "new" and len(found) == 2:  # the class and its own constructor
                found = {t for t in found if (t[0], around(t[1])) in found} or found
            if site.form == "new":
                found = {_constructor(read, one) for one in found}
            if not unknown:
                return _call(site, next(iter(found)) if len(found) == 1 else None, SEVERAL, found)
    target = fallback(file, site)
    if target is None and isinstance(receivers, JavaReceivers) and (java := receivers.fallback_call(file, site)) is not None:
        if java.external:
            return Outside.BY_RECEIVER
        if len(java.among) == 1:
            return replace(_call(site, java.among[0]), exact=False)
        return _call(site, None, SEVERAL, java.among)
    if target is None and site.name in read.names and receivers is not None:
        if isinstance(receivers, PythonReceivers) and (wired := receivers.wired_target(file, site)) is not None:
            return replace(_call(site, wired), exact=False)
        verdict = receivers.judge(file, site)
        if verdict is not None:
            if verdict.external:
                return Outside.BY_RECEIVER
            return _call(site, None, NO_ANSWER if verdict.among else NOT_SHOWN, verdict.among)
    return _call(site, target, NO_ANSWER if site.name in read.names else NOT_HERE)


def _implementations(read: _Read, server: LanguageServer) -> dict[str, list[RefFact]]:
    found: dict[str, list[RefFact]] = {}
    for file, code in read.codes.items():
        for item in code.definitions:
            if not item.abstract:
                continue
            for place in server.implementations(file, item.row, item.column):
                origin = place.file
                body = read.places.get((origin, place.row, place.column))
                if body is not None and body is not item and origin not in read.beside:
                    found.setdefault(origin, []).append(RefFact(
                        "implements", body.symbol.qualname, (file, item.symbol.qualname),
                        body.symbol.line, body.symbol.signature_end or body.symbol.line))
    return found


def _facts(
    read: _Read, files: dict[str, str], refs: dict[str, list[RefFact]], left: Mapping[str, Counter[tuple[str, Outside]]],
    tags: Mapping[str, int], symbols: Mapping[str, tuple[SymbolFact, ...]], receiver_lines: Mapping[str, tuple[int, ...]],
) -> list[FileFacts]:
    result = [FileFacts(name, error=error, broken=read.broken.get(name, ())) for name, error in read.errors.items()]
    for name, code in read.codes.items():
        shown, outside = sum(s.rel == USES_COMPONENT for s in code.sites), left[name]
        result.append(FileFacts(
            name, symbols[name], tuple(sorted(refs.get(name, []), key=lambda r: r.line)),
            line_count=files[name].count("\n") + 1, calls_read=len(code.sites) - shown,
            outside_by_server=outside["calls", Outside.BY_SERVER], outside_by_receiver=outside["calls", Outside.BY_RECEIVER],
            receiver_lines=receiver_lines[name], broken=read.broken.get(name, ()),
            components_read=shown + tags.get(name, 0),
            components_outside=outside[USES_COMPONENT, Outside.BY_SERVER] + outside[USES_COMPONENT, Outside.BY_RECEIVER]))
    return sorted(result, key=lambda f: f.path)


class _Reader:
    name = ""
    version = ""
    server = ""  # the language, as `Servers.open` names it
    asks_implementations = False
    asks_types = False  # whether the server writes the types of its language so that they can be read

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def read(self, source: str, files: dict[str, str], beside: frozenset[str] = frozenset()) -> list[FileFacts]:
        read = self._parse(files)
        read.beside = beside
        for name in read.beside & read.codes.keys():
            read.codes[name].sites, read.codes[name].tags = [], []
        server = self._servers.open(source, self.server, self._given(files)) if self._servers is not None else None
        if self.server == "java" and any(uses_lombok(parse("java", files[file])) for file in read.codes):
            message = "Lombok agent unverified. Generated members inferred from source."
            if server is not None:
                server.tell(message)
            else:
                logging.getLogger(__name__).warning("%s: %s", source, message)
        if self._servers is None or server is None:
            return self._answer(read, files, None)
        try:
            return self._answer(read, files, server)
        except ServerFailed:
            return self._answer(read, files, None)  # nothing of a failed server is kept
        finally:
            self._servers.done(server)

    def declared(self, files: dict[str, str]) -> list[FileFacts]:
        return [FileFacts(name, tuple(d.symbol for d in code.definitions)) for name, code in self._parse(files).codes.items()]

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        return []  # an import of this language names no folder

    def _given(self, files: dict[str, str]) -> dict[str, str]:
        """The files as the server gets them."""
        return files

    def _grammar(self, name: str) -> str:
        return self.server

    def _text(self, name: str, source: str) -> str:
        return source

    def _more(self, name: str, source: str, code: FileCode) -> None:
        """Adds call sites that the syntax tree of the script does not show."""

    def _parse_one(self, name: str, source: str, read: _Read) -> FileCode:
        return parse_code(name, self._text(name, source), self._grammar(name))

    def _parse(self, files: dict[str, str]) -> _Read:
        read = _Read()
        for name, source in one_by_one(sorted(files.items())):
            if self.language(name) in (None, "typescript-config"):
                continue
            if _is_generated(source):
                read.errors[name] = "generated_file"
                continue
            try:
                code = self._parse_one(name, source, read)
                self._more(name, source, code)
                read.add(name, code)
            except ParseFailed as error:
                read.errors[name] = f"parse_error: {error}"
        return read

    def language(self, rel_path: str) -> str | None:
        raise NotImplementedError

    def _fallback(self, read: _Read, files: dict[str, str]) -> Fallback:
        raise NotImplementedError

    def _receivers(self, read: _Read, files: dict[str, str]) -> Receivers | None:
        """What tells a library's call from an uncertain one, where the text can."""
        return None

    def _components(self, read: _Read, files: dict[str, str]) -> Components | None:
        """Where the language has components written as tags; asked for after `_fallback`."""
        return None

    def _answer(self, read: _Read, files: dict[str, str], server: LanguageServer | None) -> list[FileFacts]:
        fallback, receivers = self._fallback(read, files), self._receivers(read, files)
        components = self._components(read, files)
        refs = _implementations(read, server) if server and self.asks_implementations else {}
        for file, overrides in concrete(files, read.codes).items():
            if file not in read.beside:
                refs.setdefault(file, []).extend(overrides)
        left: dict[str, Counter[tuple[str, Outside]]] = {}
        tags: dict[str, int] = {}
        receiver_lines: dict[str, tuple[int, ...]] = {}
        for file, code in read.codes.items():
            made = [(s.rel, _resolve(read, file, s, server, fallback, receivers, components)) for s in code.sites]
            receiver_lines[file] = tuple(s.line for s, (rel, r) in zip(code.sites, made) if rel == "calls" and r is Outside.BY_RECEIVER)
            if server is not None and code.tags and server.templates:
                told = [(t.rel, one) for t in code.tags if (one := _component(read, file, t, server)) is not None]
                tags[file], made = len(told), made + told
            refs.setdefault(file, []).extend(r for _, r in made if isinstance(r, RefFact))
            left[file] = Counter((rel, r) for rel, r in made if isinstance(r, Outside))
        symbols = {file: tuple(d.symbol for d in code.definitions) for file, code in read.codes.items()}
        if server is not None and self.asks_types:
            differ: dict[str, list[str]] = {}
            for file, code in ((f, c) for f, c in read.codes.items() if f not in read.beside):
                symbols[file], differ[file] = typed(server, file, code.definitions, self._grammar(file))
            if said := difference(differ):
                server.tell(said)
        return _facts(read, files, refs, left, tags, symbols, receiver_lines)


class JavaCallReader(_Reader):
    name = "java-calls"
    version = f"8+{grammar_version('tree-sitter-java')}"
    server = "java"
    asks_types = True
    asks_implementations = True

    def language(self, rel_path: str) -> str | None:
        return "java" if rel_path.endswith(".java") else None

    def _fallback(self, read: _Read, files: dict[str, str]) -> Fallback:
        return lambda file, site: read.own_member(file, site) if site.form in ("bare", "self") else None

    def _receivers(self, read: _Read, files: dict[str, str]) -> Receivers:
        return JavaReceivers(read.codes, lambda name: parse("java", files[name]))


class PhpCallReader(_Reader):
    name = "php-calls"
    version = f"7+{grammar_version('tree-sitter-php')}"
    server = "php"
    asks_types = True

    def language(self, rel_path: str) -> str | None:
        return "php" if rel_path.endswith(".php") and not rel_path.endswith(".blade.php") else None

    def _fallback(self, read: _Read, files: dict[str, str]) -> Fallback:
        return lambda file, site: read.own_member(file, site) if site.form == "self" else None

    def _receivers(self, read: _Read, files: dict[str, str]) -> Receivers:
        return PhpReceivers(read.codes, lambda name: parse("php", files[name]))


def _global_target(read: _Read, function: ts_calls.Ref) -> Target | None:
    node = function.node
    path = function.file
    place = read.others.get((path, *point(node)))
    if place is None:
        holder = node.parent
        if holder != None and holder.type in ("variable_declarator", "pair"):
            name = child(holder, "name") or child(holder, "key")
        else:
            name = child(node, "name")
        if name == None:
            return None
        place = (path, *point(name))
    item = read.places.get(place)
    return (place[0], item.symbol.qualname) if item else None


def _global_calls(read: _Read, project: ts_calls.Project) -> Callable[[str, Site], RefFact | None]:
    installed: dict[str, list[tuple[Target, tuple[str, int]]]] = {}
    for name, function, site in copies(project):
        if target := _global_target(read, function):
            installed.setdefault(name, []).append((target, (site.file, line(site.node))))

    def find(file: str, site: Site) -> RefFact | None:
        options = installed.get(site.name)
        if not options or site.form != "bare" or site.rel != "calls" or site.unsure:
            return None
        root = project.modules[file].root
        end = site.column + len(site.name.encode("utf-8"))
        node = root.node.descendant_for_point_range((site.row, site.column), (site.row, end))
        if project.lookup(site.name, root.at(node)) or _own_name(node, site.name) != None:
            return None
        target, copy = options[-1]
        return replace(_call(site, target), exact=False, copy=copy, among=tuple(dict.fromkeys(t for t, _ in options)))

    return find


class TsFunctionCallReader(_Reader):
    name = "ts-function-calls"
    version = f"14+{grammar_version('tree-sitter-typescript')}+{grammar_version('tree-sitter-html')}"
    server = "typescript"
    asks_types = True
    asks_implementations = True

    def language(self, rel_path: str) -> str | None:
        return ts_calls.TsCallReader(self._servers).language(rel_path)

    def _grammar(self, name: str) -> str:
        return "typescript" if name.endswith((".ts", ".mts", ".cts")) else "tsx"

    def _more(self, name: str, source: str, code: FileCode) -> None:
        if name.endswith(".vue"):
            script, grammar = ts_calls.script_of(source)
            code.sites += vue_sites(source, parse(grammar, script), code)
            code.sites = [replace(site, nameless=()) for site in code.sites]  # the file is the component: it starts what it hands on

    def _parse_one(self, name: str, source: str, read: _Read) -> FileCode:
        script, grammar = ts_calls.script_of(source) if name.endswith(".vue") else (source, self._grammar(name))
        root, broken = (parse(grammar, script), ()) if name.endswith(".vue") else recover_ts(grammar, script)
        if broken:
            read.broken[name] = broken
            if not any(n.type not in ("empty_statement", "comment") for n in root.named_children):
                raise ParseFailed("syntax error")
        code = syntax_code(root, grammar=grammar)
        read.roots[name] = root
        return code

    def _project(self, read: _Read, files: dict[str, str]) -> ts_calls.Project:
        project = ts_calls.Project()
        for name in read.codes:
            project.load(name, read.roots[name])
        return project

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        return list(self._project(self._parse(files), files).imports_below(folders))

    def _receivers(self, read: _Read, files: dict[str, str]) -> Receivers:
        project = self._project(read, files)
        return TsReceivers(read.codes, lambda name: project.modules[name].root.node, files, project)

    def _fallback(self, read: _Read, files: dict[str, str]) -> Fallback:
        project = self._project(read, files)
        self._followed = project  # for `_components`, which follows names in the same way
        read.global_call = _global_calls(read, project)

        def answer(file: str, site: Site) -> Target | None:
            if site.form == "self":
                return read.own_member(file, site)
            if site.form == "other":
                return None
            root = project.modules[file].root
            end = site.column + len(site.name.encode("utf-8"))
            at = root.at(root.node.descendant_for_point_range((site.row, site.column), (site.row, end)))
            found, given = project.resolve(site.name, at), 0
            if (own := _own_name(at.node, site.name)) is not None and (
                    found is None or found.ref is not None and not _holds(own, found.ref.node)):
                place = read.others.get((file, *point(required(own, "name"))), ("", 0, 0))
                return (file, read.places[place].symbol.qualname) if place in read.places else None
            while found is not None and found.kind == "var" and found.ref is not None:
                inside = within(found.ref.node, names_around(found.ref.node))
                if inside is not None and inside.type in FUNCTIONS:
                    place = read.others.get((found.ref.file, *point(inside)), ("", 0, 0))
                    return (place[0], read.places[place].symbol.qualname) if place in read.places else None
                given += 1
                if inside is None or inside.type != "identifier" or given > _MOST_WRAPPED:
                    return None
                found = project.resolve(text(inside), found.ref.at(inside))
            if found is None or found.kind not in ("func", "class") or found.ref is None:
                return None
            node = found.ref.node
            label = node.child_by_field_name("name")
            if label is None and node.parent is not None and node.parent.type == "variable_declarator":
                label = node.parent.child_by_field_name("name")
            item = read.places.get((found.ref.file, *point(label))) if label is not None else None
            return (found.ref.file, item.symbol.qualname) if item is not None else None

        return answer

    def _components(self, read: _Read, files: dict[str, str]) -> Components:
        project = self._followed
        folders: set[str] = set()  # what a specifier without a dot may begin with and still mean this source
        for name in read.codes:
            folders.update(name.rsplit(".", 1)[0].split("/"))

        def judge(file: str, site: Site, reason: str) -> str | Outside:
            """With `reason` NOT_HERE: that, when the text shows the tag to be a library's, else why it is open.
            With no reason, for a component of an object: whether what holds it is a library's or React's."""
            root = project.modules[file].root
            at = root.at(root.node.descendant_for_point_range((site.row, site.column), (site.row, site.column + 1)))
            name = site.holder.partition(".")[0] if site.holder else site.name
            bound = project.lookup(name, at)
            imported = bound is not None and bound.kind == "import"
            of_library = False
            if imported and bound is not None and not bound.source.startswith(_OWN_FILES):
                package = bound.source.partition("/")[0]
                of_library = package in _REACT or package.lstrip("@") not in folders
            if not reason:
                if of_library:
                    return Outside.BY_RECEIVER
                if site.name in _OF_CONTEXT and site.holder == name:
                    value = project.resolve(name, at)
                    if value is not None and value.kind == "var" and value.ref is not None \
                            and is_context(value.ref.node, names_around(value.ref.node)):
                        return Outside.BY_RECEIVER
                return ""
            if of_library or bound is None:  # a name that nothing in the file binds is of the program around it
                return NOT_HERE
            return NO_ANSWER if imported else NOT_A_FUNCTION

        return judge


_NO_SOURCE = Source(name="", kind="", location="")  # for the analyzer on `ast`, whose files are at hand


class PythonCallReader(_Reader):
    name = "python-calls"
    version = "6"
    server = "python"

    def language(self, rel_path: str) -> str | None:
        return "python" if rel_path.endswith(".py") else None

    def _fallback(self, read: _Read, files: dict[str, str]) -> Fallback:
        """The analyzer on `ast`; it reports a call by its lines, so a line with two answers has none."""
        from gungye_wiki.adapters.analyzer.python_ast import PythonAstAnalyzer

        certain: dict[tuple[str, str, int, int], set[Target]] = {}
        own = [name for name in read.codes if name not in read.beside]
        for facts in PythonAstAnalyzer(_Given(files)).analyze(_NO_SOURCE, "", own):
            for ref in facts.refs:
                if ref.rel == "calls" and ref.target is not None:
                    certain.setdefault((facts.path, ref.from_qualname, ref.line, ref.line_end), set()).add(ref.target)
        beside: dict[tuple[str, str, int, int], list[str]] = {}
        for file, code in read.codes.items():
            for site in code.sites:
                beside.setdefault((file, site.caller, site.line, site.line_end), []).append(site.name)

        def answer(file: str, site: Site) -> Target | None:
            key = file, site.caller, site.line, site.line_end
            found, names = certain.get(key, set()), beside[key]
            if len(names) > 1:
                found = {t for t in found if last(t[1]) == site.name}
            return next(iter(found)) if len(found) == 1 and names.count(site.name) == 1 else None

        return answer

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        from gungye_wiki.adapters.analyzer.python_ast import PythonAstAnalyzer

        own = [name for name in files if self.language(name)]
        return list(PythonAstAnalyzer(_Given(files)).imports_below(_NO_SOURCE, "", own, folders))

    def _receivers(self, read: _Read, files: dict[str, str]) -> Receivers:
        from gungye_wiki.adapters.analyzer.python_ast import _Source

        modules = _Source(_Given(files), _NO_SOURCE, "")
        return PythonReceivers(read.codes, lambda name: ast.parse(files[name]), files, modules.resolve)


class _Given:
    """The files at hand, as the analyzer on `ast` asks for them."""

    name = "given"

    def __init__(self, files: dict[str, str]) -> None:
        self._files = files

    def list_files(self, src: Source, sha: str) -> list[str]:
        return list(self._files)

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        return self._files[rel_path]


class AngularTemplateReader(_Reader):
    """Calls written in templates, to the methods of their component and what those reach."""

    name = "angular-templates"
    version = f"2+{grammar_version('tree-sitter-typescript')}+{grammar_version('tree-sitter-html')}"
    server = "angular"

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".html"):
            return "html"
        return "typescript" if rel_path.endswith(".ts") and not rel_path.endswith((".d.ts", ".spec.ts")) else None

    def read(self, source: str, files: dict[str, str], beside: frozenset[str] = frozenset()) -> list[FileFacts]:
        if not any("@Component" in text for name, text in files.items() if name.endswith(".ts") and name not in beside):
            return []
        return super().read(source, files, beside)

    def _given(self, files: dict[str, str]) -> dict[str, str]:
        given = {}
        for name, source in files.items():
            if name.endswith(".ts") and "@angular/core" in source:
                try:
                    source = template_server_text(source, parse("typescript", source))
                except ParseFailed:
                    continue
            given[name] = source
        return given

    def _parse(self, files: dict[str, str]) -> _Read:
        """Definitions of the scripts, but the calls of the templates only."""
        read = _Read()
        self._of: dict[str, list[Component]] = {}
        for name, source in one_by_one(sorted(files.items())):
            if self.language(name) != "typescript" or _is_generated(source):
                continue
            try:
                code = parse_code(name, source, "typescript")
                found = components(name, source, parse("typescript", source)) if "@Component" in source else []
            except ParseFailed:
                continue  # reported by the reader of the scripts
            code.sites = []
            for item in found:
                if item.template_file:
                    self._of.setdefault(item.template_file, []).append(item)
                else:
                    self._of.setdefault(name, []).append(item)
                    code.sites += template_sites(item.template, source, item.start, item.name)
            read.add(name, code)
        for name, source in one_by_one(sorted(files.items())):
            if name in self._of and name.endswith(".html") and not _is_generated(source):
                read.add(name, FileCode(sites=template_sites(source, source, 0, "")))
        return read

    def _fallback(self, read: _Read, files: dict[str, str]) -> Fallback:
        def answer(file: str, site: Site) -> Target | None:
            owners = [c for c in self._of[file] if c.template_file or c.name == site.caller]
            if site.form == "other" or len(owners) != 1:
                return None
            target = owners[0].file, f"{owners[0].name}.{site.name}"
            found = read.members.get(target)
            return target if found and found[0].symbol.kind == "function" else None

        return answer

    def _answer(self, read: _Read, files: dict[str, str], server: LanguageServer | None) -> list[FileFacts]:
        facts = super()._answer(read, files, server)
        return [replace(f, symbols=()) for f in facts if f.refs or f.calls_read]


def _luau_parsed(files: Mapping[str, str]) -> tuple[dict[str, luau_calls.Parsed], dict[str, str]]:
    parsed, errors = {}, {}
    for file, source in sorted(files.items()):
        if file.lower().endswith(luau_calls.LUAU_ENDINGS):
            try:
                parsed[file] = luau_calls.parse_luau(source)
            except luau_calls.LuauLimit as error:
                errors[file] = f"parse_error: Luau {error} limit"
    return parsed, errors


class _LuauIndex:
    def __init__(self, parsed: Mapping[str, luau_calls.Parsed], server: LanguageServer | None) -> None:
        self.names: dict[str, dict[str, list[SymbolFact]]] = {}
        self.rows: dict[tuple[str, int], list[tuple[str, int]]] = {}
        self.positions: dict[Target, tuple[int, int]] = {}
        self.symbols: dict[str, tuple[SymbolFact, ...]] = {}
        for file, code in parsed.items():
            symbols = self.names[file] = {}
            for symbol, token in zip(code.symbols, code.declarations):
                symbols.setdefault(symbol.qualname, []).append(symbol)
                self.rows.setdefault((file, token.row), []).append((symbol.qualname, token.column))
                self.positions[(file, symbol.qualname)] = (token.row, token.column)
            if server is not None:
                pending = list(server.symbols(file))
                while pending:
                    record = pending.pop()
                    pending.extend(record.children)
                    if record.kind not in {6, 12}:
                        continue
                    hits = [name for name, _ in self.rows.get((file, record.row), ()) if last(name) == last(record.name)]
                    if len(hits) == 1:
                        name = hits[0]
                        if len(symbols[name]) == 1:
                            symbols[name] = [replace(symbols[name][0], line_end=record.end_row + 1)]
                    elif not hits and record.name and record.name not in symbols:
                        kind = "method" if record.kind == 6 else "function"
                        symbols[record.name] = [SymbolFact(kind, record.name, record.row + 1, record.end_row + 1)]
                        self.rows.setdefault((file, record.row), []).append((record.name, -1))
            self.symbols[file] = tuple(sorted((s for group in symbols.values() for s in group), key=lambda s: s.line))

    def at(self, place: Place, name: str) -> Target | None:
        row = self.rows.get((place.file, place.row), ())
        exact = {qualname for qualname, column in row if column == place.column}
        named = exact or {qualname for qualname, _ in row if last(qualname) == name}
        return (place.file, next(iter(named))) if len(named) == 1 else None

    def has(self, file: str, name: str) -> bool:
        return len(self.names.get(file, {}).get(name, ())) == 1


class _LuauEdges:
    def __init__(self, files: Mapping[str, str], parsed: Mapping[str, luau_calls.Parsed], server: LanguageServer | None) -> None:
        self.parsed, self.server = parsed, server
        self.index = _LuauIndex(parsed, server)
        self.modules = Modules(files)
        self._references: dict[Target, set[tuple[str, int, int]]] = {}

    def roblox_declaration(self, file: str, site: luau_calls.Site, member: str) -> str:
        if self.server is None:
            return ""
        token = site.signal or site.name
        places = self.server.definition(file, token.row, token.column)
        if isinstance(self.server, ServerSession) and (not places or all(not place.file for place in places)):
            # The shared Place mapping drops URIs outside the workspace, including this bundled stub.
            places = _roblox_places(self.server, file, token)
        if not places or any(place.file != str(_ROBLOX_STUB) for place in places):
            return ""
        classes = {_roblox_class(place.row, member) for place in places}
        return next(iter(classes)) if len(classes) == 1 else ""

    def _static(self, file: str, site: luau_calls.Site) -> Target | None:
        name, receiver = site.name.value, site.receiver
        if receiver and receiver[0] == "@require":
            module, members = luau_calls.required_module(receiver)
            path = self.modules.resolve(file, module)
            if path in self.parsed and (export := self.parsed[path].exported):
                qualname = ".".join((*export, *members, name))
                if self.index.has(path, qualname):
                    return path, qualname
        elif receiver:
            qualname = ".".join((*luau_calls.named_chain(receiver), name))
            if self.index.has(file, qualname):
                return file, qualname
        else:
            parent = site.caller
            while parent:
                qualname = f"{parent}.{name}"
                if self.index.has(file, qualname):
                    return file, qualname
                parent = parent.rpartition(".")[0]
            if self.index.has(file, name):
                return file, name
        return None

    def _called(self, file: str, site: luau_calls.Site) -> tuple[Target | None, bool]:
        name, row, column = site.name.value, site.name.row, site.name.column
        if self.server is None:
            return self._static(file, site), False
        places = self.server.definition(file, row, column)
        hits = {target for place in places if (target := self.index.at(place, name)) is not None}
        if len(hits) == 1:
            return next(iter(hits)), False
        if places:
            return None, all(not place.file for place in places)
        static = self._static(file, site)
        if static is not None and (position := self.index.positions.get(static)) is not None:
            if static not in self._references:
                self._references[static] = {(p.file, p.row, p.column) for p in self.server.references(static[0], *position)}
            if (file, row, column) in self._references[static]:
                return static, False
        return static, False

    def file(self, file: str, code: luau_calls.Parsed, beside: frozenset[str],
             symbols: list[SymbolFact], resources: list[RefFact]) -> FileFacts:
        refs = list(resources)
        outside = 0
        if file not in beside:
            for site in code.sites:
                if site.access:
                    continue
                name, line, end = site.name.value, site.name.row + 1, site.end_row + 1
                if site.requires:
                    path = self.modules.resolve(file, site.arg)
                    refs.append(RefFact("imports", site.caller, (path, "") if path else None, line, end,
                                        "" if path else NOT_HERE, name=name))
                    continue
                target, leaves = self._called(file, site)
                outside += leaves
                if not leaves:
                    refs.append(RefFact("calls", site.caller, target, line, end, "" if target else NO_ANSWER, name=name))
        return FileFacts(
            file, (*self.index.symbols[file], *symbols), tuple(refs), line_count=code.lines,
            calls_read=outside + sum(ref.rel == "calls" for ref in refs), outside_by_server=outside,
        )


_ROBLOX_STUB = Path(__file__).resolve().parents[1] / "lsp" / "stubs" / "luau" / "roblox.d.luau"


def _roblox_places(server: ServerSession, file: str, token: luau_calls.Token) -> list[Place]:
    result = server.client.request("textDocument/definition", {
        "textDocument": {"uri": server.space.uri(file)},
        "position": server.space.to_server(file, token.row, token.column),
    })
    places = result if isinstance(result, list) else [result] if result else []
    found = []
    for place in places:
        uri = place.get("targetUri") or place.get("uri")
        span = place.get("targetSelectionRange") or place.get("range")
        if uri != _ROBLOX_STUB.as_uri() or span is None:
            return []
        position = span["start"]
        found.append(Place(str(_ROBLOX_STUB), position["line"], position["character"], position["character"]))
    return found


def _roblox_class(row: int, member: str) -> str:
    lines = _ROBLOX_STUB.read_text(encoding="utf-8").splitlines()
    if not 0 <= row < len(lines):
        return ""
    declaration = lines[row].strip().removeprefix("function ")
    if not declaration.startswith((member + "(", member + ":")):
        return ""
    for line in reversed(lines[:row]):
        if line.startswith("declare class "):
            return line.split()[2]
        if line == "end":
            break
    return ""


def _embedded_target(target: Target, scripts: Mapping[str, EmbeddedScript]) -> Target:
    path, name = target
    script = scripts.get(path)
    return (script.path, f"{script.instance}.{name}" if name else script.instance) if script else target


def _add_embedded(base: FileFacts, file: FileFacts, script: EmbeddedScript, all_scripts: Mapping[str, EmbeddedScript]) -> FileFacts:
    symbols, refs = list(base.symbols), list(base.refs)
    offset = script.offset
    for symbol in file.symbols:
        name = f"{script.instance}.{symbol.qualname}"
        line = symbol.line + offset
        symbols.append(replace(
            symbol, qualname=name, line=line, line_end=symbol.line_end + offset,
            signature_end=symbol.signature_end + offset if symbol.signature_end else 0,
        ))
        refs.append(RefFact(USES_COMPONENT, script.instance, (script.path, name), line, line))
    for ref in file.refs:
        target = _embedded_target(ref.target, all_scripts) if ref.target else None
        caller = f"{script.instance}.{ref.from_qualname}" if ref.from_qualname else script.instance
        relation = ref.rel
        if relation == "imports" and target:
            if target[1]:
                relation = USES_COMPONENT
            else:
                caller = ""
        refs.append(replace(
            ref, rel=relation, from_qualname=caller, target=target, line=ref.line + offset, line_end=ref.line_end + offset,
            among=tuple(_embedded_target(target, all_scripts) for target in ref.among),
        ))
    return replace(
        base, symbols=tuple(symbols), refs=tuple(refs), calls_read=base.calls_read + file.calls_read,
        components_read=sum(ref.rel == USES_COMPONENT for ref in refs),
    )


def _embedded(
    graph: dict[str, FileFacts], scripts: Mapping[str, EmbeddedScript], maps: Mapping[str, str], beside: frozenset[str],
) -> None:
    if not scripts:
        return
    files = {path: script.source for path, script in scripts.items()}
    parsed, errors = _luau_parsed(files)
    edges = _LuauEdges({**files, **maps}, parsed, None)
    outside = frozenset(path for path, script in scripts.items() if script.path in beside)
    symbols, refs = roblox_facts(parsed, outside, edges.modules, edges.roblox_declaration)
    for name, code in parsed.items():
        script = scripts[name]
        found = edges.file(name, code, outside, symbols.get(name, []), refs.get(name, []))
        graph[script.path] = _add_embedded(graph[script.path], found, script, scripts)
    for path in errors:
        script = scripts[path]
        base = graph[script.path]
        graph[script.path] = replace(base, broken=(*base.broken, (script.offset + 1, script.offset + 1)))


def _roblox_projects(files: Mapping[str, str], beside: frozenset[str]) -> list[FileFacts]:
    graph: dict[str, FileFacts] = {}
    scripts: dict[str, EmbeddedScript] = {}
    maps = {}
    for path, text in files.items():
        language = asset_language(path)
        if language in ASSET_LANGUAGES:
            graph[path], found, sourcemap = asset_facts(path, text)
            scripts.update(found)
            if sourcemap:
                maps[f"{path}/{SOURCEMAP}"] = sourcemap
        elif language == MANIFEST_LANGUAGE:
            graph[path] = manifest_facts(path, text, files)
    _embedded(graph, scripts, maps, beside)
    return list(graph.values())


class LuauCallReader:
    name = "luau-calls"
    version = "4"
    server = "luau"

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        if rel_path.lower().endswith(luau_calls.LUAU_ENDINGS):
            return "luau"
        if project_file(rel_path) or posixpath.basename(rel_path) == SOURCEMAP:
            return "rojo"
        return asset_language(rel_path)

    def declared(self, files: dict[str, str]) -> list[FileFacts]:
        parsed, errors = _luau_parsed(files)
        return [
            *(FileFacts(path, tuple(code.symbols), line_count=code.lines) for path, code in parsed.items()),
            *(FileFacts(path, error=error) for path, error in errors.items()),
        ]

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        parsed, _ = _luau_parsed(files)
        modules = Modules(files)
        return [
            (file, site.name.row + 1, folder)
            for file, code in parsed.items() for site in code.sites
            if site.requires and (target := modules.resolve(file, site.arg))
            for folder in folders if target.startswith(folder.rstrip("/") + "/")
        ]

    def read(self, source: str, files: dict[str, str], beside: frozenset[str] = frozenset()) -> list[FileFacts]:
        indexed = wally_roots(files)
        files = {path: text for path, text in files.items() if not vendor_path(path, indexed)}
        parsed, errors = _luau_parsed(files)
        projects = _roblox_projects(files, beside)
        failed = [FileFacts(path, error=error) for path, error in errors.items()]
        if not parsed:
            return [*projects, *failed]

        def answer(server: LanguageServer | None) -> list[FileFacts]:
            edges = _LuauEdges(files, parsed, server)
            symbols, refs = roblox_facts(parsed, beside, edges.modules, edges.roblox_declaration)
            return [edges.file(file, code, beside, symbols.get(file, []), refs.get(file, [])) for file, code in parsed.items()]

        given = {file: project_text(text) for file, text in files.items() if file in parsed or self.language(file) == "rojo"}
        return [*projects, *failed, *with_server(self._servers, source, self.server, given, answer)]


READERS = (
    JavaCallReader, TsFunctionCallReader, AngularTemplateReader, PhpCallReader, PythonCallReader, CSharpCallReader, LuauCallReader,
    ServerTemplateCallReader,
)
