"""The titles and button words that the template of a .vue file shows, and what a press of a button runs.

Words that are only known while the program runs are left out, never guessed; a button whose press
may run something that is not named in the template is left out too.
"""

from __future__ import annotations

import html
from collections.abc import Iterator, Mapping

from gungye_wiki.adapters.route_map.syntax import Node, has_syntax_error, lines, named, parse_loosely, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import _arguments
from gungye_wiki.adapters.route_map.ts_screens import _BUTTON_ENDS, _BUTTONS, _NO_WORDS, _TITLES, Run, TemplateButton, _short
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.route_map import Screen

_ONLY_THEN = ("v-if", "v-else-if", "v-else", "v-for", "v-show")  # whether, or how often, a part is shown
_FILLED = ("v-text", "v-html", "v-pre")  # what is written inside is not shown, or not as it is read here
_SPREAD = ("v-bind", "v-on")  # attributes or events that only the running program knows
_PRESS = ("@click", "v-on:click")
_SUBMIT = ("@submit", "v-on:submit")
_DASHED_BUTTONS = ("-button", "-btn", "-link")


def _tag(element: Node) -> tuple[str, dict[str, str]]:
    """The name of an element and its attributes, as they are written."""
    opening = next((n for n in named(element) if n.type in ("start_tag", "self_closing_tag")), None)
    if opening is None:
        return "", {}
    found = {}
    for one in (n for n in named(opening) if n.type == "attribute"):
        name, *value = [text(n) for n in walk(one) if n.type in ("attribute_name", "attribute_value")]
        found[name] = "".join(value)
    return next((text(n) for n in named(opening) if n.type == "tag_name"), ""), found


def _written(element: Node, in_button: bool = False) -> str | None:
    """Everything the element shows; None when a part is only known while the program runs.

    In a button a component counts by what is written inside it, as in React, and an icon by nothing."""
    tag, attributes = _tag(element)
    if tag in _NO_WORDS or in_button and tag.lower().endswith("icon"):
        return ""
    if tag == "slot" or not in_button and ("-" in tag or tag != tag.lower()):
        return None
    return _inside(element, attributes, in_button)


def _inside(element: Node, attributes: Mapping[str, str], in_button: bool) -> str | None:
    """What is written between the two tags of an element."""
    if element.has_error or any(name in attributes for name in _FILLED):
        return None
    data, found, at = element.text or b"", [], None
    for part in element.named_children:  # a comment too: it ends what stands before it
        begin, end = part.start_byte - element.start_byte, part.end_byte - element.start_byte
        if at is not None:
            found.append(data[at:begin].decode("utf-8", "replace"))  # the blanks between two parts
        at = end
        if part.type in ("text", "entity"):
            found.append(html.unescape(text(part)))
        elif part.type == "element":
            words = _written(part, in_button)
            if words is None or any(name in _tag(part)[1] for name in _ONLY_THEN):
                return None
            found.append(words)
    words = "".join(found)
    return None if "{{" in words else words


def _elements(source: str) -> Iterator[Node]:
    """Each element of the template, in the order of the file."""
    root = parse_loosely("html", source.encode("utf-8", "surrogateescape"))
    for template in (n for n in named(root) if n.type == "element"):
        tag, attributes = _tag(template)
        if tag == "template" and attributes.get("lang", "html") == "html":
            yield from (n for n in walk(template) if n.type == "element")


def _titles(source: str) -> Iterator[tuple[Node, str]]:
    """Each title in the template with its words."""
    for element in _elements(source):
        if _tag(element)[0] in _TITLES and (words := _short(_written(element))):
            yield element, words


def _is_button(tag: str) -> bool:
    return tag in _BUTTONS or tag.endswith(_BUTTON_ENDS) or tag.lower().endswith(_DASHED_BUTTONS)


def _label(element: Node) -> str:
    """The words of a button: what it shows, else what it is called for those who cannot see it."""
    tag, attributes = _tag(element)
    words = _inside(element, attributes, True)
    if words is None or words.strip():
        return _short(words)
    names = ("value",) if tag == "input" else ("aria-label", "title")
    return next((_short(html.unescape(attributes[name])) for name in names if name in attributes), "")


def _called(expression: str) -> Run | None:
    """What an event is given, as TypeScript; None when what it runs is not known by a name."""
    root = parse_loosely("typescript", expression.encode("utf-8", "surrogateescape"))
    if has_syntax_error("typescript", root):
        return None
    statements = named(root)
    only = named(statements[0]) if len(statements) == 1 and statements[0].type == "expression_statement" else []
    if only and only[0].type == "identifier":
        return Run(True, (text(only[0]),))
    if only and only[0].type == "member_expression":
        return None
    names: list[str] = []
    for call in (n for n in walk(root) if n.type == "call_expression"):
        function = child(call, "function")
        if function is None or function.type != "identifier":
            return None
        names += [text(n) for n in (function, *_arguments(call)) if n.type == "identifier"]
    return Run(False, tuple(names))


def _events(attributes: Mapping[str, str], events: tuple[str, ...]) -> list[str]:
    """What the events are given; `.prevent` and the like change nothing about it."""
    return [html.unescape(value) for name, value in attributes.items() if name.split(".")[0] in events and value.strip()]


def _form_around(element: Node) -> Node | None:
    form = element.parent
    while form is not None and not (form.type == "element" and _tag(form)[0].endswith(("form", "Form"))):
        form = form.parent
    return form


def _runs(element: Node) -> tuple[Run, ...]:
    """What a press of this button runs; empty when it is not a button or a part of that is not known."""
    tag, attributes = _tag(element)
    if not _is_button(tag) or any(name in attributes for name in _SPREAD):
        return ()
    given = _events(attributes, _PRESS)
    if tag != "a" and (form := _form_around(element)) is not None:
        if ":type" in attributes or "v-bind:type" in attributes:
            return ()
        if attributes.get("type", "submit" if tag == "button" else "") == "submit":
            around = _tag(form)[1]
            if any(name in around for name in _SPREAD):
                return ()
            given += _events(around, _SUBMIT)
    found = [_called(one) for one in given]
    return () if None in found else tuple(run for run in found if run is not None)


def _shown(files: Mapping[str, str]) -> Iterator[tuple[str, str]]:
    return ((name, source) for name, source in files.items() if name.endswith(".vue") and not is_test_file(name))


def _buttons(source: str) -> Iterator[tuple[Node, str]]:
    """Each button in the template with its words."""
    for element in _elements(source):
        if _is_button(_tag(element)[0]) and (words := _label(element)):
            yield element, words


def vue_buttons(files: Mapping[str, str]) -> Iterator[TemplateButton]:
    """The buttons of the .vue files among `files` that say something and run something."""
    for name, source in _shown(files):
        for element, words in _buttons(source):
            if runs := _runs(element):
                yield TemplateButton(name, words, runs)


def vue_screens(repo: str, files: Mapping[str, str]) -> list[Screen]:
    """The .vue files among `files` that show a title or a button."""
    found = []
    for name, source in _shown(files):
        titles, buttons = list(_titles(source)), list(_buttons(source))
        if titles or buttons:
            found.append(Screen(repo, name, *lines((titles or buttons)[0][0]), tuple(dict.fromkeys(words for _, words in titles)),
                                tuple(dict.fromkeys(words for _, words in buttons))))
    return found
