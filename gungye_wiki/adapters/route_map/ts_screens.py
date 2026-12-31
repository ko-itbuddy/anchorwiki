"""The words on a screen: titles, and the text of its buttons.

The words of every button find the file. A text belongs to a request only when the button is known to start this one request and no other.
Words that the program puts together while it runs are left out, never guessed.
"""

from __future__ import annotations

import html
from collections.abc import Hashable, Iterable, Iterator, Mapping
from typing import Any, NamedTuple

from gungye_wiki.adapters.route_map.syntax import Node, lines, named, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, _arguments, _function, _string, _unwrap
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.route_map import Screen

Ident = tuple[str, int, int]

_PRESSES = ("onClick", "onPress", "onLongPress")
_WORTH_READING = (b"<h1", b"<h2", b"onSubmit", *(name.encode() for name in _PRESSES))
_TITLES = ("h1", "h2")
_BUTTONS = ("button", "a", "input", "Pressable", "TouchableOpacity", "TouchableHighlight", "TouchableWithoutFeedback")
_BUTTON_ENDS = ("Button", "Btn", "Link")
_NO_WORDS = ("svg", "style", "script")
_ELEMENTS = ("jsx_element", "jsx_self_closing_element", "jsx_fragment")
_LONGEST = 80  # a longer text is not what a button or a title says


class Run(NamedTuple):
    """One thing that a template gives an event: the names it calls, or the one name it only is."""

    only_a_name: bool
    names: tuple[str, ...]


class TemplateButton(NamedTuple):
    """A button of a template that is read apart from its script, which declares the names."""

    file: str
    words: str
    runs: tuple[Run, ...]


def _literal(node: Node) -> str | None:
    """The text of a string that is written out; None when it is put together."""
    node = _unwrap(node)
    if node.type == "string":
        return html.unescape(_string(node))
    if node.type == "template_string" and all(c.type == "string_fragment" for c in named(node)):
        return text(node)[1:-1]
    return None


def _opening(element: Node) -> Node:
    return child(element, "open_tag") or element


def _tag(element: Node) -> str:
    name = child(_opening(element), "name")
    return text(name) if name is not None else ""


def _attributes(element: Node) -> tuple[dict[str, Node | None], bool]:
    """(attributes by name, whether something unknown is spread over them)."""
    found: dict[str, Node | None] = {}
    unknown = False
    for item in named(_opening(element)):
        if item.type == "jsx_attribute":
            name, *value = named(item)
            found[text(name)] = value[0] if value else None
        elif item.type == "jsx_expression":
            unknown = bool(found)  # what is written after it wins
    return found, unknown


def _given(value: Node | None) -> Node | None:
    """The expression an attribute is given: `{save}` or `"Save"`."""
    if value is None or value.type != "jsx_expression":
        return value
    return next(iter(named(value)), None)


def _written(element: Node) -> str | None:
    """Everything the element shows, None when a part is only known while the program runs."""
    if _tag(element) in _NO_WORDS:
        return ""
    found = []
    for part in named(element):
        if part.type in _ELEMENTS:
            words = _written(part)
        elif part.type == "jsx_expression":
            inside = _given(part)
            words = "" if inside is None else _literal(inside)
        elif part.type in ("jsx_text", "html_character_reference"):
            words = html.unescape(text(part))
        else:
            continue  # the tags themselves
        if words is None:
            return None
        found.append(words)
    return "".join(found)


def _short(words: str | None) -> str:
    kept = " ".join((words or "").split())
    return kept if len(kept) <= _LONGEST else ""


def _label(element: Node, attributes: Mapping[str, Node | None]) -> str:
    words = _written(element)
    if words is None or words.strip():
        return _short(words)
    for name in ("value", "aria-label", "accessibilityLabel", "title"):
        if (given := _given(attributes.get(name))) is not None and name in (
            ("value",) if _tag(element) == "input" else ("aria-label", "accessibilityLabel", "title")
        ):
            return _short(_literal(given))
    return ""


class ScreenWords:
    """`sent` has the call expressions that send something, with what each of them sends."""

    def __init__(self, project: Project, sent: Mapping[Ident, Iterable[Hashable]]) -> None:
        self.project, self.sent = project, sent
        self._steps: dict[Ident, tuple[set[tuple[Ident, Hashable]], list[Ref]]] = {}

    def _elements(self) -> Iterator[Ref]:
        for name, module in self.project.modules.items():
            root = module.root
            if not is_test_file(name) and any(sign in (root.node.text or b"") for sign in _WORTH_READING):
                yield from (root.at(n) for n in walk(root.node) if n.type in _ELEMENTS)

    def _function(self, at: Ref) -> Ref | None:
        """The function an expression names, also inside `useCallback` and as `this.name` of a component."""
        node = _unwrap(at.node)
        if (found := self.project.function_of(at.at(node))) is not None:
            return found
        if node.type == "member_expression" and required(node, "object").type == "this":
            method = (self._methods(at.file) or {}).get(text(required(node, "property")))
            return self.project.function_of(method) if method is not None else None
        if node.type == "identifier":
            symbol = self.project.resolve(text(node), at.at(node))
            if symbol is None or symbol.kind != "var" or symbol.ref is None:
                return None
            at, node = symbol.ref, _unwrap(symbol.ref.node)
        if node.type != "call_expression" or not (given := _arguments(node)):
            return None
        function = _function(node)
        if function is None or text(function).rpartition(".")[2] != "useCallback":
            return None
        return self.project.function_of(at.at(given[0]))

    def _step(self, function: Ref) -> tuple[set[tuple[Ident, Hashable]], list[Ref]]:
        """What a function sends itself, and the functions it calls or hands over to be called."""
        if function.ident in self._steps:
            return self._steps[function.ident]
        sends: set[tuple[Ident, Hashable]] = set()
        leads: list[Ref] = []
        for node in walk(function.node):
            if node.type != "call_expression":
                continue
            at = function.at(node)
            sends |= {(at.ident, item) for item in self.sent.get(at.ident, ())}
            names = [_function(node)]
            for given in _arguments(node):
                names += [child(e, "value") or e for e in named(given)] if given.type == "object" else [given]
            leads += [
                found for name in names
                if name is not None and name.type in ("identifier", "member_expression", "shorthand_property_identifier")
                and (found := self._function(at.at(name))) is not None
            ]
        self._steps[function.ident] = sends, leads
        return sends, leads

    def _starts(self, functions: list[Ref]) -> set[tuple[Ident, Hashable]]:
        """What the functions send, directly or through others; two are as good as all."""
        found: set[tuple[Ident, Hashable]] = set()
        seen: set[Ident] = set()
        while functions and len(found) < 2:
            function = functions.pop()
            if function.ident not in seen:
                seen.add(function.ident)
                sends, leads = self._step(function)
                found |= sends
                functions = [*functions, *leads]
        return found

    def _submits(self, button: Ref, attributes: Mapping[str, Node | None]) -> tuple[Ref | None, bool]:
        """(what the form around the button is given to call, whether that is certain)."""
        form = button.node.parent
        while form is not None and not (form.type == "jsx_element" and _tag(form).endswith(("form", "Form"))):
            form = form.parent
        if form is None or _tag(button.node) == "a":
            return None, True
        given = _given(attributes.get("type"))
        kind = _literal(given) if given is not None else "submit" if _tag(button.node) == "button" else ""
        if kind != "submit":
            return None, kind is not None
        around, unknown = _attributes(form)
        handler = _given(around.get("onSubmit"))
        return (button.at(handler) if handler is not None else None), not unknown

    def _handlers(self, button: Ref) -> list[Ref]:
        """The functions a click or a press calls; empty when one of them is not known."""
        attributes, unknown = _attributes(button.node)
        submits, certain = self._submits(button, attributes)
        if unknown or not certain:
            return []
        presses = [given for name in _PRESSES if (given := _given(attributes.get(name))) is not None]
        names = [*map(button.at, presses), *([submits] if submits is not None else [])]
        found = [self._function(name) for name in names]
        return [] if None in found else [f for f in found if f is not None]

    def _methods(self, file: str) -> dict[str, Ref] | None:
        """The methods of the component a .vue file exports; None when it exports no component object."""
        if not file.endswith(".vue") or (given := self.project.exports(file).get("default")) is None:
            return None
        if isinstance(given, str):
            symbol = self.project.lookup(given, self.project.modules[file].root)
            given = symbol.ref if symbol is not None else None
        if not isinstance(given, Ref):
            return None
        if given.node.type == "call_expression" and (arguments := _arguments(given.node)):  # `defineComponent({…})`
            given = given.at(arguments[0])
        if given.node.type != "object":
            return None
        options = self.project.entries(given)[0]
        methods = options.get("methods")
        if methods is None or methods.node.type != "object":
            return {} if "setup" in options or methods is not None else None
        return self.project.entries(methods)[0]

    def _declared(self, file: str, name: str) -> Ref | None:
        """The function that a name in the template of this file means."""
        if (methods := self._methods(file)) is not None:  # such a template sees the component alone
            return self._function(methods[name]) if name in methods else None
        root = self.project.modules[file].root
        if (symbol := self.project.lookup(name, root)) is None:
            return None
        symbol = self.project.follow(symbol, root, 0)
        if symbol.kind == "func":
            return symbol.ref
        return self._function(symbol.ref) if symbol.kind == "var" and symbol.ref is not None else None

    def _run(self, button: TemplateButton) -> list[Ref]:
        """The functions a press calls; empty when an event is given a name that is not known."""
        found: list[Ref] = []
        for run in button.runs:
            functions = [f for name in run.names if (f := self._declared(button.file, name)) is not None]
            if run.only_a_name and not functions:
                return []
            found += functions
        return found

    def _pressed(self) -> Iterator[tuple[str, str, list[Ref]]]:
        """(file, words, what a press calls) of the buttons written in JSX."""
        for at in self._elements():
            tag = _tag(at.node)
            if (tag in _BUTTONS or tag.endswith(_BUTTON_ENDS)) and (words := _label(at.node, _attributes(at.node)[0])):
                yield at.file, words, self._handlers(at)

    def said(self, templates: Iterable[TemplateButton] = ()) -> dict[tuple[Ident, Any], tuple[tuple[str, str], ...]]:
        """(call expression, what it sends) -> the (file, text) of the buttons that start only this."""
        found: dict[tuple[Ident, Any], set[tuple[str, str]]] = {}
        in_templates = ((button.file, button.words, self._run(button)) for button in templates)
        for file, words, functions in (*self._pressed(), *in_templates):
            starts = self._starts(functions)
            if len(starts) == 1:
                found.setdefault(starts.pop(), set()).add((file, words))
        return {key: tuple(sorted(texts)) for key, texts in found.items()}

    def screens(self, repo: str) -> list[Screen]:
        found: dict[str, tuple[Node, dict[str, None], dict[str, None]]] = {}
        for at in self._elements():
            tag = _tag(at.node)
            title = tag in _TITLES
            if not title and tag not in _BUTTONS and not tag.endswith(_BUTTON_ENDS):
                continue
            if words := _short(_written(at.node)) if title else _label(at.node, _attributes(at.node)[0]):
                found.setdefault(at.file, (at.node, {}, {}))[1 if title else 2][words] = None
        return [Screen(repo, file, *lines(first), tuple(titles), tuple(buttons)) for file, (first, titles, buttons) in found.items()]
