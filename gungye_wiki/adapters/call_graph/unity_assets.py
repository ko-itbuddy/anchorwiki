"""Unity `.meta`, `.unity`, `.prefab`, and `.asset` YAML reader using `yaml_tree.parse_yaml`."""

from __future__ import annotations

import json
import posixpath
from collections.abc import Collection, Iterator, Mapping
from dataclasses import asdict

from gungye_wiki.adapters.route_map.syntax import Node, line, named, parse_loosely, walk
from gungye_wiki.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml
from gungye_wiki.domain.code_facts import USES_COMPONENT, FileFacts, RefFact
from gungye_wiki.domain.route_map import Unread
from gungye_wiki.domain.signs import is_word
from gungye_wiki.domain.unity_project import BINARY_NOTICE, BUILTIN_GUIDS, unity_extension, unity_language, unity_vendor
from gungye_wiki.domain.unity_yaml import (
    UnityAssetRef,
    UnityEventCall,
    UnityFileMap,
    UnityScriptLink,
    asset_path_from_meta,
    is_unity_guid,
    is_unity_text_yaml,
    pick_primary_class,
    strip_unity_headers,
)

PACKED = "\n# gungye_wiki unity projection "

def _meta_guid(content: str) -> str:
    waiting = False
    for row in content.split("\n"):
        if waiting and not row.strip():
            continue
        field = row[:5].lower() == "guid:"
        candidate = row[5:] if field else row if waiting else ""
        guid = candidate.strip().lower()
        if is_unity_guid(guid):
            return guid
        waiting = field and not candidate.strip()
    return ""


def _guid_references(content: str) -> Iterator[tuple[int, str]]:
    for line, row in enumerate(content.splitlines(), 1):
        for at, char in enumerate(row):
            if char not in "gG" or row[at:at + 4].lower() != "guid" or (at and is_word(row[at - 1])):
                continue
            start = at + 4
            while start < min(at + 8, len(row)) and not is_word(row[start]):
                start += 1
            end = start + 32
            guid = row[start:end].lower()
            if start > at + 4 and is_unity_guid(guid) and (end == len(row) or not is_word(row[end])):
                yield line, guid


def _document_starts(content: str) -> Iterator[int]:
    at = 0
    for row in content.split("\n"):
        if row.startswith("--- !u!"):
            yield at
        at += len(row) + 1


def pack_unity(
    path: str, projection: str, *, truncated: bool = False, excluded_document: int | None = None,
) -> str:
    facts = extract_unity_file(path, projection, truncated=truncated, excluded_document=excluded_document)
    return projection + PACKED + json.dumps(asdict(facts) if facts else None, separators=(",", ":"))


def _unpack(path: str, raw: str) -> tuple[str, UnityFileMap | None]:
    projection, sep, payload = raw.rpartition(PACKED)
    if not sep:
        return raw, extract_unity_file(path, raw)
    try:
        facts = json.loads(payload)
        if facts is not None:
            return projection, UnityFileMap(
                tuple(UnityScriptLink(**item) for item in facts["scripts"]),
                tuple(UnityEventCall(**item) for item in facts["events"]),
                tuple(UnityAssetRef(**item) for item in facts["refs"]),
                tuple(facts.get("unread", ())),
            )
    except (ValueError, TypeError, KeyError):
        return projection, extract_unity_file(path, projection)
    return projection, None


def read_meta_guids(files: Mapping[str, str]) -> dict[str, str]:
    """Map lowercase Unity GUIDs from `.meta` files to their repo-relative asset paths."""
    guids: dict[str, str] = {}
    for rel_path, content in sorted(files.items()):
        if not rel_path.endswith(".meta"):
            continue
        if guid := _meta_guid(content):
            guids[guid] = asset_path_from_meta(rel_path)
    return guids


def _collect_events(entry: Entry, path: str, events: list[UnityEventCall]) -> None:
    calls_entry = entry.children.get("m_Calls")
    if calls_entry is not None and calls_entry.members:
        for item in calls_entry.members:
            target = item.children.get("m_Target")
            method = item.children.get("m_MethodName")
            if target is None or method is None:
                continue
            target_id = (target.children.get("fileID") or Entry()).value.strip()
            method_name = method.value.strip()
            if target_id and target_id != "0" and method_name:
                events.append(UnityEventCall(path, method.line or item.line, target_id, method_name))


def _walk_entry(
    entry: Entry,
    path: str,
    file_id: str,
    scripts: list[UnityScriptLink],
    events: list[UnityEventCall],
    refs: list[UnityAssetRef],
    *,
    field_name: str = "",
    in_root: bool = False,
    scripted: bool = True,
) -> None:
    for key, child in entry.children.items():
        if scripted and key == "m_Script" and child.children:
            guid_entry = child.children.get("guid")
            guid = guid_entry.value.strip().lower() if guid_entry is not None else ""
            if is_unity_guid(guid):
                scripts.append(UnityScriptLink(path, child.line or (guid_entry.line if guid_entry else 1), guid, file_id))
            continue
        if key == "m_PersistentCalls":
            _collect_events(child, path, events)
            continue
        if not in_root and child.children:
            guid_entry = child.children.get("guid")
            guid = guid_entry.value.strip().lower() if guid_entry is not None else ""
            if is_unity_guid(guid):
                refs.append(UnityAssetRef(path, child.line or (guid_entry.line if guid_entry else 1), guid, key))
                continue
        if child.children or child.members:
            _walk_entry(child, path, file_id, scripts, events, refs, field_name=key, scripted=scripted)
    for member in entry.members:
        if member.children:
            _walk_entry(member, path, file_id, scripts, events, refs, field_name=field_name, scripted=scripted)


def extract_unity_file(
    path: str, text: str, *, truncated: bool = False, excluded_document: int | None = None,
) -> UnityFileMap | None:
    """Parse each serialized object independently and preserve its file ID and line."""
    if excluded_document is None and not is_unity_text_yaml(text) and not path.endswith(".meta"):
        return None
    scripts: list[UnityScriptLink] = []
    events: list[UnityEventCall] = []
    refs: list[UnityAssetRef] = []
    unread = []
    cuts = list(_document_starts(text)) or [0]
    before = text.count("\n", 0, cuts[0])
    for start, end in zip(cuts, [*cuts[1:], len(text)]):
        chunk = text[start:end]
        if truncated and excluded_document is None and end == len(text):
            unread.append(before + 1)
            break
        normalized, headers = strip_unity_headers(chunk)
        try:
            docs = parse_yaml(normalized)
        except (YamlUnread, RecursionError):
            unread.append(before + 1)
            docs = []
        for doc in docs:
            header = headers[0] if headers else None
            file_id = header.file_id if header else ""
            scripted = header is None or header.class_id in {"", "114", "2089858483"}
            if not _read_object(doc, path, file_id, before, scripts, events, refs, scripted=scripted):
                unread.append(before + 1)
        before += chunk.count("\n")
    if excluded_document is not None:
        unread.append(excluded_document)
    return UnityFileMap(tuple(scripts), tuple(events), tuple(refs), tuple(dict.fromkeys(unread)))


def _read_object(
    doc: Entry, path: str, file_id: str, before: int, scripts: list[UnityScriptLink],
    events: list[UnityEventCall], refs: list[UnityAssetRef], *, scripted: bool,
) -> bool:
    local_scripts: list[UnityScriptLink] = []
    local_events: list[UnityEventCall] = []
    local_refs: list[UnityAssetRef] = []
    try:
        _walk_entry(doc, path, file_id, local_scripts, local_events, local_refs, in_root=True, scripted=scripted)
    except RecursionError:
        return False
    scripts.extend(UnityScriptLink(x.file, x.line + before, x.guid, x.file_id) for x in local_scripts)
    events.extend(UnityEventCall(x.file, x.line + before, x.target_file_id, x.method_name) for x in local_events)
    refs.extend(UnityAssetRef(x.file, x.line + before, x.guid, x.field_name) for x in local_refs)
    return True


def _asset_imports(
    path: str, parsed: UnityFileMap, files: Mapping[str, str], guids: Mapping[str, str],
) -> list[RefFact]:
    refs = []
    seen: set[tuple[int, str]] = set()
    for entry in parsed.refs:
        target = guids.get(entry.guid)
        if target and target != path and target in files and not target.lower().endswith(".cs"):
            key = entry.line, target
            if key not in seen:
                seen.add(key)
                refs.append(RefFact("imports", "", (target, ""), entry.line, entry.line, name=target))
    return refs


def unity_diagnostics(repo: str, files: Mapping[str, str], inventory: Collection[str]) -> list[Unread]:
    guids = read_meta_guids(files)
    known = guids.keys() | BUILTIN_GUIDS
    notices = []
    unparsed = []
    vendors = sorted(path for path in inventory if unity_vendor(path))
    if vendors:
        notices.append(Unread(repo, vendors[0], "U05_unindexed_vendor_guard"))
    for path, raw in files.items():
        if not unity_language(path) and not path.lower().endswith(".cs"):
            continue
        if "Assets" in path.split("/")[:-1] and not path.endswith(".meta") and path + ".meta" not in inventory:
            notices.append(Unread(repo, path, "U01_missing_meta", (1, 1)))
        if raw == BINARY_NOTICE:
            notices.append(Unread(repo, path, BINARY_NOTICE, (1, 1)))
            unparsed.append(path)
            continue
        if not unity_language(path):
            continue
        content, facts = _unpack(path, raw)
        if facts is not None:
            notices.extend(Unread(repo, path, "U04_quality_floor", (line, line)) for line in facts.unread)
            references = [(item.guid, item.line) for item in facts.refs]
            references.extend((script.guid, script.line) for script in facts.scripts)
        else:
            references = [(guid, line) for line, guid in _guid_references(content)]
        for guid, line in sorted(set(references)):
            if guid not in known:
                notices.append(Unread(repo, path, "U02_broken_guid", (line, line)))
        if (path.endswith(".meta") and not _meta_guid(content) and not content.startswith("Unity asset pointer")
                and not (facts and facts.unread)):
            unparsed.append(path)
    if unparsed:
        notices.append(Unread(repo, min(unparsed), "U04_quality_floor", (1, 1)))
    return notices


def _json_objects(files: Mapping[str, str]) -> dict[str, dict[str, object]]:
    objects = {}
    for path, content in files.items():
        if unity_extension(path) not in {".json", ".asmdef", ".asmref", ".inputactions", ".shadergraph"} or not unity_language(path):
            continue
        try:
            value = json.loads(content)
        except (ValueError, RecursionError):
            continue
        if isinstance(value, dict):
            objects[path] = value
    return objects


def _named_targets(objects: Mapping[str, dict[str, object]]) -> dict[str, str]:
    names: dict[str, list[str]] = {}
    for path, obj in objects.items():
        if path.endswith((".asmdef", "/package.json")) and isinstance(name := obj.get("name"), str):
            names.setdefault(name, []).append(path)
    return {name: paths[0] for name, paths in names.items() if len(paths) == 1}


def _shader_include(row: str) -> str:
    directive = row.lstrip()
    if not directive.startswith("#"):
        return ""
    directive = directive[1:].lstrip()
    for word in ("include_with_pragmas", "include"):
        if directive.startswith(word) and directive[len(word):len(word) + 1].isspace():
            value = directive[len(word):].lstrip()
            if value.startswith('"'):
                end = value.find('"', 1)
                if end > 1:
                    return value[1:end]
    return ""


def _ui_tag_groups(node: Node) -> Iterator[list[Node]]:
    if node.type in {"start_tag", "self_closing_tag"}:
        yield named(node)
        return
    if not node.is_error:
        return
    # HTML treats unprefixed <Style> as raw text and rejects its self-closing token.
    children = node.children
    for at, child in enumerate(children):
        if child.type != "<" or at + 1 >= len(children):
            continue
        tag = children[at + 1]
        if tag.type != "tag_name" or tag.text != b"Style":
            continue
        end = at + 2
        while end < len(children) and children[end].type == "attribute":
            end += 1
        if end < len(children) and children[end].type == "/>":
            yield children[at + 1:end]


def _ui_sources(content: str) -> Iterator[tuple[int, str]]:
    root = parse_loosely("html", content.encode("utf-8", "surrogateescape"))
    for parts in (group for node in walk(root) for group in _ui_tag_groups(node)):
        if not parts or parts[0].text.rsplit(b":", 1)[-1] not in {b"Style", b"Template"}:
            continue
        for attr in parts[1:]:
            if attr.type != "attribute":
                continue
            fields = named(attr)
            if len(fields) != 2 or fields[0].type != "attribute_name" or fields[0].text != b"src":
                continue
            key, value = fields
            if value.type == "quoted_attribute_value" and not value.has_error:
                raw = value.text[1:-1]
            elif value.type == "attribute_value":
                raw = value.text
            else:
                continue
            if target := raw.decode("utf-8", "surrogateescape").strip():
                yield line(key), target


def _named_references(path: str, content: str, obj: Mapping[str, object], names: Mapping[str, str]) -> Iterator[tuple[int, str]]:
    dependencies = obj.get("dependencies")
    references = obj.get("references")
    keys = [*dependencies] if isinstance(dependencies, dict) else []
    if isinstance(references, list):
        keys.extend(ref for ref in references if isinstance(ref, str))
    if isinstance(reference := obj.get("reference"), str):
        keys.append(reference)
    candidates = {key: names[key] for key in keys if key in names}
    ext = unity_extension(path)
    if ext == ".uxml":
        for line, target in _ui_sources(content):
            yield line, _asset_relative(path, target)
        return
    shader = ext in {".shader", ".hlsl", ".cginc", ".compute"}
    for line, row in enumerate(content.splitlines(), 1):
        for name, target in candidates.items():
            if json.dumps(name) in row:
                yield line, target
        if shader and (target := _shader_include(row)):
            yield line, _asset_relative(path, target)


def _asset_relative(path: str, target: str) -> str:
    if target.startswith(("Assets/", "Packages/")):
        return target
    return posixpath.normpath(posixpath.join(posixpath.dirname(path), target))


def _named_refs(path: str, content: str, obj: Mapping[str, object], names: Mapping[str, str], files: Mapping[str, str]) -> list[RefFact]:
    return [
        RefFact("imports", "", (target, ""), line, line, name=target)
        for line, target in dict.fromkeys(_named_references(path, content, obj, names))
        if target in files and target != path
    ]


def build_unity_facts(
    files: Mapping[str, str],
    cs_classes: Mapping[str, tuple[str, ...]],
    cs_methods: Mapping[str, Mapping[str, str]],
) -> list[FileFacts]:
    """Build `FileFacts` linking Unity scenes/prefabs/assets to C# classes, methods, and assets.

    `cs_classes`: cs_path -> class qualnames declared in that file.
    `cs_methods`: cs_path -> {short_method_name: method_qualname} (including inherited repo methods).
    """
    guids = read_meta_guids(files)
    objects = _json_objects(files)
    names = _named_targets(objects)
    facts: list[FileFacts] = []
    for rel_path in sorted(files):
        raw = files[rel_path]
        if not unity_language(rel_path) or "\x00" in raw:
            continue
        content, parsed = _unpack(rel_path, raw)
        if parsed is None:
            parsed = UnityFileMap((), (), tuple(
                UnityAssetRef(rel_path, line, guid, "guid")
                for line, guid in _guid_references(content)
            ))
        refs = _asset_imports(rel_path, parsed, files, guids)
        if rel_path in objects or unity_extension(rel_path) in {".shader", ".hlsl", ".cginc", ".compute", ".uxml"}:
            refs.extend(_named_refs(rel_path, content, objects.get(rel_path, {}), names, files))
        seen_components: set[tuple[int, tuple[str, str]]] = set()
        seen_calls: set[tuple[int, tuple[str, str]]] = set()
        file_id_to_cs: dict[str, tuple[str, str]] = {}

        for link in parsed.scripts:
            target_path = guids.get(link.guid)
            if not target_path or not target_path.lower().endswith(".cs"):
                continue
            primary = pick_primary_class(target_path, cs_classes.get(target_path, ()))
            if not primary:
                continue
            if link.file_id:
                file_id_to_cs[link.file_id] = (target_path, primary)
            key = (link.line, (target_path, primary))
            if key not in seen_components:
                seen_components.add(key)
                refs.append(RefFact(USES_COMPONENT, "", (target_path, primary), link.line, link.line, name=primary))

        for ev in parsed.events:
            owner = file_id_to_cs.get(ev.target_file_id)
            if owner is None:
                continue
            cs_path, _ = owner
            method_qual = cs_methods.get(cs_path, {}).get(ev.method_name)
            if not method_qual:
                continue
            key = (ev.line, (cs_path, method_qual))
            if key not in seen_calls:
                seen_calls.add(key)
                refs.append(RefFact("calls", "", (cs_path, method_qual), ev.line, ev.line, name=ev.method_name))

        for asset_ref in parsed.refs:
            target_path = guids.get(asset_ref.guid)
            if not target_path or target_path == rel_path or target_path not in files:
                continue
            if target_path.lower().endswith(".cs"):
                primary = pick_primary_class(target_path, cs_classes.get(target_path, ()))
                if not primary:
                    continue
                comp_key = (asset_ref.line, (target_path, primary))
                if comp_key not in seen_components:
                    seen_components.add(comp_key)
                    refs.append(RefFact(USES_COMPONENT, "", (target_path, primary), asset_ref.line, asset_ref.line, name=primary))
        line_count = content.count("\n") + (1 if content else 0)
        calls_read = sum(r.rel == "calls" for r in refs)
        components_read = sum(r.rel == USES_COMPONENT for r in refs)
        facts.append(
            FileFacts(
                path=rel_path,
                refs=tuple(refs),
                line_count=line_count,
                calls_read=calls_read,
                components_read=components_read,
            )
        )
    return facts
