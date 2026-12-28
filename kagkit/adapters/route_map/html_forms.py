"""HTTP requests declared by `<form action="...">` in HTML, Vue templates, and Laravel Blade files.

Dynamic or relative targets and dynamic HTTP verbs are reported as gaps rather than guessed.
"""

from __future__ import annotations

import html
from collections.abc import Iterator

from kagkit.adapters.route_map.syntax import Node, grammar_version, lines, named, parse_loosely, text, walk
from kagkit.domain.code_map import is_test_file
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.route_map import SAME_ORIGIN, Call, Gap, MapConfig, Path, show_path, split_path
from kagkit.ports.route_map import ReadResult

READS: dict[str, tuple[str, ...]] = {}  # a form is part of HTML itself, no library stands behind it
_EXTENSIONS = (".html", ".htm", ".vue", ".blade.php")
_VERBS = frozenset(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"))
_SPOOFED = frozenset(("PUT", "PATCH", "DELETE"))
_DYNAMIC_MARKS = ("{{", "{!!", "<?", "${", "@route(")
_DYNAMIC_ACTION_ATTRS = frozenset((":action", "v-bind:action", "th:action", "data-th-action", "[action]"))
_DYNAMIC_METHOD_ATTRS = frozenset((":method", "v-bind:method", "th:method", "data-th-method", "[method]"))
_SUBMIT_OVERRIDE_ATTRS = frozenset((
    "formaction", ":formaction", "v-bind:formaction", "th:formaction", "data-th-formaction", "[formaction]",
    "formmethod", ":formmethod", "v-bind:formmethod", "th:formmethod", "data-th-formmethod", "[formmethod]",
))
_METHOD_MARKS = ("{{", "{!!", "<?", "${")


def _tag(element: Node) -> tuple[str, dict[str, str]]:
    """Lowercase tag name and attributes of an HTML element."""
    opening = next((n for n in named(element) if n.type in ("start_tag", "self_closing_tag")), None)
    if opening is None:
        return "", {}
    attrs: dict[str, str] = {}
    for item in (n for n in named(opening) if n.type == "attribute"):
        name_node = next((n for n in walk(item) if n.type == "attribute_name"), None)
        if name_node is None:
            continue
        value_parts = [text(n) for n in walk(item) if n.type == "attribute_value"]
        attrs[text(name_node).lower()] = html.unescape("".join(value_parts))
    tag_node = next((n for n in named(opening) if n.type == "tag_name"), None)
    return (text(tag_node).lower() if tag_node is not None else ""), attrs


def _elements(path: str, source: str) -> Iterator[Node]:
    """Yield HTML elements to inspect: `<template>` blocks for `.vue`, whole file otherwise."""
    root = parse_loosely("html", source.encode("utf-8", "surrogateescape"))
    if not path.endswith(".vue"):
        yield from (n for n in walk(root) if n.type == "element")
        return
    for top in (n for n in named(root) if n.type == "element"):
        tag, attrs = _tag(top)
        if tag == "template" and attrs.get("lang", "html").lower() in ("", "html"):
            yield from (n for n in walk(top) if n.type == "element")


def _split_action(raw: str) -> tuple[str, Path] | str:
    """Return `(base, path)` for absolute/same-origin URLs, or `'relative'`/`'dynamic'`/`'ignore'`."""
    cleaned = raw.strip()
    if cleaned.lower().startswith("javascript:"):
        return "ignore"
    if not cleaned or cleaned.startswith("#"):
        return "relative"
    if any(mark in cleaned for mark in _DYNAMIC_MARKS) or cleaned.startswith("//"):
        return "dynamic"
    for sep in ("#", "?"):
        cleaned = cleaned.split(sep, 1)[0]
    if cleaned.lower().startswith(("http://", "https://")):
        scheme, _, rest = cleaned.partition("://")
        host, slash, tail = rest.partition("/")
        if not host:
            return "dynamic"
        return f"{scheme.lower()}://{host}", split_path(tail if slash else "")
    if cleaned.startswith("/"):
        return SAME_ORIGIN, split_path(cleaned)
    return "relative"


def _has_submit_override(form: Node) -> bool:
    """Whether any descendant `<button>` or `<input>` overrides `formaction` or `formmethod`."""
    for child in (n for n in walk(form) if n.type == "element"):
        tag, child_attrs = _tag(child)
        if tag in ("button", "input") and any(attr in child_attrs for attr in _SUBMIT_OVERRIDE_ATTRS):
            return True
    return False


def _has_vue_prevent(file_path: str, attrs: dict[str, str]) -> bool:
    """True only in `.vue` templates when Vue's `.prevent` modifier guarantees `event.preventDefault()`."""
    if not file_path.lower().endswith(".vue"):
        return False
    return any(
        (key.startswith("@submit.") or key.startswith("v-on:submit.")) and "prevent" in key.split(".")[1:]
        for key in attrs
    )


def _classify_form(file_path: str, form: Node, attrs: dict[str, str]) -> str:
    """Classify a `<form>` element as `'ignore'`, `'dynamic'`, `'same_page'`, or `'action'`."""
    if any(attr in attrs for attr in _DYNAMIC_ACTION_ATTRS):
        return "dynamic"
    has_override = _has_submit_override(form)
    if attrs.get("method", "").strip().lower() == "dialog":
        return "dynamic" if has_override else "ignore"
    prevented = _has_vue_prevent(file_path, attrs)
    raw_action = attrs.get("action")
    if raw_action is not None:
        cleaned = raw_action.strip()
        if cleaned.lower().startswith("javascript:"):
            return "dynamic" if has_override else "ignore"
        if cleaned and not cleaned.startswith("#"):
            return "dynamic" if has_override else "action"
        return "ignore" if (prevented and not has_override) else ("dynamic" if has_override else "same_page")
    return "ignore" if (prevented and not has_override) else ("dynamic" if has_override else "same_page")


def _blade_method_override(raw_form: str) -> str:
    """Detect Blade `@method('PUT')` / `@method("DELETE")` inside a form body using plain str ops."""
    low = raw_form.lower()
    marker = "@method("
    pos = 0
    while (idx := low.find(marker, pos)) != -1:
        end = low.find(")", idx + len(marker))
        if end == -1:
            return ""
        inner = raw_form[idx + len(marker):end].strip().strip("\"'").upper()
        if inner in _SPOOFED:
            return inner
        pos = end + 1
    return ""


def _hidden_method_override(form: Node) -> str:
    """Detect `<input type='hidden' name='_method' value='PATCH'>` inside a form element."""
    for child in (n for n in walk(form) if n.type == "element"):
        tag, attrs = _tag(child)
        if tag == "input" and attrs.get("type", "").strip().lower() == "hidden" and attrs.get("name", "").strip() == "_method":
            val = attrs.get("value", "").strip().upper()
            if val in _SPOOFED:
                return val
    return ""


def _resolve_verb(form: Node, attrs: dict[str, str]) -> str | None:
    """Return resolved HTTP verb, or None when the form declares a dynamic/unknown method."""
    if any(attr in attrs for attr in _DYNAMIC_METHOD_ATTRS):
        return None
    raw_method = attrs.get("method")
    if raw_method is None:
        verb = "GET"
    else:
        if any(mark in raw_method for mark in _METHOD_MARKS):
            return None
        verb = raw_method.strip().upper() or "GET"
        if verb not in _VERBS:
            return None
    return _hidden_method_override(form) or _blade_method_override(text(form)) or verb


class HtmlFormReader:
    """Read `<form action>` requests from `.html`, `.htm`, `.vue`, and `.blade.php` files."""

    name = "html-forms"
    version = f"2+{grammar_version('tree-sitter-html')}"
    side = "call"
    servers: tuple[str, ...] = ()

    def language(self, rel_path: str) -> str | None:
        if is_test_file(rel_path):
            return None
        return "html" if rel_path.lower().endswith(_EXTENSIONS) else None

    def count_sites(self, files: dict[str, str]) -> int:
        total = 0
        for file_path, source in files.items():
            if "<form" not in source.lower():
                continue
            for element in _elements(file_path, source):
                tag, attrs = _tag(element)
                if tag == "form" and _classify_form(file_path, element, attrs) != "ignore":
                    total += 1
        return total

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        del config
        result = ReadResult()
        for file_path in one_by_one(sorted(files)):
            source = files[file_path]
            if "<form" not in source.lower():
                continue
            for element in _elements(file_path, source):
                if _tag(element)[0] != "form":
                    continue
                self._handle_form(result, repo, file_path, element)
        return result

    @staticmethod
    def _handle_form(result: ReadResult, repo: str, file_path: str, form: Node) -> None:
        _, attrs = _tag(form)
        start, end = lines(form)
        kind = _classify_form(file_path, form, attrs)
        if kind == "ignore":
            return
        if kind == "dynamic":
            result.gaps.append(Gap(side="call", reason="dynamic_url", repo=repo, file=file_path, line=start, line_end=end, detail="form action"))
            return
        if kind == "same_page":
            result.gaps.append(Gap(side="call", reason="relative_url", repo=repo, file=file_path, line=start, line_end=end, detail="form action"))
            return
        parsed = _split_action(attrs["action"])
        if isinstance(parsed, str):
            if parsed == "ignore":
                return
            if parsed == "dynamic":
                result.gaps.append(Gap(side="call", reason="dynamic_url", repo=repo, file=file_path, line=start, line_end=end, detail="form action"))
                return
            result.gaps.append(
                Gap(side="call", reason="relative_url", repo=repo, file=file_path, line=start, line_end=end, path=attrs["action"].strip(), detail="form action")
            )
            return
        base, path = parsed
        verb = _resolve_verb(form, attrs)
        if verb is None:
            result.gaps.append(
                Gap(side="call", reason="dynamic_method", repo=repo, file=file_path, line=start, line_end=end, path=show_path(path), base=base, detail="form method")
            )
            return
        result.calls.append(Call(repo=repo, file=file_path, line=start, line_end=end, verb=verb, path=path, base=base))


__all__ = ["HtmlFormReader"]
