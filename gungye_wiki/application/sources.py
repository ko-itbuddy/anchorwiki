"""The one place that turns a registered source into a place to read."""

from __future__ import annotations

import json

from collections.abc import Collection, Iterator, Mapping
from typing import Any

from gungye_wiki.domain.decision import replaced_directives
from gungye_wiki.domain.disclosure import PEER_KIND, own_sources as own_sources  # noqa: PLC0414
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.model import TABLE_ORDER, Rows, Source
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.source_state import REMOVED
from gungye_wiki.domain.stale_directives import eligible_file, scan
from gungye_wiki.ports.protocols import KnowledgeStore, VersionControl, WorkspaceFS


def all_but(*needed: str) -> tuple[str, ...]:
    """For `load_all(without=...)`: every table that is not needed. `source` is the one that does not grow with the wiki."""
    return tuple(table for table in TABLE_ORDER if table not in needed)


def registered_sources(store: KnowledgeStore) -> list[dict[str, Any]]:
    """Read only the small source registry, never the passages or nodes."""
    return chosen_sources(store.load_all(without=all_but("source")), None)


def chosen_sources(rows: Rows, names: str | Collection[str] | None) -> list[dict[str, Any]]:
    """The sources of this KB itself, or those of them that are named."""
    sources = own_sources(rows.table("source"))
    if not names:
        return sources
    wanted = {names} if isinstance(names, str) else names
    return [s for s in sources if s["name"] in wanted]


def source_place(raw: Mapping[str, Any], kb_dir: str, fs: WorkspaceFS) -> str:
    """Where a source is read. Lessons are read as they lie on this computer, also where another source of the same folder is read as it was pushed."""
    location = str(raw["location"])
    return fs.place_here(kb_dir, location) if raw["kind"] == LESSONS else fs.resolve_path(kb_dir, location)


def resolve_source(raw: Mapping[str, Any], kb_dir: str, fs: WorkspaceFS) -> Source:
    if raw["kind"] == PEER_KIND:  # its empty location would be the folder of this KB itself
        raise ValueError(f"{raw['name']} is another knowledge base and has no folder to read as a source")
    location = str(raw["location"])
    settings = fs.join_path(kb_dir, "kb.toml")
    return Source(
        opens_by_name=fs.exists(settings) and str(raw["name"]) in fs.read_kb_config(kb_dir).open_by_name,
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=location if location.startswith(("http://", "https://")) else source_place(raw, kb_dir, fs),
        main_branch=str(raw["main_branch"]) if raw.get("main_branch") is not None else None,
        settings_json=str(raw.get("settings_json") or "{}"),
    )


LOCAL_ONLY = "이 커밋은 이 컴퓨터에만 있습니다"
COMMIT_MISSING = "이 복제본에 해당 커밋이 없습니다"


def cited_commit_state(vcs: VersionControl | None, src: Source, commit: str) -> str:
    try:
        return vcs.cited_commit_state(src, commit) if vcs is not None and commit else ""
    except (OSError, RuntimeError, ValueError):
        return ""


def local_only_citations(
    ev_rows: Collection[Mapping[str, Any]], sources: Mapping[str, Source], vcs: VersionControl, *, enforce: bool = False,
) -> list[str]:
    cited = {(str(ev["source"]), str(json.loads(ev["anchor_json"]).get("commit", ""))) for ev in ev_rows}
    notes = []
    for name, sha in sorted(cited):
        src = sources.get(name)
        if src is not None and cited_commit_state(vcs, src, sha) == "local_only":
            note = f"{LOCAL_ONLY} ({name}:{sha[:12]})"
            if enforce and src.settings.get("require_pushed_evidence") is True:
                raise ValueError(note)
            notes.append(note)
    return notes


def _instruction_files(fs: WorkspaceFS, root: str) -> Iterator[tuple[str, str]]:
    for name in ("AGENTS.md", "SKILL.md"):
        yield name, fs.place_here(root, name)
    for directory in ("rules", "docs"):
        folder = fs.place_here(root, directory)
        for path in fs.list_files(folder, "*.md"):
            name = fs.rel_posix(folder, path)
            if "/" not in name:
                yield f"{directory}/{name}", path


def _read_directives(
    fs: WorkspaceFS, root: str, candidates: Iterator[tuple[str, str]], source: str, subjects: list[tuple[str, str, str]],
) -> Iterator[str]:
    for name, path in candidates:
        if not eligible_file(name) or not fs.is_file(path):
            continue
        inside = fs.resolved_inside(root, path)
        if inside is None or not eligible_file(inside[1]):
            continue
        try:
            text = fs.read_text(inside[0])
        except (OSError, ValueError):
            continue
        yield from (mask_values(found.describe(), words=True) for found in scan(source, name, text, subjects))


def stale_directive_notes(
    fs: WorkspaceFS, kb_dir: str, rows: Rows, pack: Pack, *, replacement: str = "", skipped: Collection[str] = (),
) -> list[str]:
    subjects = replaced_directives(rows, pack, replacement)
    if not subjects:
        return []
    notes: set[str] = set()
    for folder in dict.fromkeys((kb_dir, fs.place_here(kb_dir, ".."))):
        notes.update(_read_directives(fs, folder, _instruction_files(fs, folder), "local", subjects))
    for raw in own_sources(rows.table("source")):
        if raw["name"] in skipped or pack.adapter_of(raw["kind"]) not in ("doc", "doc_lines"):
            continue
        src = resolve_source(raw, kb_dir, fs)
        if REMOVED in src.settings:
            continue
        files: Iterator[tuple[str, str]]
        if fs.is_dir(src.location):
            root = src.location
            files = ((fs.rel_posix(root, path), path) for path in fs.list_files(root, "*.md"))
        elif fs.is_file(src.location):
            root = fs.place_here(src.location, "..")
            files = iter(((fs.rel_posix(root, src.location), src.location),))
        else:
            continue
        notes.update(_read_directives(fs, root, files, src.name, subjects))
    return sorted(notes)
