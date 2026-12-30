"""The bounded project facts that a Roblox source can expose."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass

LUA_ENDINGS = (".lua", ".luau")
ROBLOX_KINDS = frozenset({"roblox", "roblox-project"})
_VENDOR_FOLDERS = frozenset({"serverpackages", "devpackages", "_index", "wallypackages"})
_WALLY_ROOTS = frozenset({"packages", "serverpackages", "devpackages"})
XML_ENDINGS = (".rbxlx", ".rbxmx")
BINARY_ENDINGS = (".rbxl", ".rbxm")
MEDIA_ENDINGS = (".fbx", ".obj", ".png", ".ogg", ".mp3")
MANIFESTS = frozenset({"wally.toml", "wally.lock", "aftman.toml", "rokit.toml", "selene.toml"})
JSON_ENDINGS = (".project.json", ".meta.json", ".model.json")
SCRIPT_CLASSES = frozenset({"Script", "LocalScript", "ModuleScript"})
BINARY_MAGIC = b"<roblox!\x89\xff\r\n\x1a\n"
HEADER_BYTES = 64 * 1024
XML_BYTES = 64 * 1024 * 1024

BROKEN_PATH = "R01_broken_rojo_path"
CLASS_CONFLICT = "R02_rojo_class_conflict"
BINARY_NOTICE = "R03_binary_place_notice"
BROKEN_REFERENT = "R04_broken_referent"


@dataclass(frozen=True)
class Property:
    name: str
    kind: str
    value: str
    line: int
    value_line: int = 0


@dataclass(frozen=True)
class Instance:
    class_name: str
    referent: str
    parent: int | None
    line: int
    properties: tuple[Property, ...]

    @property
    def name(self) -> str:
        return next((p.value for p in self.properties if p.name == "Name" and p.value), self.class_name)


@dataclass(frozen=True)
class Diagnostic:
    code: str
    line: int
    detail: str


def asset_id(value: str) -> str:
    rest = value.removeprefix("rbxassetid://")
    return rest if rest != value and rest.isascii() and rest.isdecimal() and len(rest) <= 24 else ""


def annex_pointer(raw: bytes) -> bool:
    if len(raw) > 4096 or b"\0" in raw or len(raw.splitlines()) != 1:
        return False
    path = raw.strip().replace(b"\\", b"/")
    return b"/.git/annex/objects/" in b"/" + path or path.startswith(b"/annex/objects/")


def pointer_kind(raw: bytes) -> str:
    if raw.startswith(b"version https://git-lfs.github.com/spec/v1\n") or raw.startswith(
        b"version https://git-lfs.github.com/spec/v1\r\n"
    ):
        return "Git LFS"
    return "git-annex" if annex_pointer(raw) else ""


def opaque_asset(path: str) -> bool:
    return path.lower().endswith((*XML_ENDINGS, *BINARY_ENDINGS, *MEDIA_ENDINGS))


def project_file(path: str) -> bool:
    return path.lower().endswith(".project.json")


def project_marker(path: str) -> bool:
    lower = path.lower()
    return lower.endswith((".project.json", ".luau", *XML_ENDINGS, *BINARY_ENDINGS)) or lower.rsplit("/", 1)[-1] == "wally.toml"


def wally_roots(paths: Iterable[str]) -> frozenset[str]:
    """Use the spelling of each indexed folder so Packages and packages can coexist."""
    roots = set()
    for path in paths:
        folders = path.split("/")[:-1]
        for index in range(1, len(folders)):
            if folders[index].lower() == "_index" and folders[index - 1].lower() in _WALLY_ROOTS:
                roots.add("/".join(folders[:index]))
    return frozenset(roots)


def _wally_index_link(link: str) -> bool:
    prefix = 'require(script.Parent._Index["'
    suffix = '"])'
    if not link.startswith(prefix) or not link.endswith(suffix):
        return False
    keys = link[len(prefix):-len(suffix)].split('"]["')
    return len(keys) in (1, 2) and all(key and '"' not in key and "\\" not in key for key in keys)


def _wally_type_export(line: str) -> bool:
    if not line.startswith("export type "):
        return False
    declaration, separator, reference = line.removeprefix("export type ").rpartition(" = REQUIRED_MODULE.")
    name, generic, parameters = reference.partition("<")
    if not separator or not name.isascii() or not name.isidentifier():
        return False
    if not generic:
        return declaration == name
    if not declaration.startswith(name + "<") or not parameters.endswith(">"):
        return False
    if not all(item.strip().removesuffix("...").isidentifier() for item in parameters[:-1].split(",")):
        return False
    generics = declaration[len(name):].replace("->", "")
    depth = 0
    for index, char in enumerate(generics):
        if char == "<":
            depth += 1
        elif char == ">":
            depth -= 1
            if depth == 0:
                return index == len(generics) - 1
    return False


def wally_wrapper(text: str) -> bool:
    """Recognize Wally's generated links to the sibling package index."""
    lines = []
    for line in text.removeprefix("\ufeff").split("\n"):
        line = line.strip()
        if line.startswith("--[") and line[3:].lstrip("=").startswith("["):
            return False
        if line and not line.startswith("--"):
            lines.append(line.removesuffix(";").rstrip())
    if len(lines) == 1:
        return lines[0].startswith("return ") and _wally_index_link(lines[0].removeprefix("return "))
    assignment = "local REQUIRED_MODULE = "
    return (
        len(lines) >= 2
        and lines[0].startswith(assignment)
        and _wally_index_link(lines[0].removeprefix(assignment))
        and lines[-1] == "return REQUIRED_MODULE"
        and all(_wally_type_export(line) for line in lines[1:-1])
    )


def vendor_path(path: str, indexed: Collection[str] = (), *, text: str = "") -> bool:
    parent, _, name = path.rpartition("/")
    if parent in indexed and name.lower().endswith(LUA_ENDINGS) and wally_wrapper(text):
        return True
    return not _VENDOR_FOLDERS.isdisjoint(path.lower().split("/")[:-1])


def vendor_script(path: str, indexed: Collection[str] = (), *, text: str = "") -> bool:
    return path.lower().endswith(LUA_ENDINGS) and vendor_path(path, indexed, text=text)


def script_class(path: str) -> str:
    stem = path.lower().rsplit(".", 1)[0]
    if stem.endswith(".server"):
        return "Script"
    if stem.endswith(".client"):
        return "LocalScript"
    return "ModuleScript"
