"""The titles that the template of a .vue file shows.

Words that are only known while the program runs are left out, never guessed.
"""

from __future__ import annotations

import html
from collections.abc import Iterator, Mapping

from kagkit.adapters.route_map.syntax import Node, lines, named, parse_loosely, text, walk
from kagkit.adapters.route_map.ts_screens import _NO_WORDS, _TITLES, _short
from kagkit.domain.code_map import is_test_file
from kagkit.domain.route_map import Screen

_ONLY_THEN = ("v-if", "v-else-if", "v-else", "v-for", "v-show")  # whether, or how often, a part is shown
_FILLED = ("v-text", "v-html", "v-pre")  # what is written inside is not shown, or not as it is read here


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


def _written(element: Node) -> str | None:
    """Everything the element shows; None when a part is only known while the program runs."""
    tag, attributes = _tag(element)
    if tag in _NO_WORDS:
        return ""
    if element.has_error or tag == "slot" or "-" in tag or tag != tag.lower() or any(name in attributes for name in _FILLED):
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
            words = _written(part)
            if words is None or any(name in _tag(part)[1] for name in _ONLY_THEN):
                return None
            found.append(words)
    words = "".join(found)
    return None if "{{" in words else words


def _titles(source: str) -> Iterator[tuple[Node, str]]:
    """Each title in the template with its words, in the order of the file."""
    root = parse_loosely("html", source.encode("utf-8", "surrogateescape"))
    for template in (n for n in named(root) if n.type == "element"):
        tag, attributes = _tag(template)
        if tag != "template" or attributes.get("lang", "html") != "html":
            continue
        for element in walk(template):
            if element.type == "element" and _tag(element)[0] in _TITLES and (words := _short(_written(element))):
                yield element, words


def vue_screens(repo: str, files: Mapping[str, str]) -> list[Screen]:
    """The .vue files among `files` that show a title."""
    found = []
    for name, source in files.items():
        if name.endswith(".vue") and not is_test_file(name) and (titles := list(_titles(source))):
            found.append(Screen(repo, name, *lines(titles[0][0]), tuple(dict.fromkeys(words for _, words in titles))))
    return found
