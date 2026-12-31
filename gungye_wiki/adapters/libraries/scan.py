"""What a source uses: the imports of its code files and the dependencies of its manifests.

No language server is asked: none answers which libraries a file imports.
"""

from __future__ import annotations

import ast
import hashlib
import json
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from xml.etree import ElementTree

from gungye_wiki.adapters.libraries.registry import LIST, declared, known
from gungye_wiki.adapters.route_map.syntax import Node, field, line, parse_loosely, text, walk
from gungye_wiki.domain.libraries import Libraries, compare

_JS = {"ts": "typescript", "mts": "typescript", "cts": "typescript", "tsx": "tsx", "js": "tsx", "jsx": "tsx", "mjs": "tsx", "cjs": "tsx"}
_PARSED = ("package.json", "composer.json", "pyproject.toml", "pom.xml")
_NOT_PARSED = ("build.gradle", "build.gradle.kts", "Pipfile", "setup.py", "setup.cfg")


def _script_imports(root: Node) -> Iterator[tuple[str, int]]:
    for node in walk(root):
        source = None
        if node.type in ("import_statement", "export_statement", "import_require_clause"):
            if any(child.type == "type" for child in node.children):
                continue  # only types: nothing of the library runs
            source = field(node, "source")
        elif node.type == "call_expression":
            called, given = field(node, "function"), field(node, "arguments")
            if called is not None and called.type in ("identifier", "import") and text(called) in ("require", "import") and given is not None:
                source = next(iter(given.named_children), None)
        if source is not None and source.type == "string":
            yield text(source)[1:-1], line(node)


def _java_imports(root: Node) -> Iterator[tuple[str, int]]:
    for node in root.named_children:
        if node.type == "import_declaration":
            for child in node.named_children:
                if child.type in ("scoped_identifier", "identifier"):
                    yield text(child), line(node)


def _php_imports(root: Node) -> Iterator[tuple[str, int]]:
    for node in walk(root):
        if node.type != "namespace_use_declaration":
            continue
        prefix = next((text(c) + "\\" for c in node.named_children if c.type == "namespace_name"), "")
        for clause in walk(node):
            if clause.type in ("namespace_use_clause", "namespace_use_group_clause") and clause.named_children:
                yield prefix + text(clause.named_children[0]).lstrip("\\"), line(node)


def _python_imports(source: str) -> Iterator[tuple[str, int]]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return  # the reader of this file says that it was not read
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            yield from ((f"{node.module}.{alias.name}", node.lineno) for alias in node.names)


def imports_of(path: str, source: str) -> tuple[str, list[tuple[str, int]]]:
    """(language of the list, [(name, line)]) of one code file; ("", []) for any other file."""
    end = path.rsplit(".", 1)[-1].lower()
    if end == "py":
        return "python", list(_python_imports(source))
    if end == "java":
        return "java", list(_java_imports(parse_loosely("java", source.encode("utf-8"))))
    if end == "php":
        return "php", list(_php_imports(parse_loosely("php", source.encode("utf-8"))))
    if end in _JS:
        return "npm", list(_script_imports(parse_loosely(_JS[end], source.encode("utf-8"))))
    if end != "vue":
        return "", []
    found = []
    for node in walk(parse_loosely("html", source.encode("utf-8"))):
        if node.type == "script_element":
            for raw in (c for c in node.named_children if c.type == "raw_text"):
                root = parse_loosely("typescript", text(raw).encode("utf-8"))
                found += [(name, at + raw.start_point[0]) for name, at in _script_imports(root)]
    return "npm", found


def _own_modules(paths: Iterable[str]) -> frozenset[str]:
    """Python modules that the source itself has where an import is looked up: at the top and below `src`."""
    found = set()
    for path in paths:
        parts = path.split("/")
        parts = parts[1:] if parts[0] == "src" else parts
        if parts and parts[-1].endswith(".py"):
            found.add(parts[0].removesuffix(".py"))
    return frozenset(found)


def _package_name(requirement: str) -> str:
    """The name at the start of a requirement (PEP 508), written as PEP 503 compares names."""
    name = ""
    for char in requirement.strip():
        if not (char.isalnum() or char in "-_."):
            break
        name += char
    return name.lower().replace("_", "-").replace(".", "-")


def _dependencies(name: str, source: str) -> tuple[str, Iterable[str]]:
    """(language, names) of the libraries that the program itself needs; raises ValueError for a file it cannot read."""
    if name == "pom.xml":
        if "<!DOCTYPE" in source:
            raise ValueError("a document type may name outside entities")
        try:
            project = ElementTree.fromstring(source)
        except ElementTree.ParseError as error:
            raise ValueError(str(error)) from error
        return "java", [
            f"{(d.findtext('{*}groupId') or '').strip()}:{(d.findtext('{*}artifactId') or '').strip()}"
            for d in project.findall("{*}dependencies/{*}dependency") if (d.findtext("{*}scope") or "").strip() != "test"
        ]
    if name == "pyproject.toml":
        data = tomllib.loads(source)
        poetry = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
        names = [_package_name(str(r)) for r in data.get("project", {}).get("dependencies", [])]
        return "python", [*names, *(_package_name(n) for n in poetry if n != "python")]
    data = json.loads(source)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    if name == "composer.json":
        return "php", [n for n in data.get("require", {}) if "/" in n]
    needed = ("dependencies", "peerDependencies", "optionalDependencies")
    return "npm", [n for key in needed for n in data.get(key, {}) if not n.startswith("@types/")]


class ImportScan:
    """The `LibraryScan` port."""

    def __init__(self) -> None:
        said = json.dumps({eco: sorted(names) for eco, names in declared().items()}, sort_keys=True)
        self.version = hashlib.sha256(LIST.read_bytes() + said.encode("utf-8")).hexdigest()[:8]

    def language(self, rel_path: str) -> str | None:
        """Of the manifests only; the code files are those that the readers loaded."""
        name = rel_path.rsplit("/", 1)[-1]
        requirements = name.startswith("requirements") and name.endswith(".txt")
        return "manifest" if name in _PARSED or name in _NOT_PARSED or requirements else None

    def read(self, files: Mapping[str, str]) -> Libraries:
        imports: list[tuple[str, str, str, int]] = []
        needed: list[tuple[str, str, str, int]] = []
        not_read = []
        own = _own_modules(files)
        for path, source in sorted(files.items()):
            name = path.rsplit("/", 1)[-1]
            if name in _PARSED:
                try:
                    eco, names = _dependencies(name, source)
                    lines = source.splitlines()
                    for package in names:
                        word = package.rsplit(":", 1)[-1]
                        at = next((n for n, held in enumerate(lines, 1) if word in held.lower() or word in held), 1)
                        needed.append((eco, package, path, at))
                except (ValueError, TypeError, AttributeError):
                    not_read.append(path)
            elif self.language(path):
                not_read.append(path)
            else:
                eco, found = imports_of(path, source)
                imports += [(eco, module, path, at) for module, at in found if eco != "python" or module.partition(".")[0] not in own]
        return compare(known(), declared(), imports, needed, not_read)
