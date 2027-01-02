"""`doc` evidence adapter: doc_id#section:paragraph with sha256 or revisioned anchor.

Supports sources exposing a revision number (e.g., remote document tools or design
files with version IDs) via `RevisionedDocPort`. For revisioned docs, the anchor is
`{doc_id, revision, sha256}`, and remote text is cached only under section 8 rules. A file that a command saved from a
service is a file of its source and is committed with it. Whether the SQL files in git hold the text of a passage is a
matter of their format (`gungye_wiki/domain/model.LOCAL_COLUMNS`), not of this adapter.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from datetime import date
from os.path import isfile  # those of Path stop with an error below a closed folder
from pathlib import Path
from collections.abc import Collection
from typing import Any

from gungye_wiki.adapters.vcs import annex_fill
from gungye_wiki.adapters.vcs.git_facts import once
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.adapters.vcs.inside import annex_stand_in, honoured_stand_in, source_file_name
from gungye_wiki.adapters.vcs.source_files import content_state, doc_text, files_under, read_doc_text, read_json, sha256_text
from gungye_wiki.domain.cache_policy import check_cache_path_admission
from gungye_wiki.domain.chunking import TITLES_MODE, RawChunk, chunk_list_lines, chunk_markdown_sections, chunk_markdown_titles, places_by_line
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.doc_formats import EXTRA_DOC_GLOBS, MOST_BYTES, is_binary_doc
from gungye_wiki.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
    unsafe_relpath,
)
from gungye_wiki.domain.not_seen import ClosedByName, closed_name, closed_to_record
from gungye_wiki.domain.signs import is_number
from gungye_wiki.domain.source_date import NO_GIT, NOT_COMMITTED, NOT_STORED, SourceDate, since_missing, unknown
from gungye_wiki.domain.stand_in import annex_key, annex_pointer_message, is_annex_pointer, line_end_forms, proved
from gungye_wiki.ports.protocols import RevisionedDocPort, SourceCache

_AT_ONCE = 4  # git processes that date the lines of files

class _Blocks:
    """The blocks of one document, looked up by place or by content hash."""

    def __init__(self, chunks: list[RawChunk], number: str) -> None:
        self.by_place: dict[tuple[str, int], str] = {}
        self.by_sha: dict[str, list[tuple[dict[str, Any], str]]] = {}
        for chunk in chunks:
            place = (str(chunk.locator["section"]), int(chunk.locator[number]))
            self.by_place.setdefault(place, chunk.text)
            self.by_sha.setdefault(sha256_text(chunk.text), []).append((chunk.locator, chunk.text))


def _committed_span(source: str, text: str, loc: Locator, sha: str) -> tuple[int, int] | None:
    """First and last line of the cited block in the committed text; None when it is not there."""
    lines = text.split("\n")
    at = 0
    found: list[tuple[bool, tuple[int, int]]] = []
    for chunk in chunk_markdown_sections(source, "", text):  # in the order of the document
        size = chunk.text.count("\n") + 1
        while at + size <= len(lines) and "\n".join(lines[at : at + size]).strip() != chunk.text:
            at += 1
        if at + size > len(lines):
            return None
        if sha256_text(chunk.text) == sha:
            here = all(chunk.locator[key] == loc.data.get(key) for key in ("section", "paragraph"))
            found.append((here, (at + 1, at + size)))
        at += size
    exact = [span for here, span in found if here] or [span for _, span in found]
    return exact[0] if len(exact) == 1 else None


class DocEvidenceAdapter:
    kind = "doc"
    part_key = "doc_id"
    number = "paragraph"  # which part of a locator tells the blocks below one heading apart

    def cut(self, source: str, doc_id: str, text: str) -> list[RawChunk]:
        return chunk_markdown_sections(source, doc_id, text)

    def _place_by_line(self, source: str, doc_id: str, raw: str, section: str, number: int, words: str) -> dict[str, Any] | None:
        places = once((f"{self.kind}_by_line", source, doc_id, raw), lambda: places_by_line(source, doc_id, raw))
        return places.get((section, number, words))

    def _span(self, source: str, text: str, loc: Locator, sha: str) -> tuple[int, int] | None:
        return _committed_span(source, text, loc, sha)

    def _blocks(self, src: Source, doc_id: str, raw: str) -> _Blocks:
        titles = self.kind == "doc" and src.settings.get("mode") == TITLES_MODE
        cut = chunk_markdown_titles if titles else self.cut
        return once((f"{self.kind}_blocks", src.name, doc_id, raw, titles), lambda: _Blocks(cut(src.name, doc_id, raw), self.number))

    def __init__(
        self,
        revision_port: RevisionedDocPort | None = None,
        cache: SourceCache | None = None,
        vcs: GitVersionControl | None = None,
    ) -> None:
        self.vcs = vcs or GitVersionControl()
        self.revision_port = revision_port
        self.cache = cache

    def parse(self, text: str) -> Locator:
        doc_id, _, rest = text.strip().partition("#")
        section, _, paragraph = rest.rpartition(":")
        if not doc_id or ":" in doc_id or not section or not is_number(paragraph):
            raise ValueError(f"cannot parse doc locator: {text!r}")
        return Locator(kind=self.kind, data={"doc_id": doc_id, "section": section, self.number: int(paragraph)})

    def format(self, loc: Locator, gye: Anchor) -> str:
        doc_id = loc.data.get("doc_id", "")
        section = loc.data.get("section", "root")
        para = loc.data.get(self.number, 1)
        rev = gye.data.get("revision")
        sha = str(gye.data.get("sha256", ""))[:7]
        if rev:
            return f"{doc_id}#{section}:{para}@r{rev}:{sha}" if sha else f"{doc_id}#{section}:{para}@r{rev}"
        return f"{doc_id}#{section}:{para}@{sha}" if sha else f"{doc_id}#{section}:{para}"

    def current_revision(self, src: Source, doc_id: str) -> str | None:
        """Cheap per-doc revision check. Returns None for plain unversioned local folders."""
        if self.revision_port is not None:
            return self.revision_port.current_revision(src, doc_id)
        base = Path(src.location).resolve()
        manifest = (base.parent if isfile(base) else base) / ".revisions.json"
        if manifest.is_file():
            try:
                data = read_json(manifest)
                if isinstance(data, dict) and doc_id in data:
                    return str(data[doc_id])
            except ValueError:
                return None
        return None

    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str:
        """Implement `RevisionedDocPort.fetch_doc` returning markdown text."""
        text, _ = self.fetch_revisioned_doc(src, doc_id, revision)
        return text

    def fetch_revisioned_doc(
        self, src: Source, doc_id: str, revision: str
    ) -> tuple[str, bool]:
        """Fetch full text for a revisioned doc using §8 cache. Never writes to repo.

        Returns `(text, cache_ok)`.
        """
        cache_key = f"{src.name}|doc|{doc_id}@{revision}|{doc_id}"
        if self.cache is not None:
            cached = self.cache.get(cache_key, doc_id)
            if cached is not None:
                return cached, True

        if self.revision_port is not None:
            full_text = self.revision_port.fetch_doc(src, doc_id, revision)
        else:
            full_text = read_doc_text(self._doc_path(src, doc_id), src.opens_by_name)

        cache_ok = True
        if self.cache is not None:
            ok, _ = self.cache.put(
                cache_key,
                doc_id,
                full_text,
                {
                    "source": src.name,
                    "kind": "doc",
                    "anchor_json": json.dumps(
                        {"doc_id": doc_id, "revision": revision},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    "locator_path": doc_id,
                },
                full_text=full_text,
            )
            cache_ok = ok
        return full_text, cache_ok

    def _doc_path(self, src: Source, doc_id: str) -> Path:
        base = Path(src.location).resolve(strict=True)
        if isfile(base):
            if doc_id and doc_id != base.name:
                raise FileNotFoundError(f"doc not found: {doc_id}")
            return base
        if unsafe_relpath(doc_id):
            raise ValueError(f"doc_id leaves the source: {doc_id!r}")
        target = (base / doc_id).resolve(strict=True)
        if not target.is_relative_to(base):
            raise ValueError(f"doc_id leaves the source: {doc_id!r}")
        return target

    def _kept_elsewhere(self, src: Source, doc_id: str) -> str:
        """What git-annex left in place of this document, "" when its content is here or it is not one of git-annex."""
        if self.revision_port is not None or unsafe_relpath(doc_id) or closed_name(doc_id, src.opens_by_name):
            return ""  # a closed name is not opened, also not to see what lies there
        file, folder = self._place(src, doc_id)
        if not file.parent.resolve().is_relative_to(folder.resolve()):
            return ""
        found = annex_stand_in(file)
        return found if found and honoured_stand_in(folder, found) else ""

    @staticmethod
    def _place(src: Source, doc_id: str) -> tuple[Path, Path]:
        """The file of a document, and the folder of the source that it lies in."""
        base = Path(src.location)
        if doc_id == base.name and not base.is_dir():  # the source is this one document
            return base, base.parent
        return base / doc_id, base

    def _told_of(self, src: Source, doc_id: str, stand_in: str) -> tuple[str, str]:
        """What is said of a stand-in, and why it was left when that is not only that the content is absent."""
        file, folder = self._place(src, doc_id)
        left = annex_fill.why_left(file)
        return annex_pointer_message(doc_id, stand_in, why=left, folder=annex_fill.real_place(folder)), left

    def _proved(self, src: Source, doc_id: str, stand_in: str, block: str) -> str:
        """What the history of the document says of content that is not here: see `stand_in.proved`."""
        if not (key := annex_key(stand_in)):
            return "the key of git-annex has no SHA256"
        place, path_of = self._as_files(src, {doc_id})

        def read() -> list[tuple[int, str, Collection[str]] | None]:
            found: list[tuple[int, str, Collection[str]] | None] = [None] if self.vcs.is_shallow(place) else []
            for data in self.vcs.file_versions(place, self.vcs.head(place, "HEAD"), path_of[doc_id]):
                if data is None or len(data) > MOST_BYTES:
                    found.append(None)
                    continue
                if is_annex_pointer(data.decode("utf-8", "replace")):
                    continue  # a version that only says where its content is holds no content to compare
                try:
                    blocks = self._blocks(src, doc_id, doc_text(Path(doc_id).name, data))
                except ValueError:
                    found.append(None)  # these bytes cannot be read: the history is incomplete
                    continue
                for form in (data,) if is_binary_doc(Path(doc_id).name) else line_end_forms(data):
                    found.append((len(form), hashlib.sha256(form).hexdigest(), blocks.by_sha.keys()))
            return found

        try:
            versions = once((f"{self.kind}_versions", src.name, src.location, doc_id), read)
        except (RuntimeError, OSError, ValueError):
            return "git cannot show the history of the document"
        return proved(versions, key[1], key[2], block)

    def document_of(self, src: Source, loc: Locator, gye: Anchor) -> str:
        doc_id = str(loc.data.get("doc_id") or "")
        if self.revision_port is not None and (gye.data.get("revision") or self.revision_port.current_revision(src, doc_id) is not None):
            return "" if not doc_id or unsafe_relpath(doc_id) else doc_id
        return source_file_name(src.location, doc_id)

    def _load_raw_doc(self, src: Source, doc_id: str, revision: str | None = None) -> str:
        if revision is not None and self.revision_port is not None:
            text, _ = self.fetch_revisioned_doc(src, doc_id, revision)
            return text
        if self.revision_port is not None:
            rev = self.revision_port.current_revision(src, doc_id)
            if rev is not None:
                text, _ = self.fetch_revisioned_doc(src, doc_id, rev)
                return text
        path = self._doc_path(src, doc_id)
        if not path.is_file():
            raise FileNotFoundError(f"doc not found: {path}")
        return read_doc_text(path, src.opens_by_name)

    def _load_chunks(
        self, src: Source, doc_id: str, revision: str | None = None
    ) -> tuple[str, _Blocks]:
        raw = self._load_raw_doc(src, doc_id, revision=revision)
        return raw, self._blocks(src, doc_id, raw)

    def read_full(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str]:
        doc_id = str(loc.data["doc_id"])
        rev = str(gye.data["revision"]) if gye.data.get("revision") else None
        full, blocks = self._load_chunks(src, doc_id, revision=rev)
        section = str(loc.data.get("section", "root"))
        para = int(loc.data.get(self.number, 1))
        expected = str(gye.data.get("sha256", ""))
        same = blocks.by_sha.get(expected) if expected else None
        for locator, text in same or ():
            if (locator["section"], locator[self.number]) == (section, para):
                return full, text
        if (section, para) in blocks.by_place:
            return full, blocks.by_place[section, para]
        masked_sec = mask_values(section, words=True)
        if masked_sec != section and (masked_sec, para) in blocks.by_place:
            return full, blocks.by_place[masked_sec, para]
        if same:
            return full, same[0][1]
        raise FileNotFoundError(f"doc block not found: {doc_id}#{section}:{para}")

    def read(self, src: Source, loc: Locator, gye: Anchor) -> str:
        _, snippet = self.read_full(src, loc, gye)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        doc_id = str(loc.data["doc_id"])
        if part := closed_name(doc_id, src.opens_by_name):
            raise ValueError(closed_to_record(part, doc_id))  # before the file is looked at: it may not even be here
        rev = self.current_revision(src, doc_id)
        if stand_in := self._kept_elsewhere(src, str(doc_id)):
            raise ValueError(self._told_of(src, str(doc_id), stand_in)[0])
        anc_stub = Anchor(kind=self.kind, data={"doc_id": doc_id, "revision": rev} if rev else {})
        snippet = self.read(src, loc, anc_stub)
        data: dict[str, Any] = {"sha256": sha256_text(snippet)}
        if rev is not None:
            data["doc_id"] = doc_id
            data["revision"] = rev
        return Anchor(kind=self.kind, data=data)

    def is_current(self, src: Source, loc: Locator, gye: Anchor) -> Drift:
        raw_doc_id = loc.data.get("doc_id")
        if not raw_doc_id:
            return Drift(status=DriftStatus.UNCHECKED, detail="missing doc_id in locator")
        doc_id = str(raw_doc_id)
        expected_sha = str(gye.data.get("sha256", ""))
        expected_rev = str(gye.data["revision"]) if gye.data.get("revision") else None
        section = str(loc.data.get("section", "root"))
        para = int(loc.data.get(self.number, 1))
        if stand_in := self._kept_elsewhere(src, doc_id):
            if fault := annex_fill.fault_left(self._place(src, doc_id)[0]):
                return Drift(status=DriftStatus.UNCHECKED, detail=fault)
            said, left = self._told_of(src, doc_id, stand_in)
            verdict = self._proved(src, doc_id, stand_in, expected_sha)
            if verdict == "same":
                return Drift(status=DriftStatus.UNCHECKED, detail=said, kept_elsewhere=True)
            if verdict == "changed":
                return Drift(status=DriftStatus.CHANGED, detail=f"text changed in {doc_id}; the new content is not here", unread_change=True)
            way = "" if left else ": get the content, then run the check again"
            why = f"{said}; cannot be told whether it still says this ({verdict}){way}"
            return Drift(status=DriftStatus.UNCHECKED, detail=why, kept_elsewhere=True, unproved=True)

        cur_rev = self.current_revision(src, doc_id)
        # Only a real revision port may vouch for text without reading it; a local
        # .revisions.json can be left unchanged while the file changes.
        if self.revision_port is not None and expected_rev is not None and cur_rev == expected_rev:
            return Drift(status=DriftStatus.SAME, detail=f"revision unchanged ({cur_rev})")

        try:
            raw, blocks = self._load_chunks(src, doc_id, revision=cur_rev)
        except FileNotFoundError:
            return Drift(status=DriftStatus.GONE, detail=f"the document is gone: {doc_id}")
        except (OSError, ValueError) as exc:
            return Drift(status=DriftStatus.UNCHECKED, detail=str(exc))

        new_anc_data: dict[str, Any] = {"sha256": expected_sha}
        if cur_rev is not None:
            new_anc_data["doc_id"] = doc_id
            new_anc_data["revision"] = cur_rev
        new_anc = Anchor(kind=self.kind, data=new_anc_data)

        def moved(mloc: dict[str, Any], detail: str) -> Drift:
            return Drift(
                status=DriftStatus.MOVED,
                detail=detail,
                new_locator=Locator(kind=self.kind, data=dict(mloc)),
                new_anchor=new_anc,
            )

        # The same heading can occur twice, so several blocks can share a place.
        hits = [mloc for mloc, _ in blocks.by_sha.get(expected_sha, [])]
        for mloc in hits:
            if (mloc["section"], mloc[self.number]) == (section, para):
                if expected_rev is not None and cur_rev is not None and cur_rev != expected_rev:
                    return moved(mloc, f"revision {expected_rev} -> {cur_rev}, block unchanged")
                return Drift(status=DriftStatus.SAME, detail="unchanged")

        if self.kind == "doc" and src.settings.get("mode") == TITLES_MODE:
            return Drift(DriftStatus.CHANGED, f"heading changed or removed: {doc_id}#{section}")

        # Moved only inside the same section, and only when the block is unambiguous.
        if len(hits) == 1 and hits[0].get("section") == section:
            return moved(hits[0], f"moved to {self.number} {hits[0].get(self.number)}")
        # Recorded below a line of code that looks like a heading: the same passage, if all else is as it was.
        if hits and (here := self._place_by_line(src.name, doc_id, raw, section, para, blocks.by_sha[expected_sha][0][1])):
            return moved(here, f"stands below {here['section']}, unchanged")
        return Drift(status=DriftStatus.CHANGED, detail=f"text changed in {doc_id}#{section}:{para}")

    @staticmethod
    def _as_files(src: Source, names: set[str]) -> tuple[Source, dict[str, str]]:
        """The folder to ask git about, and the file of each document in it."""
        base = Path(src.location).resolve()
        if isfile(base):  # the source is this one document
            return replace(src, location=str(base.parent)), dict.fromkeys(names, base.name)
        return src, {name: name for name in names}

    def outdated_since(self, src: Source, loc: Locator, gye: Anchor) -> str:
        """The day of the commit since which no block of the document says this."""
        name, sha = str(loc.data.get("doc_id") or ""), str(gye.data.get("sha256") or "")
        if self.revision_port is not None or not name or not sha:
            return ""
        place, path_of = self._as_files(src, {name})
        versions = self.vcs.dated_versions(place, self.vcs.head(place, "HEAD"), path_of[name])
        return since_missing(versions, lambda text: sha in self._blocks(src, name, text).by_sha)

    def text_then(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str] | None:
        """The cited block as git last had it, and the day of that commit; None when it cannot be read any more."""
        name, sha = str(loc.data.get("doc_id") or ""), str(gye.data.get("sha256") or "")
        if self.revision_port is not None or not name or not sha:
            return None
        try:
            place, path_of = self._as_files(src, {name})
            for at, text in self.vcs.dated_versions(place, self.vcs.head(place, "HEAD"), path_of[name]):
                if text is not None and (same := self._blocks(src, name, text).by_sha.get(sha)):
                    return same[0][1], at[:10]
        except (RuntimeError, OSError, ValueError):
            pass  # a folder outside git, or a history that cannot be read
        return None

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        """A block has no line numbers of its own: it is looked up in the committed document."""
        if self.revision_port is not None:
            return [unknown(NOT_STORED)] * len(cited)
        src, path_of = self._as_files(src, {str(loc.data.get("doc_id") or "") for loc, _ in cited})
        try:
            head = self.vcs.head(src, "HEAD")
            texts = self.vcs.read_files(src, head, sorted(set(path_of.values()) - {""}))
        except (RuntimeError, ValueError, OSError):
            return [unknown(NO_GIT)] * len(cited)
        places: list[tuple[str, tuple[int, int]] | None] = []
        for loc, gye in cited:
            path = path_of[str(loc.data.get("doc_id") or "")]
            text = texts.get(path, b"").decode("utf-8", "replace").replace("\r\n", "\n")
            if self.kind == "doc" and src.settings.get("mode") == TITLES_MODE:
                span = next(((c.lines.start, c.lines.stop - 1) for c in chunk_markdown_titles(src.name, str(loc.data["doc_id"]), text)
                             if c.lines and c.locator == loc.data and sha256_text(c.text) == gye.data.get("sha256")), None)
            else:
                span = self._span(src.name, text, loc, str(gye.data.get("sha256", "")))
            places.append((path, span) if span else None)
        with ThreadPoolExecutor(_AT_ONCE) as pool:  # one git process per file, as for code
            jobs = {
                path: pool.submit(copy_context().run, self.vcs.line_dates, src, head, path, [p[1] for p in places if p and p[0] == path])
                for path in {p[0] for p in places if p}
            }
            dated = {path: job.result() for path, job in jobs.items()}
        return [dated[p[0]][p[1]] if p else unknown(NOT_COMMITTED) for p in places]

    def is_servable(
        self, src: Source, gye: Anchor, as_of: date | None = None
    ) -> bool:
        expected_sha = str(gye.data.get("sha256", ""))
        if not expected_sha:
            return False
        doc_id = gye.data.get("doc_id")
        rev = gye.data.get("revision")
        if doc_id and rev and self.revision_port is not None:
            try:
                cur_rev = self.revision_port.current_revision(src, str(doc_id))
                if cur_rev is None:
                    return False
                raw = self._load_raw_doc(src, str(doc_id), revision=cur_rev)
                return expected_sha in self._blocks(src, str(doc_id), raw).by_sha
            except FileNotFoundError:
                return False

        base = Path(src.location).resolve()

        def hashes() -> set[str]:
            found: set[str] = set()
            for p in files_under(base, "*.md", "*.txt", *EXTRA_DOC_GLOBS):
                doc = p.name if isfile(base) else p.relative_to(base).as_posix()
                try:
                    found.update(self._blocks(src, doc, read_doc_text(p, src.opens_by_name)).by_sha)
                except (ClosedByName, OSError, UnicodeDecodeError, ValueError):
                    continue
            return found

        return expected_sha in once((f"{self.kind}_hashes", src.name, str(base)), hashes)

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        if self.revision_port is None:
            return CachePolicy(allowed=False, reason="local document is read from disk")
        doc_id = str(loc.data.get("doc_id", ""))
        ok, reason = check_cache_path_admission(doc_id)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:doc:{doc_id}", reason="ok")

    def state(self, src: Source) -> str | None:
        if self.revision_port is not None:
            return None  # the revisions live elsewhere
        base = Path(src.location).resolve()
        return content_state(base, *([base.parent / ".revisions.json"] if isfile(base) else []))

    def part_states(
        self, src: Source, parts: dict[str, list[dict[str, Any]]], since: str | None
    ) -> dict[str, str]:
        """`is_current` reads the document and the list of revisions, nothing else."""
        if self.revision_port is not None:
            return {}
        base = Path(src.location).resolve()
        manifest = (base.parent if isfile(base) else base) / ".revisions.json"
        revisions = content_state(manifest)
        found: dict[str, str] = {}
        for doc_id in parts:
            try:
                content = self._doc_path(src, doc_id).read_bytes()
            except (OSError, ValueError):
                continue
            if revisions is not None:
                found[doc_id] = f"{hashlib.sha256(content).hexdigest()}:{revisions}"
        return found


class DocLinesAdapter(DocEvidenceAdapter):
    """Documents of which each item of a list is cited by its line; a pack asks for it with `adapter = "doc_lines"`."""

    kind = "doc_lines"
    number = "line"

    def cut(self, source: str, doc_id: str, text: str) -> list[RawChunk]:
        return chunk_list_lines(source, doc_id, text)

    def _place_by_line(self, *_: Any) -> None:
        return None  # a block of a list was never named after a line of code

    def _span(self, source: str, text: str, loc: Locator, sha: str) -> tuple[int, int] | None:
        found = [c.locator for c in self.cut(source, "", text) if sha256_text(c.text) == sha]
        exact = [at for at in found if all(at[key] == loc.data.get(key) for key in ("section", "line"))] or found
        return (exact[0]["line"], exact[0].get("line_end", exact[0]["line"])) if len(exact) == 1 else None

    def read_full(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str]:
        """The cited text where it stands now: another line may have its number by then."""
        if gye.data.get("sha256"):
            found = self.is_current(src, loc, gye)
            loc = found.new_locator or loc
        return super().read_full(src, loc, gye)
