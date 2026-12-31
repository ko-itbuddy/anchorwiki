"""HTTP requests declared by `<form action="...">` in HTML, Vue templates, and Laravel Blade files.

Dynamic or relative targets and dynamic HTTP verbs are reported as gaps rather than guessed.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from gungye_wiki.adapters.route_map.syntax import Node, grammar_version, lines, named, parse_loosely, text
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import SAME_ORIGIN, Call, Gap, MapConfig, Path, show_path, split_path
from gungye_wiki.ports.route_map import ReadResult

READS: dict[str, tuple[str, ...]] = {}  # a form is part of HTML itself, no library stands behind it
_EXTENSIONS = (".html", ".htm", ".vue", ".blade.php")
_VERBS = frozenset(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"))
_SPOOFED = frozenset(("PUT", "PATCH", "DELETE"))
_DYNAMIC_MARKS = ("{{", "{!!", "<?", "${", "@route(")
_DYNAMIC_ACTION_ATTRS = frozenset((":action", "v-bind:action", "th:action", "data-th-action", "[action]"))
_DYNAMIC_METHOD_ATTRS = frozenset((":method", "v-bind:method", "th:method", "data-th-method", "[method]"))
_DYNAMIC_ID_ATTRS = frozenset((":id", "v-bind:id", "th:id", "data-th-id", "[id]"))
_DYNAMIC_FORM_OWNER_ATTRS = frozenset((":form", "v-bind:form", "th:form", "data-th-form", "[form]"))
_DYNAMIC_TYPE_ATTRS = frozenset((":type", "v-bind:type", "th:type", "data-th-type", "[type]"))
_FORMACTION_ATTRS = frozenset((
    "formaction", ":formaction", "v-bind:formaction", "th:formaction", "data-th-formaction", "[formaction]",
))
_DYNAMIC_FORMMETHOD_ATTRS = frozenset((
    ":formmethod", "v-bind:formmethod", "th:formmethod", "data-th-formmethod", "[formmethod]",
))
_METHOD_MARKS = ("{{", "{!!", "<?", "${")
_SKIP_NODE_TYPES = frozenset(("start_tag", "self_closing_tag", "end_tag", "comment", "doctype", "script_element", "style_element"))
_C0_AND_SPACE = "".join(map(chr, range(0x21)))
_TAB_LF_CR = {9: None, 10: None, 13: None}


@dataclass
class _FormEntry:
    start: int
    end: int
    attrs: dict[str, str]
    has_override: bool = False
    spoofed_verb: str = ""


def _is_javascript_url(raw: str) -> bool:
    return raw.strip(_C0_AND_SPACE).translate(_TAB_LF_CR).lower().startswith("javascript:")


def _attr_value(item: Node) -> str:
    parts: list[str] = []
    for child in named(item):
        if child.type == "attribute_value":
            parts.append(text(child))
        elif child.type == "quoted_attribute_value":
            parts.extend(text(sub) for sub in named(child) if sub.type == "attribute_value")
    return html.unescape("".join(parts))


def _tag(element: Node) -> tuple[str, dict[str, str]]:
    """Lowercase tag name and HTML5 first-attribute-wins map of an element in O(attrs)."""
    opening = next((n for n in named(element) if n.type in ("start_tag", "self_closing_tag")), None)
    if opening is None:
        return "", {}
    attrs: dict[str, str] = {}
    tag_name = ""
    for item in named(opening):
        if item.type == "tag_name" and not tag_name:
            tag_name = text(item).lower()
        elif item.type == "attribute":
            name_node = next((n for n in named(item) if n.type == "attribute_name"), None)
            if name_node is not None:
                attrs.setdefault(text(name_node).lower(), _attr_value(item))
    return tag_name, attrs


def _blade_method_override(raw_leaf: str) -> str:
    """Detect Blade `@method('PUT')` / `@method("DELETE")` in a single text leaf."""
    low = raw_leaf.lower()
    marker = "@method("
    pos = 0
    while (idx := low.find(marker, pos)) != -1:
        end = low.find(")", idx + len(marker))
        if end == -1:
            return ""
        inner = raw_leaf[idx + len(marker):end].strip().strip("\"'").upper()
        if inner in _SPOOFED:
            return inner
        pos = end + 1
    return ""


def _is_submit_control_with_override(tag: str, attrs: dict[str, str]) -> bool:
    """Whether a `<button>` or `<input>` can submit and overrides `formaction` or `formmethod`."""
    has_dyn_type = any(a in attrs for a in _DYNAMIC_TYPE_ATTRS) or any(m in attrs.get("type", "") for m in _DYNAMIC_MARKS)
    raw_type = attrs.get("type", "submit" if tag == "button" else "text").strip().lower()
    can_submit = has_dyn_type or (raw_type not in ("button", "reset") if tag == "button" else raw_type in ("submit", "image"))
    if not can_submit:
        return False
    if any(a in attrs for a in _FORMACTION_ATTRS) or any(a in attrs for a in _DYNAMIC_FORMMETHOD_ATTRS):
        return True
    return "formmethod" in attrs and attrs["formmethod"].strip().lower() != "dialog"


def _roots_for(file_path: str, root: Node) -> list[Node]:
    if not file_path.lower().endswith(".vue"):
        return [root]
    out: list[Node] = []
    for top in named(root):
        if top.type == "element":
            tag, attrs = _tag(top)
            if tag == "template" and attrs.get("lang", "html").strip().lower() in ("", "html"):
                out.append(top)
    return out


def _apply_control(
    tag: str,
    attrs: dict[str, str],
    form_stack: list[_FormEntry],
    ext_override_ids: set[str],
    ext_spoofed: dict[str, str],
) -> bool:
    """Update override/spoof state for `<button>`/`<input>`; returns True if dynamic external `form` owner seen."""
    dyn_ext = False
    if _is_submit_control_with_override(tag, attrs):
        if any(a in attrs for a in _DYNAMIC_FORM_OWNER_ATTRS) or any(m in attrs.get("form", "") for m in _DYNAMIC_MARKS):
            dyn_ext = True
        elif "form" in attrs:
            if tid := attrs["form"].strip():
                ext_override_ids.add(tid)
        elif form_stack:
            form_stack[-1].has_override = True
    if tag == "input" and attrs.get("type", "").strip().lower() == "hidden" and attrs.get("name", "").strip() == "_method":
        val = attrs.get("value", "").strip().upper()
        if val in _SPOOFED:
            if "form" in attrs:
                if (tid := attrs["form"].strip()) and tid not in ext_spoofed:
                    ext_spoofed[tid] = val
            elif form_stack and not form_stack[-1].spoofed_verb:
                form_stack[-1].spoofed_verb = val
    return dyn_ext


def _scan_forms(file_path: str, source: str) -> list[_FormEntry]:
    """Single O(N) iterative AST pass collecting `<form>` entries, button overrides, and spoofed methods."""
    if "<form" not in source.lower():
        return []
    root = parse_loosely("html", source.encode("utf-8", "surrogateescape"))
    forms: list[_FormEntry] = []
    form_stack: list[_FormEntry] = []
    ext_override_ids: set[str] = set()
    ext_spoofed: dict[str, str] = {}
    dyn_ext_override = False
    stack: list[tuple[Node, bool]] = [(r, True) for r in reversed(_roots_for(file_path, root))]
    while stack:
        node, entering = stack.pop()
        if not entering:
            form_stack.pop()
            continue
        ntype = node.type
        if ntype == "text":
            if form_stack and not form_stack[-1].spoofed_verb:
                leaf = text(node)
                if "@method(" in leaf.lower():
                    form_stack[-1].spoofed_verb = _blade_method_override(leaf)
            continue
        if ntype == "element":
            tag, attrs = _tag(node)
            if tag == "form":
                start, end = lines(node)
                entry = _FormEntry(start=start, end=end, attrs=attrs)
                forms.append(entry)
                stack.append((node, False))
                form_stack.append(entry)
            elif tag in ("button", "input"):
                if _apply_control(tag, attrs, form_stack, ext_override_ids, ext_spoofed):
                    dyn_ext_override = True
        children = [c for c in named(node) if c.type not in _SKIP_NODE_TYPES]
        for child in reversed(children):
            stack.append((child, True))
    if dyn_ext_override or ext_override_ids or ext_spoofed:
        for entry in forms:
            fid = entry.attrs.get("id", "").strip()
            dyn_id = any(a in entry.attrs for a in _DYNAMIC_ID_ATTRS) or any(m in fid for m in _DYNAMIC_MARKS)
            if dyn_ext_override or (ext_override_ids and (dyn_id or (fid and fid in ext_override_ids))):
                entry.has_override = True
            if not entry.spoofed_verb and fid and fid in ext_spoofed:
                entry.spoofed_verb = ext_spoofed[fid]
    return forms


def _split_action(raw: str) -> tuple[str, Path] | str:
    """Split an action after non-HTTP forms have been excluded."""
    cleaned = raw.strip()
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


def _has_vue_prevent(file_path: str, attrs: dict[str, str]) -> bool:
    """True only in `.vue` templates when Vue's `.prevent` modifier guarantees `event.preventDefault()`."""
    if not file_path.lower().endswith(".vue"):
        return False
    return any(
        (key.startswith("@submit.") or key.startswith("v-on:submit.")) and "prevent" in key.split(".")[1:]
        for key in attrs
    )


def _has_dynamic_method(attrs: dict[str, str]) -> bool:
    return any(attr in attrs for attr in _DYNAMIC_METHOD_ATTRS) or any(mark in attrs.get("method", "") for mark in _METHOD_MARKS)


def _classify_entry(file_path: str, entry: _FormEntry) -> str:
    """Classify a scanned `<form>` as `'ignore'`, `'dynamic'`, `'same_page'`, or `'action'`."""
    attrs = entry.attrs
    if _has_vue_prevent(file_path, attrs):
        return "ignore"
    if any(attr in attrs for attr in _DYNAMIC_ACTION_ATTRS) or entry.has_override:
        return "dynamic"
    if not _has_dynamic_method(attrs) and attrs.get("method", "").strip().lower() == "dialog":
        return "ignore"
    raw_action = attrs.get("action")
    if raw_action is not None:
        if _is_javascript_url(raw_action):
            return "ignore"
        cleaned = raw_action.strip()
        if cleaned and not cleaned.startswith("#"):
            return "action"
    return "same_page"


def _resolve_verb(entry: _FormEntry) -> str | None:
    """Return resolved HTTP verb, or None when the form declares a dynamic/unknown method."""
    attrs = entry.attrs
    if _has_dynamic_method(attrs):
        return None
    raw_method = attrs.get("method")
    if raw_method is None:
        verb = "GET"
    else:
        verb = raw_method.strip().upper() or "GET"
        if verb not in _VERBS:
            return None
    return entry.spoofed_verb or verb


class HtmlFormReader:
    """Read `<form action>` requests from `.html`, `.htm`, `.vue`, and `.blade.php` files."""

    name = "html-forms"
    version = f"3+{grammar_version('tree-sitter-html')}"
    side = "call"
    servers: tuple[str, ...] = ()

    def __init__(self, *, server_templates: bool = False) -> None:
        self.server_templates = server_templates
        if server_templates:
            self.version += "+server-templates"

    def _delegated(self, file: str, entry: _FormEntry) -> bool:
        if not self.server_templates:
            return False
        attrs = entry.attrs
        return any(key in attrs for key in ("th:action", "data-th-action")) or (
            file.lower().endswith(".blade.php") and any(
                mark in attrs.get("action", "") for mark in ("{{", "{!!", "<?", "$")
            )
        )

    def language(self, rel_path: str) -> str | None:
        if is_test_file(rel_path):
            return None
        return "html" if rel_path.lower().endswith(_EXTENSIONS) else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(
            1
            for file_path, source in files.items()
            for entry in _scan_forms(file_path, source)
            if not self._delegated(file_path, entry)
            if _classify_entry(file_path, entry) != "ignore"
        )

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        del config
        result = ReadResult()
        for file_path in one_by_one(sorted(files)):
            for entry in _scan_forms(file_path, files[file_path]):
                if not self._delegated(file_path, entry):
                    self._handle_entry(result, repo, file_path, entry)
        return result

    @staticmethod
    def _handle_entry(result: ReadResult, repo: str, file_path: str, entry: _FormEntry) -> None:
        kind = _classify_entry(file_path, entry)
        if kind == "ignore":
            result.excluded.append(("form", file_path, entry.start))
            return
        if kind == "dynamic":
            result.gaps.append(
                Gap(side="call", reason="dynamic_url", repo=repo, file=file_path, line=entry.start, line_end=entry.end, detail="form action")
            )
            return
        if kind == "same_page":
            result.gaps.append(
                Gap(side="call", reason="relative_url", repo=repo, file=file_path, line=entry.start, line_end=entry.end, detail="form action")
            )
            return
        parsed = _split_action(entry.attrs["action"])
        if isinstance(parsed, str):
            if parsed == "dynamic":
                result.gaps.append(
                    Gap(side="call", reason="dynamic_url", repo=repo, file=file_path, line=entry.start, line_end=entry.end, detail="form action")
                )
                return
            result.gaps.append(
                Gap(
                    side="call",
                    reason="relative_url",
                    repo=repo,
                    file=file_path,
                    line=entry.start,
                    line_end=entry.end,
                    path=entry.attrs["action"].strip(),
                    detail="form action",
                )
            )
            return
        base, path = parsed
        verb = _resolve_verb(entry)
        if verb is None:
            result.gaps.append(
                Gap(
                    side="call",
                    reason="dynamic_method",
                    repo=repo,
                    file=file_path,
                    line=entry.start,
                    line_end=entry.end,
                    path=show_path(path),
                    base=base,
                    detail="form method",
                )
            )
            return
        result.calls.append(Call(repo=repo, file=file_path, line=entry.start, line_end=entry.end, verb=verb, path=path, base=base))


__all__ = ["HtmlFormReader"]
