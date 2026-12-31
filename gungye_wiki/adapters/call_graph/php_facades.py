"""Read custom Laravel facades and their container registrations from PHP syntax."""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from gungye_wiki.adapters.call_graph.receivers import ClassInfo
from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

_NAMES = ("name", "qualified_name", "relative_name")
_FACADE = r"Illuminate\Support\Facades\Facade"
_BIND = frozenset(("bind", "singleton", "scoped", "instance"))
_OWN = frozenset(("fake", "swap", "shouldreceive", "spy", "clearresolvedinstances",
                  "clearresolvedinstance", "getfacaderoot", "getfacadeapplication", "setfacadeapplication",
                  "partialmock", "expects", "isfake", "resolved", "defaultaliases"))


def _doc_targets(doc: str, method: str) -> Iterator[str]:
    for line in doc.splitlines():
        words = line.lstrip(" /*\t").split()
        if len(words) < 2 or words[0] not in ("@see", "@mixin"):
            continue
        target, _, member = words[1].partition("::")
        if not member or member.removesuffix("()").casefold() == method.casefold():
            yield target


def _doc_method(doc: str, method: str) -> bool:
    for line in doc.splitlines():
        head, found, signature = line.lstrip(" /*\t").partition("@method")
        before, paren, _ = signature.partition("(")
        words = before.split()
        if found and not head and signature[:1].isspace() and paren and words and words[-1].casefold() == method.casefold():
            return True
    return False


def _string(node: Node) -> str:
    parts = named(node)
    return text(parts[0]) if node.type in ("string", "encapsed_string") and len(parts) == 1 and parts[0].type == "string_content" else ""


def _class_name(node: Node) -> str:
    if node.type == "class_constant_access_expression":
        owner, constant = named(node)
        return text(owner) if owner.type in _NAMES and text(constant).lower() == "class" else ""
    if node.type == "object_creation_expression":
        return next((text(n) for n in named(node) if n.type in _NAMES), "")
    return ""


def _returns(node: Node) -> Iterator[Node]:
    if node.type == "return_statement":
        yield from named(node)
    elif node.type not in ("arrow_function", "anonymous_function", "function_definition", "class_declaration"):
        for part in named(node):
            yield from _returns(part)


def _factory(node: Node) -> list[Node]:
    if node.type == "arrow_function":
        body = child(node, "body")
        return [body] if body is not None else []
    if node.type == "anonymous_function":
        body = child(node, "body")
        return list(_returns(body)) if body is not None else []
    return [node]


def _method(info: ClassInfo, name: str) -> Node | None:
    body = child(info.node, "body")
    return next((n for n in named(body) if n.type == "method_declaration" and
                 text(child(n, "name")).lower() == name.lower()), None) if body is not None else None


@dataclass(frozen=True)
class Forward:
    targets: frozenset[str]  # qualified class names
    exact: bool = False
    own: bool = False
    documented_method: bool = False


class Facades:
    def __init__(
        self, classes: Mapping[str, ClassInfo], full: Callable[[str, str], str],
        tree: Callable[[str], Node], files: Mapping[str, object],
    ) -> None:
        self.classes, self.full = classes, full
        self.parents = {name: self._parent(info) for name, info in classes.items()}
        self.aliases: dict[str, set[str]] = {}
        self.bindings: dict[str, set[str]] = {}
        for file in files:
            if file == "config/app.php" or file.endswith("/config/app.php"):
                self._config(file, tree(file))
        for name, info in classes.items():
            if any(parent.endswith("\\ServiceProvider") or parent == "ServiceProvider" for parent in self.chain(name)):
                self._provider(info)

    def _parent(self, info: ClassInfo) -> str:
        base = next((n for n in named(info.node) if n.type == "base_clause"), None)
        return self.full(info.file, text(named(base)[0])) if base is not None and named(base) else ""

    def chain(self, name: str) -> Iterator[str]:
        seen: set[str] = set()
        while name and name not in seen:
            yield name
            seen.add(name)
            name = self.parents.get(name, "")

    def _config(self, file: str, root: Node) -> None:
        for node in walk(root):
            parts = named(node) if node.type == "array_element_initializer" else []
            if len(parts) != 2 or _string(parts[0]) != "aliases":
                continue
            for member in walk(parts[1]):
                entries = named(member) if member.type == "array_element_initializer" else []
                if len(entries) == 2 and (key := _string(entries[0])) and (target := _class_name(entries[1])):
                    self.aliases.setdefault(key, set()).add(self.full(file, target))

    def _provider(self, info: ClassInfo) -> None:
        register = _method(info, "register")
        if register is None:
            return
        for node in walk(register):
            if node.type not in ("member_call_expression", "scoped_call_expression") or text(child(node, "name")) not in _BIND:
                continue
            owner = child(node, "object") or child(node, "scope")
            if owner is None or text(owner) not in ("$this->app", "$app", "App", "\\App", "app()"):
                continue
            args = [named(a)[0] for a in named(child(node, "arguments")) if a.type == "argument" and named(a)]
            if len(args) < 2 or not (key := _string(args[0])):
                continue
            choices = self.bindings.setdefault(key, set())
            results = [_class_name(r) for r in _factory(args[1])]
            choices.update(self.full(info.file, name) if name else "" for name in results or [""])

    def _accessor(self, info: ClassInfo, method: Node) -> set[str]:
        body = child(method, "body")
        results = list(_returns(body)) if body is not None else []
        choices: set[str] = set()
        for node in results:
            if target := _class_name(node):
                choices.add(self.full(info.file, target))
            else:
                choices.update(self.bindings.get(_string(node), {""}))
        return choices

    def _forward(self, path: list[str], method: str) -> Forward:
        lineage = [self.classes[n] for n in path if n in self.classes]
        for info in lineage:
            if _method(info, method) is not None:
                return Forward(frozenset(), own=True)
        if method.lower() in _OWN:
            return Forward(frozenset(), own=True)
        for info in lineage:
            if (accessor := _method(info, "getFacadeAccessor")) is not None:
                choices = self._accessor(info, accessor)
                if choices - {""}:
                    return Forward(frozenset(choices - {""}), exact=len(choices) == 1)
                break
        targets: set[str] = set()
        annotated = False
        for info in lineage:
            previous = info.node.prev_named_sibling
            if previous is None or previous.type != "comment":
                continue
            doc = text(previous)
            targets.update(self.full(info.file, target) for target in _doc_targets(doc, method))
            annotated |= _doc_method(doc, method)
        return Forward(frozenset(targets), documented_method=annotated and not targets)

    def forward(self, file: str, written: str, method: str) -> Forward | None:
        full = self.full(file, written)
        names = {full} if full in self.classes else self.aliases.get(full, self.aliases.get(written.lstrip("\\"), {full}))
        matches = [self._forward(path, method) for name in sorted(names)
                   if _FACADE in (path := list(self.chain(name))) or path[-1:] == ["Facade"] and len(path) > 1]
        if len(matches) == 1 and len(names) == 1:
            return matches[0]
        if matches:
            return Forward(frozenset(t for match in matches for t in match.targets),
                           documented_method=any(match.documented_method for match in matches))
        return None
