"""Pure AST-based hexagonal layer boundary rules.

Checks that every layer obeys its allowed import list and that no layer
directory is empty.
"""

from __future__ import annotations

import ast
import functools
from dataclasses import dataclass

PURE_STDLIB: frozenset[str] = frozenset(
    {
        "__future__",
        "ast",
        "bisect",
        "collections", "contextlib",
        "dataclasses",
        "difflib",
        "datetime",
        "enum",
        "functools",
        "graphlib",
        "hashlib",
        "heapq",
        "html",
        "itertools",
        "json",
        "math",
        "re",
        "typing",
        "unicodedata",
    }
)

PORTS_STDLIB: frozenset[str] = frozenset(
    {
        "__future__",
        "dataclasses",
        "difflib",
        "datetime",
        "typing",
    }
)

FORBIDDEN_IO_MODULES: frozenset[str] = frozenset(
    {
        "os",
        "pathlib",
        "sys",
        "io",
        "tomllib",
        "fnmatch",
        "subprocess",
        "sqlite3",
        "socket",
        "urllib",
        "http",
        "shutil",
        "tempfile",
    }
)

# Modules beside the pure ones that the domain may import, by their whole name: they cut or quote text.
DOMAIN_TEXT_ONLY: frozenset[str] = frozenset({"shlex", "urllib.parse"})
RUST_IMPORTERS = frozenset({("domain", "_rust_accel.py"), ("adapters", "codec/sqldump6_accel.py")})

# The libraries that map rows to objects and check them: only the store and the cache of excerpts import them, so nothing else depends on how rows are held.
STORE_ONLY: frozenset[str] = frozenset({"peewee", "playhouse", "pydantic", "pydantic_core"})

REQUIRED_LAYERS: tuple[str, ...] = (
    "domain",
    "ports",
    "application",
    "adapters",
    "scripts",
)


@dataclass(frozen=True)
class LayerViolation:
    layer: str
    module: str
    line: int
    imported: str
    reason: str

    def format(self) -> str:
        return f"{self.layer}/{self.module}:{self.line}: {self.imported} ({self.reason})"


def _top_level(name: str) -> str:
    return name.split(".", 1)[0]


_BODY_ATTRS: tuple[str, ...] = ("body", "orelse", "finalbody", "handlers", "cases")


def _package_parts(layer: str, module: str) -> tuple[str, ...]:
    parents = tuple(p for p in module.replace("\\", "/").split("/")[:-1] if p)
    return ("scripts", *parents) if layer == "scripts" else ("gungye_wiki", layer, *parents)


def _from_targets(node: ast.ImportFrom, package: tuple[str, ...]) -> list[str]:
    module = node.module or ""
    targets = ["." * node.level + module]
    if node.level == 0:
        resolved = module
    else:
        up = node.level - 1
        resolved = ""
        if up < len(package):
            resolved = ".".join((*package[: len(package) - up], *(module.split(".") if module else ())))
        if resolved.startswith("gungye_wiki.domain._"):
            targets.append(resolved)
    if resolved == "gungye_wiki.domain":
        targets.extend(f"{resolved}.{alias.name}" for alias in node.names if alias.name.startswith("_"))
    return targets


def _extract_imports(source: str, filename: str, layer: str) -> list[tuple[int, str]]:
    tree = ast.parse(source, filename=filename)
    package = _package_parts(layer, filename)
    imports: list[tuple[int, str]] = []
    if "__import__" in source:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append((node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom):
                imports.extend((node.lineno, target) for target in _from_targets(node, package))
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "__import__":
                    imports.append((node.lineno, "__import__"))
        return imports
    if "import" not in source:
        return imports
    stack: list[ast.AST] = list(reversed(tree.body))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            imports.extend((node.lineno, target) for target in _from_targets(node, package))
        else:
            for attr in reversed(_BODY_ATTRS):
                children = getattr(node, attr, None)
                if isinstance(children, list) and children:
                    stack.extend(reversed(children))
    return imports


def _check_domain_import(layer: str, module: str, lineno: int, target: str) -> LayerViolation | None:
    if target.startswith("."):
        return LayerViolation(layer, module, lineno, target, "relative import not allowed in domain")
    top = _top_level(target)
    if target == "gungye_wiki.domain" or target.startswith("gungye_wiki.domain.") or target in DOMAIN_TEXT_ONLY:
        return None
    if top == "gungye_wiki" or top == "scripts":
        return LayerViolation(layer, module, lineno, target, "domain must not import other layers")
    if top in FORBIDDEN_IO_MODULES:
        return LayerViolation(layer, module, lineno, target, "domain must not import I/O module")
    if top not in PURE_STDLIB:
        return LayerViolation(layer, module, lineno, target, "domain may only import pure stdlib modules")
    return None


def _check_ports_import(layer: str, module: str, lineno: int, target: str) -> LayerViolation | None:
    if target.startswith("."):
        return LayerViolation(layer, module, lineno, target, "relative import not allowed in ports")
    top = _top_level(target)
    if target == "gungye_wiki.domain" or target.startswith("gungye_wiki.domain."):
        return None
    if target == "gungye_wiki.ports" or target.startswith("gungye_wiki.ports."):
        return None
    if top == "gungye_wiki" or top == "scripts":
        return LayerViolation(layer, module, lineno, target, "ports may only import domain")
    if top in FORBIDDEN_IO_MODULES:
        return LayerViolation(layer, module, lineno, target, "ports must not import I/O module")
    if top not in PORTS_STDLIB:
        return LayerViolation(layer, module, lineno, target, "ports may only import typing/dataclass/datetime")
    return None


def _check_application_import(layer: str, module: str, lineno: int, target: str) -> LayerViolation | None:
    if target.startswith("."):
        return LayerViolation(layer, module, lineno, target, "relative import not allowed in application")
    top = _top_level(target)
    if (
        target == "gungye_wiki.domain"
        or target.startswith("gungye_wiki.domain.")
        or target == "gungye_wiki.ports"
        or target.startswith("gungye_wiki.ports.")
        or target == "gungye_wiki.application"
        or target.startswith("gungye_wiki.application.")
    ):
        return None
    if top == "gungye_wiki" or top == "scripts":
        return LayerViolation(layer, module, lineno, target, "application must not import adapters or cli")
    if top in FORBIDDEN_IO_MODULES:
        return LayerViolation(layer, module, lineno, target, "application must not import I/O module")
    if top not in PURE_STDLIB:
        return LayerViolation(layer, module, lineno, target, "application may only import pure stdlib modules")
    return None


def _check_adapters_import(layer: str, module: str, lineno: int, target: str) -> LayerViolation | None:
    if target.startswith(".") and ("application" in target.split(".") or "scripts" in target.split(".")):
        return LayerViolation(layer, module, lineno, target, "adapters must not import application or scripts")
    top = _top_level(target)
    if target == "gungye_wiki.application" or target.startswith("gungye_wiki.application."):
        return LayerViolation(layer, module, lineno, target, "adapters must not import application")
    if top == "scripts":
        return LayerViolation(layer, module, lineno, target, "adapters must not import cli/scripts")
    return None


@functools.lru_cache(maxsize=2048)
def _check_module_cached(layer: str, module: str, source: str) -> tuple[LayerViolation, ...]:
    violations: list[LayerViolation] = []
    try:
        imports = _extract_imports(source, module, layer)
    except SyntaxError as exc:
        return (
            LayerViolation(
                layer=layer,
                module=module,
                line=exc.lineno or 1,
                imported="<syntax>",
                reason=f"syntax error: {exc.msg}",
            ),
        )

    for lineno, target in imports:
        v: LayerViolation | None = None
        top = _top_level(target)
        if top == "gungye_wiki_rs":
            if (layer, module) not in RUST_IMPORTERS:
                v = LayerViolation(layer, module, lineno, target, "only accelerator modules may import gungye_wiki_rs")
        elif layer != "domain" and target.startswith("gungye_wiki.domain._"):
            v = LayerViolation(layer, module, lineno, target, "only domain may import its internal modules")
        elif top in STORE_ONLY and not (layer == "adapters" and module.startswith(("store/", "cache/", "log_rows.py"))):
            v = LayerViolation(layer, module, lineno, target, f"{top} may be imported only by store/, cache/ and log_rows.py of gungye_wiki/adapters")
        elif layer == "domain":
            v = _check_domain_import(layer, module, lineno, target)
        elif layer == "ports":
            v = _check_ports_import(layer, module, lineno, target)
        elif layer == "application":
            v = _check_application_import(layer, module, lineno, target)
        elif layer == "adapters":
            v = _check_adapters_import(layer, module, lineno, target)
        elif layer == "scripts":
            v = None
        else:
            v = LayerViolation(layer, module, lineno, target, f"unknown layer {layer!r}")
        if v is not None:
            violations.append(v)
    return tuple(violations)


def check_module_imports(layer: str, module: str, source: str) -> list[LayerViolation]:
    """Check one Python module's imports against the rules for its layer."""
    return list(_check_module_cached(layer, module, source))


def check_all_layers(layer_sources: dict[str, dict[str, str]]) -> list[LayerViolation]:
    """Validate all layers. Every required layer must have at least one module."""
    violations: list[LayerViolation] = []
    for layer in REQUIRED_LAYERS:
        modules = layer_sources.get(layer)
        if not modules:
            violations.append(
                LayerViolation(
                    layer=layer,
                    module="<empty>",
                    line=0,
                    imported="<none>",
                    reason="empty input",
                )
            )
            continue
        for module_name in sorted(modules):
            violations.extend(check_module_imports(layer, module_name, modules[module_name]))
    return violations
