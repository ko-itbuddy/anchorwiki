"""A private copy of the files that were read, laid out so that a server can open it.

Nothing else of the repository is there: no build file a server could run, no installed
packages, no editor settings, and the repository itself is never written to.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname
from xml.sax.saxutils import quoteattr

_STUBS = Path(__file__).resolve().parent / "stubs"
STUB_DIR = "anchorwiki-stubs"
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_NAMED_IMPORT = re.compile(r"import\s*(?:type\s*)?\{([^}]*)\}\s*from\s*['\"]([^'\".][^'\"]*)['\"]")
_JSON_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|,(?=\s*+(?:(?://[^\n]*+|(?>/\*.*?\*/))\s*+)*+[}\]])', re.DOTALL)


def is_ts_config(name: str) -> bool:
    return posixpath.basename(name) in ("tsconfig.json", "jsconfig.json")


def read_jsonc(text: str) -> Any:
    """JSON with comments and trailing commas, as TypeScript configs are written."""
    return json.loads(_JSON_TOKEN.sub(lambda m: m.group() if m.group().startswith('"') else " ", text))


def _compiler_options(files: dict[str, str], name: str, seen: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Only `baseUrl` and `paths`, made relative to the config, following `extends` inside the source."""
    try:
        data = read_jsonc(files[name])
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    here = posixpath.dirname(name)
    found: dict[str, Any] = {}
    parents = data.get("extends") or []
    for parent in [parents] if isinstance(parents, str) else parents:
        target = posixpath.normpath(posixpath.join(here, str(parent)))
        target = target if target in files else target + ".json"
        if str(parent).startswith(".") and target in files and target not in seen:
            found.update(_compiler_options(files, target, seen | {name}))
    options = data.get("compilerOptions")
    options = options if isinstance(options, dict) else {}
    if isinstance(options.get("baseUrl"), str):
        found["baseUrl"] = posixpath.normpath(posixpath.join(here, options["baseUrl"]))
    if isinstance(options.get("paths"), dict):
        found["paths"] = options["paths"]
        found["pathsFrom"] = found.get("baseUrl", here)
    # `references` of a solution file: the aliases are usually in the app's own config.
    for entry in data.get("references") or []:
        target = posixpath.normpath(posixpath.join(here, str(entry.get("path", "")))) if isinstance(entry, dict) else ""
        target = target if target in files else posixpath.join(target, "tsconfig.json")
        if target in files and target not in seen and target != name:
            for key, value in _compiler_options(files, target, seen | {name}).items():
                found.setdefault(key, value)
    return found


def _inside(path: str) -> bool:
    return not path.startswith(("/", "../")) and path != ".." and ":" not in path


class Workspace:
    """`files` maps a path in the source to its text; paths and texts of answers come back the same way."""

    def __init__(
        self, root: Path, language: str, files: dict[str, str], libraries: Sequence[Path] = ()
    ) -> None:
        self.root = root
        self._libraries = libraries  # jars that take the place of the Java stubs for Spring
        self.files = files
        self._lines: dict[str, list[str]] = {}
        root.mkdir(parents=True)
        for name, text in files.items():
            if _inside(posixpath.normpath(name)) and not name.endswith(".json"):
                self._write(name, text)
        layout = {"java": self._java, "typescript": self._typescript, "angular": self._angular}
        layout.get(language, lambda: None)()  # Python and PHP need only their files

    def _write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")

    def _angular(self) -> None:
        """The compiler gives up a component whose constructor takes a type it cannot find, so
        every name imported from a library that is not here is declared as an empty class."""
        package = "node_modules/@angular/core"
        core = (_STUBS / "angular" / "index.d.ts").read_text(encoding="utf-8")
        names: dict[str, set[str]] = {}
        for text in self.files.values():
            for listed, module in _NAMED_IMPORT.findall(text):
                found = {part.split(" as ")[0].strip().removeprefix("type ") for part in listed.split(",")}
                names.setdefault(module, set()).update(n for n in found if n.isidentifier())
        declared = set("".join(c if c.isalnum() or c == "_" else " " for c in core).split())
        core += "".join(
            f"export declare class {n} {{}}\n" for n in sorted(names.pop("@angular/core", ()))
            if n not in declared)
        folders = {part for name in self.files for part in name.split("/")[:-1]}
        aliases = [alias.rstrip("*") for name in self.files if is_ts_config(name)
                   for alias in _compiler_options(self.files, name).get("paths", {})]
        for module in sorted(names):
            # Written in the source itself, under an alias or a base folder: the real one is there.
            if module.split("/")[0] in folders or any(module.startswith(a) for a in aliases):
                continue
            classes = "".join(f"  export class {n} {{}}\n" for n in sorted(names[module]))
            label = "".join(c if c.isalnum() or c == "_" else "-" for c in module)
            self._write(f"{STUB_DIR}/{label}.d.ts", f"declare module '{module}' {{\n{classes}}}\n")
        self._write(f"{package}/package.json", json.dumps(
            {"name": "@angular/core", "version": "22.3.4", "types": "index.d.ts"}))
        self._write(f"{package}/index.d.ts", core)
        self._typescript(stubs=False)

    def _typescript(self, stubs: bool = True) -> None:
        folders_of_stubs = ["ts", *(["vue"] if any(n.endswith(".vue") for n in self.files) else [])]
        for stub in [s for kind in folders_of_stubs for s in sorted((_STUBS / kind).glob("*.d.ts"))] if stubs else []:
            self._write(f"{STUB_DIR}/{stub.name}", stub.read_text(encoding="utf-8"))
        configs = [n for n in self.files if is_ts_config(n)]
        folders = {posixpath.dirname(n): n for n in sorted(configs)}  # tsconfig wins over jsconfig
        folders.setdefault("", "")
        for folder, name in folders.items():
            up = posixpath.relpath(".", folder or ".")
            options: dict[str, Any] = {
                "allowJs": True, "noEmit": True, "jsx": "preserve", "target": "esnext", "module": "esnext",
                "moduleResolution": "bundler", "experimentalDecorators": True, "esModuleInterop": True,
                "resolveJsonModule": True, "skipLibCheck": True, "types": [], "strict": False,
            }
            if not stubs:
                options["lib"] = ["esnext", "dom"]
            read = _compiler_options(self.files, name) if name else {}
            counted_from = folder or "."  # `paths` count from `baseUrl` when there is one
            if (base := read.get("baseUrl")) is not None and _inside(base):
                options["baseUrl"] = posixpath.relpath(base, folder or ".")
                counted_from = base
            if "paths" in read:
                start = read["pathsFrom"]
                options["paths"] = {
                    alias: ["./" + posixpath.relpath(posixpath.join(start, t), counted_from) for t in targets
                            if isinstance(t, str) and _inside(posixpath.normpath(posixpath.join(start, t)))]
                    for alias, targets in read["paths"].items() if isinstance(targets, list)
                }
            self._write(posixpath.join(folder, "tsconfig.json"), json.dumps({
                "compilerOptions": options,
                "include": ["./**/*", f"{up}/{STUB_DIR}/*.d.ts"],
                "angularCompilerOptions": {"strictTemplates": True},
            }))

    def _java(self) -> None:
        for stub in sorted((_STUBS / "java").rglob("*.java")):
            if self._libraries and "cloud" not in stub.parts:
                continue
            self._write(f"{STUB_DIR}/{stub.relative_to(_STUBS / 'java').as_posix()}", stub.read_text(encoding="utf-8"))
        roots = {STUB_DIR}
        for name, text in self.files.items():
            if not name.endswith(".java") or not _inside(posixpath.normpath(name)):
                continue
            declared = _PACKAGE.search(text)
            package = declared.group(1).replace(".", "/") if declared else ""
            folder = posixpath.dirname(name)
            if folder == package or folder.endswith("/" + package) or not package:
                roots.add(folder[: len(folder) - len(package)].strip("/") if package else folder)
        # A source folder inside another one is not allowed: the outer one leaves it out.
        entries = "".join(
            f'<classpathentry kind="src" path={quoteattr(r)} excluding={quoteattr(self._below(r, roots))}/>'
            for r in sorted(roots)
        )
        entries += "".join(
            f'<classpathentry kind="lib" path={quoteattr(p.as_posix())}/>' for p in self._libraries)
        self._write(".project", (
            "<projectDescription><name>source</name><buildSpec><buildCommand><name>org.eclipse.jdt.core.javabuilder"
            "</name></buildCommand></buildSpec><natures><nature>org.eclipse.jdt.core.javanature</nature></natures>"
            "</projectDescription>"))
        self._write(".classpath", (
            f"<classpath>{entries}"
            '<classpathentry kind="con" path="org.eclipse.jdt.launching.JRE_CONTAINER"/>'
            '<classpathentry kind="output" path="anchorwiki-bin"/></classpath>'))

    @staticmethod
    def _below(root: str, roots: set[str]) -> str:
        start = f"{root}/" if root else ""
        inner = [r[len(start):] + "/" for r in sorted(roots) if r != root and r.startswith(start)]
        return "|".join([*inner, *([] if root else ["anchorwiki-bin/"])])

    # ---- positions: the parser counts UTF-8 bytes, servers count UTF-16 units ----

    def uri(self, name: str) -> str:
        return (self.root / name).as_uri()

    def name_of(self, uri: str) -> str | None:
        """Path inside the copy, or None."""
        parts = urlsplit(uri)
        if parts.scheme != "file":
            return None
        path = url2pathname(parts.path)  # undoes the percent signs itself
        try:
            return Path(path).resolve().relative_to(self.root).as_posix()
        except (ValueError, OSError):
            return None

    def _line(self, name: str, row: int) -> str:
        if name not in self._lines:
            text = self.files.get(name)
            if text is None:
                text = (self.root / name).read_text(encoding="utf-8")
            self._lines[name] = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        lines = self._lines[name]
        return lines[row] if row < len(lines) else ""

    def to_server(self, name: str, row: int, column: int) -> dict[str, int]:
        before = self._line(name, row).encode("utf-8")[:column].decode("utf-8", "ignore")
        return {"line": row, "character": len(before.encode("utf-16-le")) // 2}

    def from_server(self, name: str, position: dict[str, int]) -> tuple[int, int]:
        row = position["line"]
        units = self._line(name, row).encode("utf-16-le")[: position["character"] * 2]
        return row, len(units.decode("utf-16-le", "ignore").encode("utf-8"))
