"""Read Roblox project assets without handing their blobs to the text map."""

from __future__ import annotations

import base64
import binascii
import io
import json
import posixpath
import struct
import tomllib
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, IO
from xml.parsers import expat

from gungye_wiki.domain.code_facts import USES_COMPONENT, FileFacts, RefFact, SymbolFact
from gungye_wiki.domain.roblox_project import (
    BINARY_ENDINGS, BINARY_MAGIC, BINARY_NOTICE, BROKEN_PATH, BROKEN_REFERENT, CLASS_CONFLICT,
    HEADER_BYTES, JSON_ENDINGS, MANIFESTS, MEDIA_ENDINGS, SCRIPT_CLASSES, XML_BYTES, XML_ENDINGS,
    Diagnostic, Instance, Property, asset_id, pointer_kind, project_file, script_class,
)

ASSET_PARSER_VERSION = "1"
XML_LANGUAGE = "roblox-xml"
HEADER_LANGUAGE = "roblox-header"
MANIFEST_LANGUAGE = "roblox-manifest"
ASSET_LANGUAGES = frozenset({XML_LANGUAGE, HEADER_LANGUAGE})
_PROJECTION = "\x00roblox:"
_DEPTH = 128
_TEXT_BYTES = 4 * 1024 * 1024
_SOURCE_LENGTH = 200_000
_VALUE_LENGTH = 4096
_ITEM_LIMIT = 50_000
_PROPERTY_LIMIT = 150_000
_SKIPPED = frozenset({"BinaryString", "SharedStrings", "SharedString"})
_METADATA_BLOBS = frozenset({"Tags", "AttributesSerialize", "Attributes"})
_VISIBLE_PROPERTIES = frozenset({
    "Name", "Anchored", "Enabled", "Disabled", "CanCollide", "RunContext", "Archivable",
    "MeshId", "TextureID", "TextureId", "Texture", "SoundId", "AnimationId",
})


def _attributes(data: bytes) -> str:
    stream = io.BytesIO(data)

    def string() -> str:
        length, = struct.unpack("<I", stream.read(4))
        raw = stream.read(length)
        if len(raw) != length:
            raise ValueError("truncated attribute string")
        return raw.decode("utf-8", "replace")

    formats = {3: "<?", 4: "<i", 5: "<f", 6: "<d", 9: "<fi", 10: "<fifi",
               14: "<I", 15: "<fff", 16: "<ff", 17: "<fff", 27: "<ff", 28: "<ffff"}
    count, = struct.unpack("<I", stream.read(4))
    entries = []
    for _ in range(min(count, 32)):
        name = string()[:96]
        kind, = stream.read(1)
        if kind == 2:
            value: object = string()[:96]
        elif fmt := formats.get(kind):
            parts = struct.unpack(fmt, stream.read(struct.calcsize(fmt)))
            value = parts[0] if len(parts) == 1 else parts
        else:
            entries.append(f"{name} (형식 {kind})")
            break
        entries.append(f"{name}={value}")
    return ", ".join(entries)


def _metadata(name: str, text: str) -> str:
    try:
        raw = base64.b64decode("".join(text.split()), validate=True)
        if name == "Tags":
            return ", ".join(part.decode("utf-8") for part in raw.split(b"\0") if part)
        return _attributes(raw) if raw else ""
    except (binascii.Error, ValueError, struct.error):
        return ""


def asset_key(path: str, mode: str, digest: str) -> tuple[str, str, str, str]:
    return ASSET_PARSER_VERSION, posixpath.splitext(path)[1].lower(), mode, digest


def asset_language(path: str) -> str | None:
    name = posixpath.basename(path).lower()
    if name.endswith(XML_ENDINGS):
        return XML_LANGUAGE
    if name.endswith((*BINARY_ENDINGS, *MEDIA_ENDINGS)):
        return HEADER_LANGUAGE
    if name.endswith(JSON_ENDINGS) or name in MANIFESTS:
        return MANIFEST_LANGUAGE
    return None


@dataclass
class _Item:
    class_name: str
    referent: str
    parent: int | None
    line: int
    properties: list[Property] = field(default_factory=list)

    def freeze(self) -> Instance:
        return Instance(self.class_name, self.referent, self.parent, self.line, tuple(self.properties))


@dataclass
class _Value:
    kind: str
    name: str
    line: int
    depth: int
    limit: int
    chunks: list[str] = field(default_factory=list)
    length: int = 0
    value_line: int = 0


class _XML:
    def __init__(self) -> None:
        self.parser = expat.ParserCreate()
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.text
        self.parser.StartDoctypeDeclHandler = self.forbidden
        self.parser.EntityDeclHandler = self.forbidden
        self.parser.ExternalEntityRefHandler = self.forbidden
        self.items: list[_Item] = []
        self.stack: list[int] = []
        self.tags: list[str] = []
        self.skip = 0
        self.value: _Value | None = None
        self.length = 0
        self.properties = 0

    @staticmethod
    def forbidden(*_args: object) -> int:
        raise ValueError("DOCTYPE and entity declarations are forbidden")

    def save(self, prop: Property) -> None:
        self.properties += 1
        if self.properties > _PROPERTY_LIMIT:
            raise ValueError("too many Roblox properties")
        self.items[self.stack[-1]].properties.append(prop)

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        direct_property = bool(self.stack and self.tags[-2:] == ["Item", "Properties"])
        self.tags.append(tag)
        depth = len(self.tags)
        line = self.parser.CurrentLineNumber
        if depth > _DEPTH:
            raise ValueError("Roblox XML nesting limit")
        if depth == 1 and tag != "roblox":
            raise ValueError("expected a Roblox XML root")
        if self.skip:
            return
        name = attrs.get("name", "")
        metadata = tag == "BinaryString" and direct_property and name in _METADATA_BLOBS
        if tag in _SKIPPED and not metadata:
            self.skip = depth
        elif tag == "Item" and self.tags[-2:-1] in (["roblox"], ["Item"]):
            if len(self.items) >= _ITEM_LIMIT:
                raise ValueError("too many Roblox instances")
            parent = self.stack[-1] if self.stack else None
            self.stack.append(len(self.items))
            self.items.append(_Item(attrs.get("class", "")[:256], attrs.get("referent", "")[:256], parent, line))
        elif direct_property and name and len(name) <= 256:
            source = tag == "ProtectedString" and name == "Source" and self.items[self.stack[-1]].class_name in SCRIPT_CLASSES
            if source or metadata or tag in {"Ref", "Content", "ContentId"} or name in _VISIBLE_PROPERTIES | _METADATA_BLOBS:
                self.value = _Value(tag, name, line, depth, _SOURCE_LENGTH if source else _VALUE_LENGTH)

    def end(self, tag: str) -> None:
        depth = len(self.tags)
        self.tags.pop()
        if self.skip:
            if depth == self.skip:
                self.skip = 0
            return
        value = self.value
        if value is not None and value.depth == depth:
            if value.length <= value.limit:
                text = "".join(value.chunks)
                if value.kind == "BinaryString":
                    text = _metadata(value.name, text)
                self.save(Property(value.name, value.kind, text, value.line, value.value_line))
            self.value = None
        if tag == "Item" and self.tags[-1:] in (["roblox"], ["Item"]):
            self.stack.pop()

    def text(self, text: str) -> None:
        value = self.value
        if self.skip or value is None or value.length > value.limit:
            return
        value.length += len(text)
        if value.length > value.limit:
            value.chunks.clear()
            return
        self.length += len(text.encode("utf-8"))
        if self.length > _TEXT_BYTES:
            raise ValueError("Roblox XML retained text limit")
        if not value.value_line:
            value.value_line = self.parser.CurrentLineNumber
        value.chunks.append(text)


def read_xml(chunks: Iterable[bytes]) -> tuple[tuple[Instance, ...], int]:
    """Parse one XML asset, with input, nesting, and retained text independently bounded."""
    reader = _XML()
    total = 0
    for chunk in chunks:
        total += len(chunk)
        if total > XML_BYTES:
            raise ValueError("Roblox XML byte limit")
        reader.parser.Parse(chunk, False)
    reader.parser.Parse(b"", True)
    return tuple(item.freeze() for item in reader.items), reader.parser.CurrentLineNumber


def blocks(stream: IO[bytes], first: bytes = b"") -> Iterator[bytes]:
    if first:
        yield first
    while chunk := stream.read(HEADER_BYTES):
        yield chunk


def _header(path: str, data: bytes) -> tuple[str, tuple[Diagnostic, ...]]:
    ext = posixpath.splitext(path)[1].lower()
    if ext in BINARY_ENDINGS:
        if not data.startswith(BINARY_MAGIC):
            raise ValueError("missing Roblox binary signature")
        summary = "Roblox binary"
        if len(data) >= 24:
            version, classes, instances = struct.unpack_from("<HII", data, len(BINARY_MAGIC))
            summary += f", format {version}, {classes} classes, {instances} instances"
        return summary, (Diagnostic(BINARY_NOTICE, 1, summary),)
    if ext == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR" and len(data) >= 24:
        width, height = struct.unpack_from(">II", data, 16)
        return f"PNG {width} × {height}", ()
    if ext == ".fbx" and data.startswith(b"Kaydara FBX Binary  \x00\x1a\x00") and len(data) >= 27:
        return f"FBX binary {struct.unpack_from('<I', data, 23)[0]}", ()
    signatures = {
        ".fbx": (b"; FBX",), ".obj": (b"#", b"v ", b"o ", b"mtllib ", b"g "),
        ".ogg": (b"OggS",), ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
    }
    format_name = ext[1:].upper()
    recognized = data.lstrip().startswith(signatures.get(ext, ()))
    return f"{format_name} {'header' if recognized else 'unrecognized header'}", ()


def project_blob(path: str, stream: IO[bytes]) -> str:
    """Encode compact facts for the text map; raw media and skipped XML are never encoded."""
    first = stream.read(HEADER_BYTES)
    try:
        if kind := pointer_kind(first):
            return _PROJECTION + json.dumps({"summary": f"{kind} 포인터", "lines": 1})
        if path.lower().endswith(XML_ENDINGS):
            items, lines = read_xml(blocks(stream, first))
            return _PROJECTION + json.dumps({"items": [asdict(item) for item in items], "lines": lines}, ensure_ascii=False)
        summary, notices = _header(path, first)
        return _PROJECTION + json.dumps({"summary": summary, "diagnostics": [asdict(d) for d in notices], "lines": 1})
    except (ValueError, expat.ExpatError) as error:
        return _PROJECTION + json.dumps({"error": str(error)})


@dataclass(frozen=True)
class EmbeddedScript:
    path: str
    instance: str
    offset: int
    source: str


@dataclass
class _Facts:
    path: str
    symbols: list[SymbolFact] = field(default_factory=list)
    refs: list[RefFact] = field(default_factory=list)

    def edge(self, parent: str, target: str, line: int, name: str = "", *, path: str = "") -> None:
        self.refs.append(RefFact(USES_COMPONENT, parent, (path or self.path, target), line, line, name=name))

    def node(self, name: str, line: int, description: str, parent: str = "") -> None:
        self.symbols.append(SymbolFact("class", name, line, line, description))
        self.edge(parent, name, line)

    def diagnostic(self, notice: Diagnostic, parent: str = "") -> None:
        self.node(f"{notice.code}@{notice.line}.{len(self.symbols)}", notice.line, notice.detail, parent)

    def freeze(self, lines: int) -> FileFacts:
        return FileFacts(self.path, tuple(self.symbols), tuple(self.refs), line_count=lines, components_read=sum(ref.rel == USES_COMPONENT for ref in self.refs))


def _projected(raw: str) -> dict[str, Any]:
    return json.loads(raw.removeprefix(_PROJECTION))


def _instances(data: dict[str, Any]) -> list[Instance]:
    return [
        Instance(item["class_name"], item["referent"], item["parent"], item["line"],
                 tuple(Property(**value) for value in item["properties"]))
        for item in data.get("items", ())
    ]


def _label(value: str) -> str:
    return " ".join(value[:256].split()).replace(".", "．").replace("/", "／") or "Instance"


def _shown(prop: Property) -> str:
    if prop.kind == "ProtectedString" or prop.name == "Source":
        return ""
    if prop.kind == "BinaryString" and not prop.value:
        return f"{prop.name} (생략된 메타데이터)"
    if prop.name in _METADATA_BLOBS or prop.kind == "Ref" or asset_id(prop.value.strip()):
        return f"{prop.name}={prop.value[:512]}"
    if prop.name in _VISIBLE_PROPERTIES:
        return f"{prop.name}={prop.value[:96]}"
    return ""


def asset_excerpt(raw: str, line: int, line_end: int) -> str:
    """A bounded excerpt from the cited properties or lines of an embedded script."""
    data = _projected(raw)
    if "items" not in data:
        return str(data.get("summary") or data.get("error") or "")
    details = []
    for item in _instances(data):
        if line <= item.line <= line_end:
            details.append(f"{item.class_name} {item.name[:256]}")
        for prop in item.properties:
            if prop.kind == "ProtectedString" and prop.name == "Source":
                first = prop.value_line or prop.line
                for row, source in enumerate(prop.value.split("\n"), first):
                    if row > line_end or len(details) >= 32:
                        break
                    if row >= line:
                        details.append(source[:256])
            elif line <= prop.line <= line_end and (shown := _shown(prop)):
                details.append(shown)
        if len(details) >= 32:
            break
    return "\n".join(details[:32])


def _item_names(items: list[Instance]) -> list[str]:
    names: list[str] = []
    siblings = Counter((item.parent, _label(item.name)) for item in items)
    for index, item in enumerate(items):
        name = _label(item.name)
        if siblings[item.parent, name] > 1:
            name = f"{name}@{_label(item.referent)}.{index}"
        parent = names[item.parent] if item.parent is not None else "Instance"
        names.append(f"{parent}.{name}")
    return names


def _property_refs(graph: _Facts, items: list[Instance], names: list[str]) -> None:
    referents: dict[str, list[str]] = defaultdict(list)
    for item, name in zip(items, names, strict=True):
        if item.referent:
            referents[item.referent].append(name)
    assets: set[str] = set()
    for item, name in zip(items, names, strict=True):
        for prop in item.properties:
            value = prop.value.strip()
            target = ""
            if prop.kind == "Ref" and value not in {"", "null"}:
                hits = referents.get(value, ())
                if len(hits) != 1:
                    graph.diagnostic(Diagnostic(BROKEN_REFERENT, prop.line, f"{prop.name} → {value[:256]}"), name)
                    continue
                target = hits[0]
            elif identifier := asset_id(value):
                target = f"rbxassetid://{identifier}"
                if target not in assets:
                    graph.symbols.append(SymbolFact("class", target, prop.line, prop.line, "Roblox 에셋 ID"))
                    assets.add(target)
            if target:
                property_name = f"{name}.@{_label(prop.name)}"
                graph.node(property_name, prop.line, f"{prop.name} → {value[:256]}", name)
                graph.edge(property_name, target, prop.line, prop.name)


def _embedded_map(path: str, items: list[Instance], scripts: Mapping[str, EmbeddedScript]) -> str:
    root: dict[str, Any] = {"name": "game", "className": "DataModel", "children": []}
    nodes: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        node: dict[str, Any] = {"name": item.name, "className": item.class_name, "children": []}
        if f"{path}/@{index}.luau" in scripts:
            node["filePaths"] = [f"@{index}.luau"]
        parent = root if item.parent is None else nodes[item.parent]
        parent["children"].append(node)
        nodes.append(node)
    return json.dumps(root)


def asset_facts(path: str, text: str) -> tuple[FileFacts, dict[str, EmbeddedScript], str]:
    if not text.startswith(_PROJECTION):
        text = project_blob(path, io.BytesIO(text.encode("utf-8")))
    data = _projected(text)
    if error := data.get("error"):
        return FileFacts(path, error=f"parse_error: {error}"), {}, ""
    graph = _Facts(path)
    if summary := data.get("summary"):
        graph.node("Asset", 1, summary)
    for notice in data.get("diagnostics", ()):
        graph.diagnostic(Diagnostic(**notice), "Asset")
    items = _instances(data)
    names = _item_names(items)
    scripts: dict[str, EmbeddedScript] = {}
    for index, (item, name) in enumerate(zip(items, names, strict=True)):
        parent = names[item.parent] if item.parent is not None else ""
        details = [shown for prop in item.properties if (shown := _shown(prop)) and prop.name != "Name"]
        graph.node(name, item.line, "; ".join((item.class_name, *details))[:1024], parent)
        if item.class_name in SCRIPT_CLASSES:
            for prop in item.properties:
                if prop.kind == "ProtectedString" and prop.name == "Source" and prop.value:
                    virtual = f"{path}/@{index}.luau"
                    scripts[virtual] = EmbeddedScript(path, name, (prop.value_line or prop.line) - 1, prop.value)
                    break
    _property_refs(graph, items, names)
    return graph.freeze(data["lines"]), scripts, _embedded_map(path, items, scripts) if scripts else ""


def _json_object(text: str) -> dict[str, Any]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def _json_lines(text: str) -> Iterator[tuple[str, int]]:
    """Visit JSON keys in source order while letting the standard decoder read strings."""
    decoder = json.JSONDecoder()
    index, line = 0, 1
    while index < len(text):
        char = text[index]
        if char == '"':
            key, end = decoder.raw_decode(text, index)
            index = end
            while index < len(text) and text[index] in " \t\r\n":
                line += text[index] == "\n"
                index += 1
            if index < len(text) and text[index] == ":":
                yield key, line - text[end:index].count("\n")
        else:
            line += char == "\n"
            index += 1


def _rojo_nodes(
    node: dict[str, Any], chain: tuple[str, ...] = (),
) -> Iterator[tuple[tuple[str, ...], dict[str, Any]]]:
    if len(chain) >= _DEPTH:
        raise ValueError("Rojo tree nesting limit")
    yield chain, node
    for child, value in node.items():
        if not child.startswith("$") and isinstance(value, dict):
            yield from _rojo_nodes(value, (*chain, child))


def _rojo_path_lines(text: str) -> dict[tuple[str, ...], int]:
    """Find each mount key under its own Rojo instance in already validated JSON."""
    decoder = json.JSONDecoder()
    lines: dict[tuple[str, ...], int] = {}
    index, line = 0, 1

    def space() -> None:
        nonlocal index, line
        while index < len(text) and text[index] in " \t\r\n":
            line += text[index] == "\n"
            index += 1

    def visit(chain: tuple[str, ...]) -> None:
        nonlocal index, line
        if len(chain) >= _DEPTH:
            raise ValueError("Rojo tree nesting limit")
        index += 1
        space()
        while text[index] != "}":
            key_line = line
            key, index = decoder.raw_decode(text, index)
            space()
            index += 1
            space()
            if chain and key == "$path":
                lines[chain[1:]] = key_line
            descend = (not chain and key == "tree") or (bool(chain) and not key.startswith("$"))
            if descend and text[index] == "{":
                visit((*chain, key))
            else:
                _, end = decoder.raw_decode(text, index)
                line += text.count("\n", index, end)
                index = end
            space()
            if text[index] == ",":
                index += 1
                space()
        index += 1

    space()
    visit(())
    return lines


def mount_path(folder: str, value: str) -> str:
    if not value or value.startswith("/") or "\\" in value or ":" in value or "\x00" in value:
        return ""
    path = posixpath.normpath(posixpath.join(folder, value))
    return "" if path == ".." or path.startswith("../") else path


def _mount_target(value: object) -> tuple[str, bool]:
    if isinstance(value, str):
        return value, False
    if isinstance(value, dict) and isinstance(optional := value.get("optional"), str):
        return optional, True
    return "", False


_PROJECT_PATHS = "\x00"


def project_text(text: str) -> str:
    return text.split(_PROJECT_PATHS, 1)[0]


def project_inventory(
    files: dict[str, str], paths: Collection[str], *, mountable: Callable[[str], bool] | None = None,
) -> None:
    """Include committed existence in the cache key without adding unrelated files to the readers."""
    folders: set[str] = {"."}
    for path in paths:
        folder = posixpath.dirname(path.rstrip("/"))
        while folder and folder not in folders:
            folders.add(folder)
            folder = posixpath.dirname(folder)
    for path, text in files.items():
        if not project_file(path):
            continue
        try:
            tree = _json_object(text).get("tree")
            if not isinstance(tree, dict):
                continue
            folder = posixpath.dirname(path)
            mounts = {mount_path(folder, _mount_target(node.get("$path"))[0]) for _, node in _rojo_nodes(tree)}
        except (ValueError, RecursionError):
            continue
        known = [m for m in mounts if m in folders or m + "/" in paths or m in paths and (mountable is None or mountable(m))]
        files[path] = text + _PROJECT_PATHS + json.dumps(sorted(known))


def _known_class(path: str, files: Mapping[str, str]) -> str:
    stem, extension = posixpath.splitext(path)
    sidecar = stem.removesuffix(".server").removesuffix(".client") + ".meta.json"
    candidates = (path, sidecar) if extension.lower() in {".lua", ".luau"} else (path, path + "/init.meta.json")
    for candidate in candidates:
        if candidate.lower().endswith((".meta.json", ".model.json")):
            if text := files.get(candidate):
                try:
                    data = _json_object(text)
                    kind = data.get("className", data.get("ClassName"))
                    if isinstance(kind, str):
                        return kind
                except (ValueError, RecursionError):
                    pass
    if path.lower().endswith((".lua", ".luau")):
        return script_class(path)
    if path.lower().endswith(XML_ENDINGS) and (raw := files.get(path, "")).startswith(_PROJECTION):
        roots = [item for item in _projected(raw).get("items", ()) if item["parent"] is None]
        return roots[0]["class_name"] if len(roots) == 1 else ""
    for suffix in (".server", ".client", ""):
        for ending in (".luau", ".lua"):
            if (script := posixpath.join(path, f"init{suffix}{ending}")) in files:
                return script_class(script)
    return ""


def _rojo_facts(graph: _Facts, text: str, files: Mapping[str, str]) -> None:
    raw, _, inventory = text.partition(_PROJECT_PATHS)
    data = _json_object(raw)
    tree = data.get("tree")
    if not isinstance(tree, dict):
        raise ValueError("expected a Rojo project tree")
    known = set(json.loads(inventory)) if inventory else set(files)
    if not inventory:
        for path in files:
            while path := posixpath.dirname(path):
                known.add(path)
        known.add(".")
    lines = _rojo_path_lines(raw)
    root = _label(str(data.get("name") or "game"))
    for chain, node in _rojo_nodes(tree):
        if "$path" not in node:
            continue
        line = lines.get(chain, 1)
        name = ".".join((root, *map(_label, chain)))
        value, optional = _mount_target(node["$path"])
        path = mount_path(posixpath.dirname(graph.path), value)
        declared = node.get("$className")
        description = f"Rojo $path {value[:512]}"
        if isinstance(declared, str):
            description += f" · {declared[:256]}"
        graph.node(f"Rojo.{name}", line, description)
        if path not in known:
            if not optional or not path:
                graph.diagnostic(Diagnostic(BROKEN_PATH, line, f"{name} → {value[:512]}"), f"Rojo.{name}")
            continue
        if path in files and path != graph.path:
            graph.refs.append(RefFact("imports", "", (path, ""), line, line, name="$path"))
        inferred = _known_class(path, files)
        if isinstance(declared, str) and inferred and declared != inferred:
            graph.diagnostic(Diagnostic(CLASS_CONFLICT, line, f"{declared[:256]} ↔ {inferred} ({path})"), f"Rojo.{name}")


def _manifest_entries(data: dict[str, Any]) -> Iterator[tuple[str, str, str]]:
    for section in ("package", "dependencies", "server-dependencies", "dev-dependencies", "tools"):
        values = data.get(section)
        if isinstance(values, dict):
            for key, value in values.items():
                if isinstance(value, str) and (section != "package" or key in {"name", "version", "realm"}):
                    yield section, key, value
        elif section == "package" and isinstance(values, list):
            for package in values:
                if not isinstance(package, dict) or not isinstance(name := package.get("name"), str):
                    continue
                yield section, "name", f"{name}@{package.get('version', '')}"
                for dependency in package.get("dependencies", ()):
                    if isinstance(dependency, list) and all(isinstance(part, str) for part in dependency):
                        yield "locked-dependency", "dependencies", f"{name} → {' '.join(dependency)}"
    if isinstance(std := data.get("std"), str):
        yield "selene", "std", std


def manifest_facts(path: str, text: str, files: Mapping[str, str]) -> FileFacts:
    graph = _Facts(path)
    lines = project_text(text).count("\n") + 1
    try:
        if project_file(path):
            _rojo_facts(graph, text, files)
        elif path.lower().endswith(JSON_ENDINGS):
            data = _json_object(text)
            keys = dict(_json_lines(text))
            kind = data.get("className", data.get("ClassName"))
            if isinstance(kind, str):
                graph.node("Metadata", keys.get("className", keys.get("ClassName", 1)), kind[:256])
            for attr in ("attributes", "Attributes", "properties", "Properties", "tags", "Tags"):
                values = data.get(attr)
                if isinstance(values, (dict, list)):
                    graph.node(f"Metadata.{attr}", keys.get(attr, 1), ", ".join(str(k)[:96] for k in list(values)[:32]))
        else:
            data = tomllib.loads(text)
            locations: dict[str, deque[int]] = defaultdict(deque)
            for line, row in enumerate(text.splitlines(), 1):
                if "=" in row:
                    locations[row.partition("=")[0].strip().strip('"').strip("'")].append(line)
            for index, (section, key, value) in enumerate(_manifest_entries(data)):
                location = locations[key]
                line = (location.popleft() if len(location) > 1 else location[0]) if location else 1
                graph.node(f"{section}.{_label(key)}@{index}", line, f"{key} = {value[:512]}")
    except (ValueError, RecursionError, TypeError) as error:
        return FileFacts(path, error=f"parse_error: {error}")
    if not graph.symbols:
        graph.node("Manifest", 1, posixpath.basename(path))
    return graph.freeze(lines)
