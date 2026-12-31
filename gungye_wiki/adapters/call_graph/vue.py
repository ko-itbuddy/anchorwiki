"""Vue templates: the calls and event handlers written in them.

A template can name what `<script setup>` declares at its top, the `methods` of the component,
and what `setup()` returns. Each use is looked up where the script declares that name, so the
language server needs no knowledge of templates.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right

from gungye_wiki.adapters.call_graph.markup import (
    Expression, Scope, Shown, Tag, Use, calls_in, line_starts, markup, parameters, piece, split_at, widened)
from gungye_wiki.adapters.call_graph.sites import FileCode, Site
from gungye_wiki.adapters.route_map.syntax import Node, named, point, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.code_facts import USES_COMPONENT

NOT_CERTAIN = "not certain what the template names"
# Vue closes a tag only where it is written; of HTML it keeps the tags without content, in small letters.
_EMPTY = frozenset("area base br col embed hr img input link meta param source track wbr".split())
Known = dict[str, tuple[int, int, str, str]]  # name -> row, column, form, owner


def _object(node: Node | None) -> Node | None:
    """`{..}` itself, or the one handed to `defineComponent({..})`."""
    if node is not None and node.type == "call_expression" and text(child(node, "function")) in (
            "defineComponent", "Vue.extend"):
        node = next(iter(named(child(node, "arguments"))), None)
    return node if node is not None and node.type == "object" else None


def _member(holder: Node, name: str) -> Node | None:
    for one in named(holder):
        label = child(one, "key") or child(one, "name")  # neither in `...others`
        if label is not None and text(label) == name:
            return one
    return None


def _known(setup_script: bool, root: Node, code: FileCode) -> Known:
    places = {(d.row, d.column): d for d in code.definitions}
    found: Known = {}
    if setup_script:
        for node in named(root):
            if node.type == "import_statement":
                for part in walk(node):
                    if part.type == "identifier":
                        found[text(part)] = (*point(part), "bare", "")
            for one in named(node) if node.type in ("lexical_declaration", "variable_declaration") else [node]:
                label = child(one, "name")
                if label is not None and label.type == "identifier":
                    found[text(label)] = (*point(label), "bare", "")
    for node in named(root):
        options = _object(child(node, "value") or next(iter(named(node)), None)) if node.type == "export_statement" else None
        if options is None or all(n.type != "default" for n in node.children):
            continue
        methods, setup = _member(options, "methods"), _member(options, "setup")
        held = child(methods, "value") if methods is not None else None
        for one in named(held) if held is not None and held.type == "object" else ():
            label = child(one, "key") or child(one, "name")
            if label is not None and point(label) in places:
                found[text(label)] = (*point(label), "self", "methods")
        for name in _returned(setup) if setup is not None else ():
            own = [d for d in code.definitions if d.symbol.qualname == f"setup.{name}"]
            if len(own) == 1:
                found[name] = (own[0].row, own[0].column, "self", "setup")
    return found


def _returned(setup: Node) -> list[str]:
    """Names that the only `return {..}` of `setup()` hands over as they are."""
    body = child(setup, "body")
    ends = [n for n in named(body) if n.type == "return_statement"] if body is not None else []
    given = next(iter(named(ends[0])), None) if len(ends) == 1 else None
    return [text(n) for n in named(given) if n.type == "shorthand_property_identifier"] \
        if given is not None and given.type == "object" else []


def _shown(data: bytes, at: int, end: int) -> Shown | None:
    start = data.find(b"{{", at, end)
    stop = data.find(b"}}", start + 2) if start >= 0 else -1
    return Shown("shown", start, start + 2, stop, stop + 2) if stop >= 0 else None


def _of_tag(tag: Tag, scope: Scope) -> tuple[Scope, list[Use]]:
    """The names that hold inside the tag, and the calls of its attributes."""
    own, slot, uses = Scope(scope), set(), []
    given = [(name, value) for name, value in tag.attributes if value is not None]
    for name, value in given:
        if name == "v-for" and (parts := split_at(value, ("in", "of"))) is not None:
            names, defaults = parameters(parts[0])
            own.names |= names
            uses += [*defaults.calls(scope), *calls_in(parts[1], scope)]
        elif name == "slot-scope":
            names, defaults = parameters(value)
            own.names |= names
            uses += defaults.calls(scope)
    for name, value in given:
        if name.startswith(("#", "v-slot")):
            names, defaults = parameters(value)
            slot |= names
            uses += defaults.calls(own)
        elif name.startswith(("@", "v-on")):
            read = Expression(value, statements=True)
            whole = read.handler(own)
            uses += read.calls(own, filters=True) if whole is None else [whole]
        elif name.startswith((":", ".", "v-")) and name != "v-for":
            uses += calls_in(value, own, filters=True)
    return Scope(own, slot), uses


def _spellings(tag: str) -> tuple[str, str, str]:
    """The names a tag may have in the script: `the-box`, `theBox`, `TheBox`."""
    first, *rest = tag.split("-")
    camel = first + "".join(part[:1].upper() + part[1:] for part in rest)
    return tag, camel, camel[:1].upper() + camel[1:]


def _registered(root: Node) -> dict[str, tuple[int, int]]:
    """`components: {..}` of the component: name -> where the script names its value, at the import when there is one."""
    found: dict[str, tuple[int, int]] = {}
    imports = {text(part): tuple(part.start_point) for node in named(root) if node.type == "import_statement"
               for part in walk(node) if part.type == "identifier"}
    for node in named(root):
        options = _object(child(node, "value") or next(iter(named(node)), None)) if node.type == "export_statement" else None
        member = _member(options, "components") if options is not None else None
        held = child(member, "value") if member is not None else None
        for one in named(held) if held is not None and held.type == "object" else ():
            label, value = child(one, "key") or one, child(one, "value") or one
            found[text(label).strip("'\"")] = imports.get(text(value), tuple(value.start_point))
    return found


def _uses(data: bytes) -> tuple[bool, list[Use], list[tuple[str, int]]]:
    """(the file has a `<script setup>`, calls and handlers of its template, its tags with the place of their names)."""
    setup, done = False, False
    uses: list[Use] = []
    tags: list[tuple[str, int]] = []
    around: list[Scope | None] = []
    scope: Scope | None = None  # None outside the template, and where `v-pre` keeps the text as it is
    for what, one in markup(data, _shown, _EMPTY):
        if isinstance(one, Shown):
            if scope is not None:
                uses += calls_in(piece(data, one.begin, one.end), scope, filters=True)
        elif isinstance(one, Tag):
            inner, names = scope, dict(one.attributes)
            if not around and one.name == "script":
                setup = setup or "setup" in names
            elif not around and one.name == "template" and not done:
                done = True
                language = names.get("lang")
                inner = Scope() if language is None or language.data == b"html" else None
            elif scope is not None and "v-pre" in names:
                inner = None
            elif scope is not None:
                tags.append((one.name, one.at))
                inner, found = _of_tag(one, scope)
                uses += found
            if not one.empty:
                around.append(scope)
                scope = inner
        elif what == "close":
            scope = around.pop()
    return setup, uses, tags


def vue_sites(source: str, root: Node, code: FileCode) -> list[Site]:
    data = source.encode("utf-8")
    wide, blanks = widened(data)
    setup, uses, tags = _uses(wide)
    known, starts = _known(setup, root, code), line_starts(data)
    sites: dict[int, Site] = {}
    for use in uses:
        at = use.at - bisect_left(blanks, use.at)
        line = bisect_right(starts, at)
        written = (line - 1, at - starts[line - 1]) if data.startswith(use.name.encode("utf-8"), at) else None
        if use.form == "bare" and use.sure and use.name in known:
            row, column, form, owner = known[use.name]
            sites[at] = Site(use.name, row, column, line, line, "", owner, form, written=written)
        else:
            sites[at] = Site(use.name, line - 1, 0, line, line, "", "", "other", NOT_CERTAIN, written=written)
    bound = {name: (row, column) for name, (row, column, _, _) in known.items()} | _registered(root)
    code.tags = []
    for name, use_at in tags:
        at = use_at - bisect_left(blanks, use_at)
        line = bisect_right(starts, at)
        own = name != name.lower() or "-" in name  # written as no tag of HTML is
        script = next((bound[one] for one in _spellings(name) if one in bound), None)
        if own or script is not None:
            row, column = script if own and script is not None else (-1, -1)
            code.tags.append(Site(name, row, column, line, line, "", "", "other", rel=USES_COMPONENT,
                                  written=(line - 1, at - starts[line - 1])))
    return [sites[at] for at in sorted(sites)]
