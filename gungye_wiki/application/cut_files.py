"""Read the originals of one source and cut them into pieces (no writing to disk)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any, Protocol

from gungye_wiki.domain.checks import LOCAL_DOCUMENTS
from gungye_wiki.domain.chunking import (
    Defined,
    RawChunk,
    TITLES_MODE,
    chunk_code_symbols,
    chunk_design_units,
    chunk_law_articles,
    chunk_lessons,
    chunk_list_lines,
    chunk_markdown_sections,
    chunk_markdown_titles,
    chunk_paper_paragraphs,
    chunk_web_sections,
    says_something,
)
from gungye_wiki.domain.code_files import map_reads
from gungye_wiki.domain.doc_formats import extension_of, is_extra_doc
from gungye_wiki.domain.documents import DOCUMENT, FILE_HASH
from gungye_wiki.domain.left_out import CODE_ENDINGS
from gungye_wiki.domain.lesson_files import LESSONS, read_lessons
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Rows, Source, canonical_json, unsafe_relpath
from gungye_wiki.domain.not_seen import FILE_GONE, FOLDER_CLOSED, NAME_OF_ANOTHER_PLACE, SOURCES_SHOWN, ClosedByName, closed_name, why_unreadable
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.pack_schema import ChunkerRule, Pack
from gungye_wiki.domain.paper_files import title_and_version
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.domain.personal_data import Settings, document_of, find_personal, personal_notice
from gungye_wiki.domain.pieces import Piece, cut_elsewhere, new_personal_data, rule_of, types_no_rule_takes, without_sensitive
from gungye_wiki.domain.read_from import with_branch
from gungye_wiki.domain.redaction import Refusal, find_values, is_code_path
from gungye_wiki.domain.roblox_project import ROBLOX_KINDS, vendor_script, wally_roots
from gungye_wiki.domain.stand_in import IN_THE_CLOUD, LFS_POINTER, annex_pointer_message, in_the_cloud, is_annex_pointer, is_lfs_pointer, is_pointer
from gungye_wiki.ports.protocols import CodeEvidence, DocumentReader, EvidenceAdapter, RealPathReader, VersionControl, WorkspaceFS, of_code

# Which part of a chunk's locator names its file; the chunks of other kinds name an act or a page.
NAMES_FILE = {"code": "path", "doc": "doc_id", "doc_lines": "doc_id", LESSONS: "doc_id", "design": "file"}


class PieceCache(Protocol):
    def pieces(self, key: str, version: str, source: str, file: str, pieces: list[Piece] | None = None) -> list[Piece] | None: ...

    def file_version(self, location: str, file: str) -> str: ...

    def blobs(self, location: str, files: Sequence[str]) -> dict[str, str]: ...

    def now(self) -> float: ...


@dataclass
class Cutting:
    """What the originals gave so far, source after source."""

    pieces: list[Piece] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    refused: list[Refusal] = field(default_factory=list)
    refused_sources: set[str] = field(default_factory=set)
    unread: dict[tuple[str, str], str] = field(default_factory=dict)  # (source, file, or folder with a / at its end) -> why
    personal: list[tuple[str, str, int, str]] = field(default_factory=list)  # (source, document, line, kind)
    told: list[str] = field(default_factory=list)
    moved: dict[str, Piece] = field(default_factory=dict)  # id of an old piece -> the new one in its place

    def safe(self, source: str, file: str, text: str, chunks: Iterable[RawChunk]) -> list[RawChunk]:
        """The chunks of one file that say something and hold nothing sensitive; those that do are named in `refused`.

        Left out here and not by the splitters: their numbers are part of citations, and a rule may be cited.
        """
        kept, refused = without_sensitive(source, file, text, (c for c in chunks if says_something(c.text)))
        self.refused += [entry for entry in refused if entry not in self.refused]
        if refused:
            self.refused_sources.add(source)
        return kept

    def tell_closed(self, source: str, files: Sequence[str], held: Sequence[str] = (), opens: bool = False) -> None:
        """`held`: files that were looked through and may hold a value, each with its line and the rule."""
        if held:
            more = f" and {len(held) - SOURCES_SHOWN} more" if len(held) > SOURCES_SHOWN else ""
            self.told.append(f"source {source!r}: {len(held)} file(s) with a word for keys or passwords in their names not stored, "
                             f"they may hold a value: {'; '.join(held[:SOURCES_SHOWN])}{more}")
        if files:
            more = f" and {len(files) - SOURCES_SHOWN} more" if len(files) > SOURCES_SHOWN else ""
            self.told.append(f"source {source!r}: {len(files)} file(s) not opened, their names alone look like keys or passwords: "
                             f"{', '.join(files[:SOURCES_SHOWN])}{more}")
        if allowable := [] if opens else [file for file in files if not closed_name(file, opens=True)]:
            self.told.append(f"source {source!r}: a person can allow its Markdown files, in kb.toml: [[open_by_name]] with source = \"{source}\" and "
                             f"reason = \"<why>\". Look at these files first, because the check does not find every password written in prose: "
                             f"{', '.join(allowable)}")

    def add(self, source: str, chunk: RawChunk, locator_json: str, anchor: Anchor) -> None:
        self.pieces.append({
            "chunk_id": chunk.chunk_id, "source": source, "locator_json": locator_json, "anchor_json": anchor.to_json(),
            "parent_id": chunk.parent_id, "text": chunk.text})


@dataclass(frozen=True)
class StoredPieces:
    """What the KB holds of each document. The tables are gone through once, and only when somebody asks."""

    rows: Rows
    settings: Settings
    settled: Collection[str]  # sources that this program read before with this pack
    cache: PieceCache | None = None

    @cached_property
    def _by_document(self) -> dict[tuple[str, str], list[Piece]]:
        found: dict[tuple[str, str], list[Piece]] = {}
        for c in self.rows.table("chunk"):
            found.setdefault((str(c["source"]), document_of(json.loads(str(c["locator_json"])))), []).append(c)
        return found

    @cached_property
    def _by_anchor(self) -> dict[tuple[str, str], list[Piece]]:
        """Alternative names for screening only. They do not add to the list of files for ingest."""
        found: dict[tuple[str, str], list[Piece]] = {}
        for c in self.rows.table("chunk"):
            if not c.get("anchor_json") or json.loads(str(c["locator_json"])).get("doc_id"):
                continue
            anchor = json.loads(str(c["anchor_json"]))
            if anchor.get("file"):
                found.setdefault((str(c["source"]), str(anchor["file"])), []).append(c)
            if anchor.get("snapshot"):
                found.setdefault((str(c["source"]), f"snapshots/{anchor['snapshot']}"), []).append(c)
        return found

    @cached_property
    def _hashes(self) -> dict[tuple[str, str], str]:
        """(source, document) -> the hash of the file that the row of the document was drawn from."""
        found = {}
        for item in self.rows.table("evidence"):
            if str(item["row_key"]).startswith(f"node:{DOCUMENT}.") and (digest := json.loads(str(item["anchor_json"])).get(FILE_HASH)):
                found[(str(item["source"]), document_of(json.loads(str(item["locator_json"]))))] = str(digest)
        return found

    def documents(self, source: str) -> list[str]:
        return [document for name, document in self._by_document if name == source]

    def of(self, source: str, document: str) -> list[Piece]:
        return self._by_document.get((source, document), [])

    def unchanged(self, source: str, document: str, text: str, digest: Callable[[], str]) -> list[Piece]:
        """The stored pieces of a document that is the same as when they were cut; [] = it has to be read, also for a text that is not here."""
        if source not in self.settled or (known := self._hashes.get((source, document))) is None or known != digest():
            return []
        pieces = self.of(source, document)
        cut = sorted(c.chunk_id for c in chunk_markdown_sections(source, document, text) if says_something(c.text))
        whole = cut == sorted(str(c["chunk_id"]) for c in pieces) and not any(
            c["text"] is None or "revision" in json.loads(str(c["anchor_json"])) for c in pieces)
        return [dict(c) for c in pieces] if whole else []

    def personal(self, source: str, document: str, text: str) -> list[tuple[str, str, int, str]]:
        if (document and (source, document) in self.settings.allowed) or not find_personal(text, self.settings.patterns):
            return []
        stored = self.of(source, document) if document else []
        if not stored and document:
            stored = self._by_anchor.get((source, document), [])
        return new_personal_data(self.settings, source, document, text, stored)

    def had_text(self, source: str, names_file: str, file: str, pointer: str) -> bool:
        """Whether the real text of this file was read before. A pointer that was always one is stored as it is; where the stored text is
        not here, only its hash can say that it was this `pointer`."""
        def is_pointer_piece(piece: Piece) -> bool:
            if piece["text"] is None:
                return bool(json.loads(str(piece["anchor_json"])).get("sha256") == sha256_text(pointer.strip()))
            return is_pointer(piece["text"])

        return any(
            c["source"] == source and json.loads(str(c["locator_json"])).get(names_file) == file and not is_pointer_piece(c)
            for c in self.rows.table("chunk"))


def personal_document(
    loc: Locator, gye: Anchor, settings: Settings, src: Source | None = None, *, adapter: EvidenceAdapter | None = None,
) -> str:
    if src is not None and loc.kind == "web" and callable(ask := getattr(adapter, "document_of", None)):
        return str(ask(src, loc, gye, settings.patterns))
    if src is not None and loc.kind in ("doc", "doc_lines", "law", "design", "paper") and callable(ask := getattr(adapter, "document_of", None)):
        return str(ask(src, loc, gye))
    if loc.kind == "paper" and not (loc.data.get("doc_id") or loc.data.get("path")) and gye.data.get("file"):
        return str(gye.data["file"])
    if loc.kind == "web":
        snap = str(gye.data.get("snapshot") or loc.data.get("snapshot") or "")
        return f"snapshots/{snap}" if snap and not unsafe_relpath(snap) else ""
    doc = document_of(loc.data)
    return doc or str(gye.data.get("file") or "")


def original_notice(
    src: Source, loc: Locator, gye: Anchor, full: str, text: str, settings: Settings,
    check: Callable[[str, str, str], list[tuple[str, str, int, str]]], *, adapter: EvidenceAdapter | None = None,
) -> str:
    """Use the same document and line numbers for a view, a live excerpt and a review."""
    doc = personal_document(loc, gye, settings, src, adapter=adapter)
    cited = str(loc.data.get("doc_id") or loc.data.get("path") or loc.data.get("file") or gye.data.get("file") or "")
    if loc.kind in ("code", "kb") or (
        loc.kind != "web" and "url" not in loc.data
        and cited and is_code_path(cited) and doc and is_code_path(doc)
    ):
        return ""
    found = check(src.name, doc, text if loc.kind == LESSONS else (full or text))
    if loc.kind == LESSONS:
        found = [(s, d, int(loc.data.get("line", 1)) + ln - 1, k) for s, d, ln, k in found]
    elif not found and doc and find_personal(doc, settings.patterns):
        found = check(src.name, doc, doc)
    if loc.kind != LESSONS and not found and cited and cited != doc and find_personal(cited, settings.patterns):
        found = check(src.name, cited, cited)
    return personal_notice(found, patterns=settings.patterns)


def _clean_detail(detail: str, patterns: tuple[tuple[str, str], ...], replacement: str = "detail withheld (personal data)") -> str:
    return replacement if find_personal(detail, patterns) else detail


def screened_drift(
    adapter_name: str, adapter: EvidenceAdapter, src: Source, loc: Locator, gye: Anchor, drift: Drift,
    stored_pieces: StoredPieces | None = None, *, detail_with_notice: bool = False, settings: Settings | None = None,
    check: Callable[[str, str, str], list[tuple[str, str, int, str]]] | None = None,
) -> tuple[Drift, str]:
    """Screen the target before reporting a move or a replacement citation."""
    if adapter_name in ("code", "kb"):
        return drift, ""
    if stored_pieces is not None:
        settings = settings or stored_pieces.settings
        check = check or stored_pieces.personal
    if settings is None or check is None:
        raise ValueError("personal settings and a check are required")
    patterns = settings.patterns
    if drift.status == DriftStatus.SUPERSEDED:
        target_loc, target_anc = drift.new_locator or loc, drift.new_anchor
        notice = ""
        if target_anc is not None:
            try:
                full, current = adapter.read_full(src, target_loc, target_anc)
                notice = original_notice(src, target_loc, target_anc, full, current, settings, check, adapter=adapter)
                if current and not notice and not find_personal(adapter.format(target_loc, target_anc), patterns):
                    return replace(drift, detail=_clean_detail(drift.detail, patterns, "superseded")), ""
            except (OSError, RuntimeError, KeyError, ValueError):
                pass
        detail = f"superseded ({notice})" if detail_with_notice and notice else notice or "superseded"
        return Drift(DriftStatus.SUPERSEDED, detail), ""
    hashless_same = drift.status == DriftStatus.SAME and not gye.data.get("sha256")
    if drift.status != DriftStatus.MOVED and not hashless_same:
        return replace(drift, detail=_clean_detail(drift.detail, patterns)), ""
    moved = drift.new_locator or loc
    target_anc = drift.new_anchor or gye
    read_anc = target_anc if drift.new_anchor else target_anc.file_alone()
    try:
        full, current = adapter.read_full(src, moved, read_anc)
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        return Drift(status=DriftStatus.CHANGED, detail=_clean_detail(str(exc), patterns)), ""
    notice = original_notice(src, moved, read_anc, full, current, settings, check, adapter=adapter)
    # These adapters may fall back to the text at the requested place when the block disappeared.
    expected = target_anc.data.get("sha256")
    mismatch = adapter_name in ("doc", "doc_lines", LESSONS, "law", "design") and expected and sha256_text(current) != expected
    base = _clean_detail(drift.detail, patterns, "cited text moved")
    if not current or notice or mismatch:
        detail = f"{base} ({notice})" if detail_with_notice and notice else base
        return Drift(status=DriftStatus.CHANGED, detail=detail), notice
    return replace(drift, detail=base), ""


def _read_snapshot_meta(
    cutting: Cutting, src_name: str, folder: str, meta_path: str, meta_rel: str, closed: list[str], fs: WorkspaceFS,
) -> dict[str, Any] | None:
    meta_name = f"snapshots/{meta_rel}"
    if closed_name(meta_rel):
        closed.append(meta_name)
        return None
    inside_meta = fs.resolved_inside(folder, meta_path)
    if inside_meta is None:
        cutting.unread[(src_name, meta_name)] = NAME_OF_ANOTHER_PLACE
        return None
    if closed_name(inside_meta[1]):
        closed.append(meta_name)
        return None
    if not fs.is_file(meta_path):
        cutting.unread[(src_name, meta_name)] = FILE_GONE if not fs.exists(meta_path) else "it is not a regular file"
        return None
    try:
        loaded = fs.read_json(meta_path)
    except (OSError, ValueError) as exc:
        cutting.unread[(src_name, meta_name)] = why_unreadable(exc)
        return None
    if not isinstance(loaded, dict) or ("url" in loaded and (not isinstance(loaded["url"], str) or not loaded["url"].strip())):
        cutting.unread[(src_name, meta_name)] = "expected a JSON object with a text URL if supplied"
        return None
    return loaded


def _snapshot_urls(
    cutting: Cutting, stored: StoredPieces, src: Source, folder: str, path: str, page: str, real_path: str, target_page: str,
    text: str, inside_metas: set[str], closed: list[str], fs: WorkspaceFS,
) -> tuple[str, dict[str, Any]] | None:
    target_path, own_path = real_path + ".meta.json", path + ".meta.json"
    target_has = target_path in inside_metas or fs.lexists(target_path)
    target = _read_snapshot_meta(cutting, src.name, folder, target_path, target_page + ".meta.json", closed, fs) if target_has else {}
    if target is None:
        return None
    own_has = target_page != page and (own_path in inside_metas or fs.lexists(own_path))
    own = _read_snapshot_meta(cutting, src.name, folder, own_path, page + ".meta.json", closed, fs) if own_has else {}
    if own is None:
        return None
    target_url = str(target.get("url", src.location)).strip()
    url = str(own.get("url", target_url)).strip()
    name = f"snapshots/{target_page}"
    personal = personal_on_page(stored, src.name, name, target_url, text)
    if not personal and url != target_url:
        personal = personal_on_page(stored, src.name, name, url, text)
    if personal:
        cutting.personal += personal
        return None
    if own_has and url != target_url:
        cutting.unread[(src.name, f"snapshots/{page}")] = "the link and its target name different URLs"
        return None
    return url, {**target, **own}


def cut_snapshots(cutting: Cutting, stored: StoredPieces, src: Source, fs: WorkspaceFS, kb_dir: str) -> None:
    """The saved web pages under <kb_dir>/snapshots."""
    folder = fs.join_path(kb_dir, "snapshots")
    inside_metas = set(fs.list_files(folder, "*.meta.json"))
    closed: list[str] = []
    for path in fs.list_files(folder, "*.txt") + fs.list_files(folder, "*.md"):
        page = fs.rel_posix(folder, path)
        name = f"snapshots/{page}"
        if closed_name(page):
            closed.append(name)
            continue
        inside_page = fs.resolved_inside(folder, path)
        if inside_page is None:
            cutting.unread[(src.name, name)] = NAME_OF_ANOTHER_PLACE
            continue
        real_page_path, target_page = inside_page
        if closed_name(target_page):
            closed.append(name)
            continue
        if not fs.is_file(path):
            cutting.unread[(src.name, name)] = FILE_GONE if not fs.exists(path) else "it is not a regular file"
            continue
        try:
            text = fs.read_text(path)
        except (OSError, ValueError) as exc:
            cutting.unread[(src.name, name)] = why_unreadable(exc)
            continue
        checked = _snapshot_urls(cutting, stored, src, folder, path, page, real_page_path, target_page, text, inside_metas, closed, fs)
        if checked is None:
            continue
        url, meta = checked
        if not url:
            cutting.unread[(src.name, name)] = "no URL is given for this saved page"
            continue
        chunks = chunk_web_sections(src.name, url, text)
        if find_values(url):
            cutting.refused.append(Refusal("chunk", "chunk", src.name, f"{name}.meta.json:1", "url_credential"))
            if any(says_something(c.text) for c in chunks):
                cutting.refused_sources.add(src.name)
            continue
        anchor = Anchor(kind="web", data={"retrieved_at": str(meta.get("retrieved_at", "")), "snapshot": page, "sha256": sha256_text(text)})
        for chunk in cutting.safe(src.name, name, text, chunks):
            cutting.add(src.name, chunk, canonical_json(chunk.locator), anchor)
    cutting.tell_closed(src.name, closed)


def personal_on_page(stored: StoredPieces, source: str, name: str, url: str, text: str) -> list[tuple[str, str, int, str]]:
    """The personal data that keeps this text of a saved page from being stored. `name`: its file, seen from the knowledge base."""
    # A piece of a web page names its address; an address that holds personal data is not said.
    return stored.personal(source, name if not url or find_personal(url, stored.settings.patterns) else url, text)


def rules_for(pack: Pack, kind: str) -> list[ChunkerRule]:
    """The rules that cut the files of a source of this kind."""
    return [rule for rule in pack.chunkers if rule.source_kind in (kind, pack.adapter_of(kind))]


def globs_of(pack: Pack, src: Source) -> tuple[str, ...]:
    """The files that the rules of the pack take of this source; none named: nothing says which, so all of them."""
    kinds = (src.kind, pack.adapter_of(src.kind))
    globs = {glob for rule in rules_for(pack, src.kind) for glob in rule.globs}
    globs |= {glob for rule in pack.extractors if rule.source_kind in kinds for glob in rule.globs}
    if "ddl" in src.settings:
        globs.add("*.sql")
    return tuple(sorted(globs))


def names_read(pack: Pack, sources: Iterable[Mapping[str, Any]]) -> dict[str, Callable[[str], bool]]:
    """Source -> whether a file name is one that it reads. No entry: not known of its kind, so every file counts."""
    out: dict[str, Callable[[str], bool]] = {}
    for row in sources:
        src = Source(str(row.get("name")), str(row.get("kind") or ""), str(row.get("location") or ""), None, str(row.get("settings_json") or "{}"))
        adapter = pack.adapter_of(src.kind)
        if adapter not in ("code", "doc", "law", "paper"):  # those read text; a folder of screens or lessons keeps all
            continue
        globs = globs_of(pack, src)
        if globs or adapter == "code":
            itself = src.location.replace("\\", "/").rstrip("/").rpartition("/")[2]  # a source of one file
            out[src.name] = _takes(itself, [*globs, "*.md", "*.txt"], CODE_ENDINGS if adapter == "code" else ())
    return out


def _takes(itself: str, globs: Sequence[str], endings: tuple[str, ...]) -> Callable[[str], bool]:
    return lambda name: name == itself or name.lower().endswith(endings) or any(path_matches(name, glob) for glob in globs)


def files_not_taken(pack: Pack, vcs: VersionControl, src: Source, kind: str, told: Collection[str] = ()) -> tuple[str, str]:
    """The endings, with counts, of the files of a source of code or documents that no rule of the pack takes: those that nothing reads,
    and those that the map alone reads. `told`: endings of which the caller has said already what reads them."""
    adapter = pack.adapter_of(kind)
    if adapter not in ("code", "doc"):
        return "", ""
    code, globs = adapter == "code", globs_of(pack, src)
    files = [f for f in vcs.list_files(src, vcs.head(src) if code else None) if extension_of(f) not in told]
    mapped = {f for f in files if code and map_reads(f)}
    return types_no_rule_takes((f for f in files if f not in mapped), globs), types_no_rule_takes(sorted(mapped), globs)


@dataclass(frozen=True)
class SourceAt:
    """One source at the commit that is read."""

    src: Source
    kind: str  # what reads it, as the pack says
    vcs: VersionControl
    commit: str
    adapters: Mapping[str, EvidenceAdapter]

    def text(self, file: str) -> str:
        if is_extra_doc(file) and isinstance(self.vcs, DocumentReader):
            return self.vcs.show_doc(self.src, self.commit, file)
        return self.vcs.show(self.src, self.commit, file)

    def blob(self, file: str) -> str:
        return self.vcs.blob_sha(self.src, self.commit, file)

    @property
    def definitions(self) -> CodeEvidence:
        return of_code(self.adapters["code"])


def cut_files(
    cutting: Cutting, stored: StoredPieces, src: Source, kind: str, rules: Sequence[ChunkerRule], vcs: VersionControl,
    adapters: Mapping[str, EvidenceAdapter], *, location: str | None = None, on_disk: bool = False, only: Collection[str] | None = None,
) -> None:
    """`only`: these files of the source and no others are read."""
    cache = stored.cache if kind in LOCAL_DOCUMENTS else None
    try:
        commit = "" if cache and on_disk and all(rule.strategy != "code_symbols" for rule in rules) else vcs.head(src)
        files = vcs.list_files(src, commit)
    except (RuntimeError, OSError) as exc:
        if kind == LESSONS:  # one that is closed keeps no other source from being read
            files = stored.documents(src.name) or [src.location.replace("\\", "/").rpartition("/")[2]]
            cutting.unread |= {(src.name, file): str(exc) for file in files}
        else:
            cutting.errors.append(f"source {src.name!r}: {exc}")
        return
    for folder in vcs.closed_folders(src):
        cutting.unread[(src.name, f"{folder}/")] = FOLDER_CLOSED
    indexed = wally_roots(files)
    chosen = [(file, rule) for file in files if (only is None or file in only) and (rule := rule_of(file, rules))]
    not_here = {
        real: IN_THE_CLOUD for file in files
        if (real := in_the_cloud(file)) and real not in files and rule_of(real, rules)
    }
    vcs.prefetch(src, commit, [file for file, rule in chosen if cache is None or not _cacheable(rule.strategy)])
    at = SourceAt(src, kind, vcs, commit, adapters)
    closed: list[str] = []
    held: list[str] = []
    _confirm_code(cutting, at, [file for file, rule in chosen if rule.strategy == "code_symbols"])
    blobs = cache.blobs(src.location, [file for file, _ in chosen]) if cache and on_disk else {}
    for file, rule in one_by_one(chosen, src.name):
        if unsafe_relpath(file):
            cutting.unread[(src.name, file)] = NAME_OF_ANOTHER_PLACE
            continue
        if closed_name(file, src.opens_by_name):
            closed.append(file)
            continue
        cached = None
        if cache and _cacheable(rule.strategy):
            cached = _cached_document(cache, at, location, file, rule.strategy, on_disk, blobs.get(file, ""))
            if cached and (pieces := cache.pieces(cached.key, cached.version, src.name, file)) is not None:
                cutting.pieces.extend(pieces)
                continue
        try:
            text = at.text(file)
        except ClosedByName as exc:
            if exc.held:
                held.append(f"{file} ({exc.held})")
            else:
                closed.append(file)
            continue
        except (RuntimeError, OSError, ValueError) as exc:
            cutting.unread[(src.name, file)] = why_unreadable(exc)
            continue
        if rule.source_kind in ROBLOX_KINDS and vendor_script(file, indexed, text=text):
            continue
        if is_lfs_pointer(text) and stored.had_text(src.name, NAMES_FILE.get(kind, ""), file, text):
            not_here[file] = LFS_POINTER
            continue
        if is_annex_pointer(text):
            said = annex_pointer_message(file, text, kind in LOCAL_DOCUMENTS)
            not_here[file] = said if at.vcs.annex_may_keep(src, text) else str(said)  # else it is merely a file that cannot be read
            continue
        _cut_document(cutting, stored, at, file, rule.strategy, text, cached)
    cutting.tell_closed(src.name, closed, held, src.opens_by_name)
    if kind == LESSONS:
        not_here |= dict.fromkeys(_lessons_away(cutting, stored, src.name, files), FILE_GONE)
    cutting.unread.update({(src.name, file): why for file, why in not_here.items()})


def _lessons_away(cutting: Cutting, stored: StoredPieces, source: str, files: Collection[str]) -> list[str]:
    """A file that is away took no lesson back, unless all of its lessons stand in the others now, as when it was divided into months."""
    here = {json.loads(piece["locator_json"])["section"] for piece in cutting.pieces if piece["source"] == source}
    return [
        file for file in set(stored.documents(source)) - set(files)
        if not here.issuperset(json.loads(piece["locator_json"])["section"] for piece in stored.of(source, file))]


def _confirm_code(cutting: Cutting, at: SourceAt, files: Iterable[str]) -> None:
    """Ask the language servers about all code of the source at once."""
    code: dict[str, str] = {}
    for file in files:
        try:
            code[file] = at.text(file)
        except (RuntimeError, OSError, ValueError):
            continue  # named when it is its turn to be cut
    if code:
        cutting.told += at.definitions.confirm(at.src.name, code)


def _cacheable(strategy: str) -> bool:
    return strategy not in ("code_symbols", "web_sections", LESSONS)


@dataclass(frozen=True)
class CachedDocument:
    key: str
    version: str
    disk_version: str


def _cached_document(
    cache: PieceCache, at: SourceAt, location: str | None, file: str, strategy: str, on_disk: bool, blob: str,
) -> CachedDocument | None:
    disk_version = cache.file_version(at.src.location, file) if on_disk else ""
    if on_disk and not disk_version:
        return None
    if not on_disk:
        try:
            blob = at.blob(file)
        except (OSError, RuntimeError, ValueError):
            blob = ""
    key = canonical_json([at.src.name, location or at.src.location, at.src.main_branch, at.src.settings, file, strategy])
    return CachedDocument(key, f"git:{blob}" if blob else disk_version, disk_version)


def _cut_document(
    cutting: Cutting, stored: StoredPieces, at: SourceAt, file: str, strategy: str, text: str, cached: CachedDocument | None,
) -> None:
    cache = stored.cache
    if cache is None or cached is None:
        _cut_file(cutting, stored, at, file, strategy, text)
        return
    version = cached.version or hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
    if not cached.version and (pieces := cache.pieces(cached.key, version, at.src.name, file)) is not None:
        cutting.pieces.extend(pieces)
        return
    start, before = cache.now(), len(cutting.pieces)
    before_problems = (len(cutting.errors), len(cutting.refused), len(cutting.unread), len(cutting.personal))
    _cut_file(cutting, stored, at, file, strategy, text)
    stable = not cached.disk_version or cached.disk_version == cache.file_version(at.src.location, file)
    if stable and before_problems == (len(cutting.errors), len(cutting.refused), len(cutting.unread), len(cutting.personal)):
        cache.pieces(cached.key, version, at.src.name, file, cutting.pieces[before:])
    cutting.told.append(f"document {at.src.name!r}/{file}: cut in {cache.now() - start:.3f}s")


def _cut_file(cutting: Cutting, stored: StoredPieces, at: SourceAt, file: str, strategy: str, text: str) -> None:
    source = at.src.name
    if at.kind == "doc" and strategy == "markdown_sections" and at.src.settings.get("mode") != TITLES_MODE and (
        same := stored.unchanged(source, file, text, lambda: at.blob(file))
    ):
        cutting.pieces += same
        return
    if strategy != LESSONS and (personal := personal_in(stored, at, file, strategy, text)):
        cutting.personal += personal
        return
    if (chunks := split_file(cutting, at, file, strategy, text)) is None:
        return
    if strategy == LESSONS:
        chunks, personal = lessons_without_personal(stored, source, file, chunks)
        cutting.personal += personal
    if at.kind == "code" and any("path" not in c.locator for c in chunks):
        cutting.errors.append(
            f"source {source!r}: {file} is split by {strategy!r}, which a code "
            "source cannot cite; register markdown folders as a 'doc' source")
        return
    before = len(cutting.pieces)
    for chunk in cutting.safe(source, file, text, chunks):
        locator = Locator(kind=at.kind, data=dict(chunk.locator))
        cutting.add(source, chunk, locator.to_json(), _anchor(at, file, text, chunk, locator))
    if strategy == "code_symbols":
        cutting.moved |= cut_elsewhere(stored.of(source, file), cutting.pieces[before:], text)


def personal_in(stored: StoredPieces, at: SourceAt, file: str, strategy: str, text: str) -> list[tuple[str, str, int, str]]:
    """The personal data that keeps this text of a file from being stored. Code is not looked at."""
    # As the pieces name it: those of web sections name the place of the source and no file.
    real_file = at.vcs.real_path(at.src, file) if isinstance(at.vcs, RealPathReader) else file
    document = at.src.location if strategy == "web_sections" else real_file
    if is_code_path(file) and real_file and is_code_path(real_file):
        return []
    return stored.personal(at.src.name, document, text)


def lessons_without_personal(
    stored: StoredPieces, source: str, file: str, chunks: Iterable[RawChunk],
) -> tuple[list[RawChunk], list[tuple[str, str, int, str]]]:
    """(the lessons without personal data, the lines that hold some). One of them keeps out itself and not the whole file."""
    kept, personal = [], []
    for chunk in chunks:
        found = stored.personal(source, file, chunk.text)
        personal += [(source, file, chunk.locator["line"] + line - 1, kind) for _, _, line, kind in found]
        kept += [] if found else [chunk]
    return kept, personal


def split_file(cutting: Cutting, at: SourceAt, file: str, strategy: str, text: str) -> list[RawChunk] | None:
    """All pieces of this text of a file, before any is looked through. None: `cutting` says why it cannot be split."""
    try:
        defined = at.definitions.defined(file, text) if strategy == "code_symbols" else ()
    except RuntimeError as exc:  # a parser is not installed: the words say how to get it
        cutting.unread[(at.src.name, file)] = str(exc)
        return None
    if strategy == LESSONS:
        read = read_lessons(text.encode("utf-8", "surrogateescape"))
        cutting.told += [f"source {at.src.name!r}: {file}:{one.line}: {one.why}; left out" for one in read.unread if not one.hidden]
        cutting.refused += [Refusal("chunk", "chunk", at.src.name, f"{file}:{one.line}", one.hidden) for one in read.unread if one.hidden]
        return chunk_lessons(at.src.name, file, read.lessons)
    chunks = _split(strategy, at.src, file, text, defined)
    if chunks is None:
        cutting.errors.append(f"unknown chunker strategy: {strategy!r}")
    return chunks


def _split(strategy: str, src: Source, file: str, text: str, defined: Sequence[Defined]) -> list[RawChunk] | None:
    """None for a strategy that nobody knows."""
    match strategy:
        case "markdown_sections":
            cut = chunk_markdown_titles if src.settings.get("mode") == TITLES_MODE else chunk_markdown_sections
            return cut(src.name, file, text)
        case "list_lines":
            return chunk_list_lines(src.name, file, text)
        case "code_symbols":
            return chunk_code_symbols(src.name, file, text, defined)
        case "law_articles":
            return chunk_law_articles(src.name, file, text)
        case "paper_paragraphs":
            return chunk_paper_paragraphs(src.name, file, text)
        case "web_sections":
            return chunk_web_sections(src.name, src.location, text)
        case "design_units":
            return chunk_design_units(src.name, file, text)
    return None


def _anchor(at: SourceAt, file: str, text: str, chunk: RawChunk, locator: Locator) -> Anchor:
    """What the piece is compared with later, to see whether the original changed."""
    if at.kind == "code":
        digest = hashlib.sha256(chunk.text.encode("utf-8")).hexdigest()
        data = {"commit": at.commit, "blob_sha": at.blob(file), "sha256": digest}
        return Anchor(kind="code", data=with_branch(data, at.vcs.branch_read(at.src)))
    if at.kind == "law":
        return Anchor(kind="law", data={
            "effective_from": str(chunk.locator.get("effective_from", "")),
            "version": str(chunk.locator.get("version", "v1")),
            "sha256": sha256_text(chunk.text)})
    if at.kind == "paper":
        _, version = title_and_version(file, str(at.src.settings.get("version", "v1")))
        return Anchor(kind="paper", data={"version": version, "file": file, "sha256": sha256_text(text)})
    adapter, of_its_text = at.adapters.get(at.kind), Anchor(kind=at.kind, data={"sha256": sha256_text(chunk.text)})
    try:
        return adapter.anchor(at.src, locator) if adapter is not None else of_its_text
    except Exception:  # noqa: BLE001
        return of_its_text


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
