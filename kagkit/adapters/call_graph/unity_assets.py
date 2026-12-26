"""Unity `.meta`, `.unity`, `.prefab`, and `.asset` YAML reader using `yaml_tree.parse_yaml`."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from kagkit.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml
from kagkit.domain.code_facts import USES_COMPONENT, FileFacts, RefFact
from kagkit.domain.unity_yaml import (
    UNITY_ASSET_EXTENSIONS,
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


def read_meta_guids(files: Mapping[str, str]) -> dict[str, str]:
    """Map lowercase Unity GUIDs from `.meta` files to their repo-relative asset paths."""
    guids: dict[str, str] = {}
    for rel_path, content in sorted(files.items()):
        if not rel_path.endswith(".meta"):
            continue
        try:
            docs = parse_yaml(content)
        except YamlUnread:
            continue
        guid_entry = docs[0].children.get("guid") if docs else None
        if guid_entry is None:
            continue
        guid = guid_entry.value.strip().lower()
        if is_unity_guid(guid):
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
) -> None:
    for key, child in entry.children.items():
        if key == "m_Script" and child.children:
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
        if child.children:
            _walk_entry(child, path, file_id, scripts, events, refs, field_name=key)
        for member in child.members:
            if member.children:
                _walk_entry(member, path, file_id, scripts, events, refs, field_name=key)
    for member in entry.members:
        if member.children:
            _walk_entry(member, path, file_id, scripts, events, refs, field_name=field_name)


def extract_unity_file(path: str, text: str) -> UnityFileMap | None:
    """Parse a text-serialized `.unity`, `.prefab`, or `.asset` file; None if binary or unreadable."""
    if not is_unity_text_yaml(text):
        return None
    normalized, headers = strip_unity_headers(text)
    try:
        docs = parse_yaml(normalized)
    except YamlUnread:
        return None
    scripts: list[UnityScriptLink] = []
    events: list[UnityEventCall] = []
    refs: list[UnityAssetRef] = []
    for idx, doc in enumerate(docs):
        file_id = headers[idx].file_id if idx < len(headers) else ""
        _walk_entry(doc, path, file_id, scripts, events, refs, in_root=True)
    return UnityFileMap(tuple(scripts), tuple(events), tuple(refs))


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
    facts: list[FileFacts] = []
    for rel_path in sorted(files):
        ext = Path(rel_path).suffix.lower()
        if ext not in UNITY_ASSET_EXTENSIONS:
            continue
        parsed = extract_unity_file(rel_path, files[rel_path])
        if parsed is None:
            continue
        refs: list[RefFact] = []
        seen_components: set[tuple[int, tuple[str, str]]] = set()
        seen_calls: set[tuple[int, tuple[str, str]]] = set()
        seen_imports: set[tuple[int, tuple[str, str]]] = set()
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
            elif Path(target_path).suffix.lower() in UNITY_ASSET_EXTENSIONS:
                imp_key = (asset_ref.line, (target_path, ""))
                if imp_key not in seen_imports:
                    seen_imports.add(imp_key)
                    refs.append(RefFact("imports", "", (target_path, ""), asset_ref.line, asset_ref.line, name=target_path))

        line_count = files[rel_path].count("\n") + (1 if files[rel_path] else 0)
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
