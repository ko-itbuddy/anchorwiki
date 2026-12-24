"""Ingest use case: chunk registered sources according to pack `extract.toml`."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace
from functools import cache

from kagkit.application.keep_anchors import keep_stored_anchors
from kagkit.application.snapshot_uc import folders_away
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.chunking import (
    chunk_code_symbols,
    chunk_design_units,
    chunk_law_articles,
    chunk_list_lines,
    chunk_markdown_sections,
    chunk_paper_paragraphs,
    stable_chunk_id,
    chunk_web_sections,
    says_something,
)
from kagkit.domain.documents import DOCUMENT, FILE_HASH
from kagkit.domain.model import Rows, Anchor, Locator, canonical_json
from kagkit.domain.not_seen import FOLDER_CLOSED, why_unreadable
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.personal_data import Settings, document_of, find_personal, piece_texts, values_of
from kagkit.domain.read_from import with_branch
from kagkit.domain.redaction import Refusal, find_values, is_code_path
from kagkit.domain.row_hash import parse_row_key
from kagkit.domain.stand_in import IN_THE_CLOUD, LFS_POINTER, in_the_cloud, is_lfs_pointer
from kagkit.domain.pack_schema import ChunkerRule, Pack
from kagkit.domain.path_pattern import path_matches
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS


@dataclass(frozen=True)
class IngestOutcome:
    ok: bool
    chunks_written: int
    errors: list[str]
    refused: tuple[Refusal, ...] = ()
    unread: dict[tuple[str, str], str] = field(default_factory=dict)  # (source, file, or folder with a / at its end) -> why
    gone: int = 0  # texts that stood in the rows before and do not any more
    held: tuple[str, ...] = ()  # reviewed passages that no original has any more, and that stay
    without_text: tuple[str, ...] = ()  # sources that never gave a piece and give none now
    away: dict[str, int] = field(default_factory=dict)  # source whose folder cannot be read or was emptied -> pieces it had; they stay
    lost: dict[str, int] = field(default_factory=dict)  # source that gives none now -> pieces it had; they stay, with `go_on` as many went
    # (source, document, line, kind) of the personal data that keeps a document from being stored; its pieces stay
    personal: list[tuple[str, str, int, str]] = field(default_factory=list)
    told: tuple[str, ...] = ()  # code that was read without its language server, or that the server and the parser read differently


def _safe_chunks(source: str, path: str, text: str, chunks: list, refused: list[Refusal]) -> list:
    """Leave out the chunks of one file that hold a sensitive value, citing the file line."""
    code = is_code_path(path)
    # A multi-line private key may be split over chunks: match its long lines too.
    pieces = {
        line.strip(): finding
        for finding in find_values(text, code=code)
        if finding.kind == "private_key"
        for line in text[finding.start : finding.end].split("\n")
        if len(line.strip()) >= 16
    }
    kept = []
    for chunk in chunks:
        inside = [f for piece, f in pieces.items() if piece in chunk.text]
        own = find_values(chunk.text, code=code)
        if not inside and not own:
            kept.append(chunk)
            continue
        if inside:
            line, kind = inside[0].line, inside[0].kind
        else:
            at = text.find(chunk.text[own[0].start : own[0].end])
            line = text.count("\n", 0, at) + 1 if at >= 0 else own[0].line
            kind = own[0].kind
        entry = Refusal("chunk", "chunk", source, f"{path}:{line}", kind)
        if entry not in refused:
            refused.append(entry)
    return kept


def _new_personal_data(
    settings: Settings, source: str, document: str, text: str, stored: list[dict[str, object]]
) -> list[tuple[str, str, int, str]]:
    """The finds that keep this document from being stored: none when it is allowed, or `stored` holds every value."""
    if (source, document) in settings.allowed or not (finds := find_personal(text, settings.patterns)):
        return []
    held = (piece_texts(str(c["text"]), json.loads(str(c["locator_json"]))) for c in stored)
    if values_of(text, settings.patterns) <= set().union(*(values_of(t, settings.patterns) for texts in held for t in texts)):
        return []
    return [(source, document, found.line, found.kind) for found in dict.fromkeys(finds)]


def _had_text(rows: Rows, source: str, names_file: str, file: str) -> bool:
    """Whether the real text of this file was read before. A pointer that was always one is stored as it is."""
    return any(
        c["source"] == source and not is_lfs_pointer(str(c["text"])) and json.loads(str(c["locator_json"])).get(names_file) == file
        for c in rows.table("chunk"))


def _cut_elsewhere(old: list[dict[str, object]], new: list[dict[str, object]], text: str) -> dict[str, dict[str, object]]:
    """Id of an old piece whose text still stands in the file word for word -> the new piece that holds its first line."""
    ids, whole = {c["chunk_id"] for c in new}, text.replace("\r\n", "\n")
    spans = [(json.loads(str(c["locator_json"])), c) for c in new]
    found: dict[str, dict[str, object]] = {}
    for piece in old:
        if piece["chunk_id"] in ids or (at := whole.find(str(piece["text"]))) < 0:
            continue
        line = whole.count("\n", 0, at) + 1
        if home := next((c for place, c in spans if place["line"] <= line <= place["line_end"]), None):
            found[str(piece["chunk_id"])] = home
    return found


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


# Which part of a chunk's locator names its file; the chunks of other kinds name an act or a page.
NAMES_FILE = {"code": "path", "doc": "doc_id", "doc_lines": "doc_id", "design": "file"}


def _reviewed_chunk_ids(rows: Rows) -> set[str]:
    pinned = {str(cn["chunk_id"]) for cn in rows.table("chunk_node") if cn.get("confidence") == "confirmed"}
    for table in ("evidence", "review"):
        for row in rows.table(table):
            name, parts = parse_row_key(str(row["row_key"]))
            if name == "chunk_node":
                pinned.add(str(parts[0]))
    return pinned


def cut_mark(rows: Rows, name: str, state: str) -> str:
    """All that decides what `chunk_rows` with `only_if_changed` makes of this source, for one pack and one program.

    `state` stands for the content of the source. While the mark is the same, so is the outcome.
    """
    chunks = [c for c in rows.table("chunk") if c["source"] == name]
    held = _reviewed_chunk_ids(rows)
    parts = [
        [s for s in own_sources(rows.table("source")) if s["name"] == name],
        state,
        sorted([str(c["chunk_id"]), str(c["locator_json"])] for c in chunks),
        sorted(str(c["chunk_id"]) for c in chunks if c["chunk_id"] in held),
    ]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def chunk_rows(
    fs: WorkspaceFS,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    rows: Rows,
    *,
    kb_dir: str,
    source_filter: str | Collection[str] | None = None,
    only_if_changed: bool = False,
    go_on: bool = False,
    settled: Collection[str] = (),
) -> tuple[Rows, IngestOutcome]:
    """Chunk sources in memory. `only_if_changed` leaves rows alone unless the text moved.

    `go_on`: a source without anything to chunk is no error, and loses the chunks it had.

    A file that cannot be read is named in `unread` and keeps the chunks it had. So do the files of a folder that this
    user may not open: it is named there with a "/" at its end. Where the chunks do not name their file, each
    old one stays that no new one takes the place of.

    A document with personal data that is new to its pieces and not allowed in kb.toml is named in `personal`, is not
    stored and keeps the chunks it had. Code is not looked at.

    `settled`: sources that this program read before with this pack. A document of theirs whose file has the hash that its
    row keeps, and is cut as it is stored, keeps its chunks without being looked through.
    """
    sources = own_sources(rows.table("source"))
    if source_filter:
        names = {source_filter} if isinstance(source_filter, str) else source_filter
        sources = [s for s in sources if s["name"] in names]
    if not sources:
        return rows, IngestOutcome(ok=False, chunks_written=0, errors=["empty input: zero sources to ingest"])

    new_chunks: list[dict[str, object]] = []
    errors: list[str] = []
    refused: list[Refusal] = []
    refused_sources: set[str] = set()
    unread: dict[tuple[str, str], str] = {}
    of_text: set[str] = set()
    has_config = fs.exists(fs.join_path(kb_dir, "kb.toml"))
    settings = fs.read_kb_config(kb_dir).personal if has_config else Settings()
    personal: list[tuple[str, str, int, str]] = []
    told: list[str] = []
    cut_elsewhere: dict[str, dict[str, object]] = {}  # id of an old piece -> the new one in its place

    @cache
    def stored_pieces() -> dict[tuple[str, str], list[dict[str, object]]]:
        """(source, document) -> the pieces that are stored of it."""
        found: dict[tuple[str, str], list[dict[str, object]]] = {}
        for c in rows.table("chunk"):
            found.setdefault((str(c["source"]), document_of(json.loads(str(c["locator_json"])))), []).append(c)
        return found

    @cache
    def read_hashes() -> dict[tuple[str, str], str]:
        """(source, document) -> the hash of the file that the row of the document was drawn from."""
        found = {}
        for item in rows.table("evidence") if settled else ():
            if str(item["row_key"]).startswith(f"node:{DOCUMENT}.") and (digest := json.loads(str(item["anchor_json"])).get(FILE_HASH)):
                found[(str(item["source"]), document_of(json.loads(str(item["locator_json"]))))] = str(digest)
        return found

    def as_stored(source: str, document: str, text: str, digest: Callable[[], str]) -> list[dict[str, object]]:
        """The stored pieces of a document that is the same as when they were cut; [] = it has to be read."""
        if source not in settled or (known := read_hashes().get((source, document))) is None or known != digest():
            return []
        pieces = stored_pieces().get((source, document), [])
        cut = sorted(c.chunk_id for c in chunk_markdown_sections(source, document, text) if says_something(c.text))
        whole = cut == sorted(str(c["chunk_id"]) for c in pieces) and not any("revision" in json.loads(str(c["anchor_json"])) for c in pieces)
        return [dict(c) for c in pieces] if whole else []

    def keeps_back(source: str, document: str, text: str) -> bool:
        finds = _new_personal_data(settings, source, document, text, stored_pieces().get((source, document), []))
        personal.extend(finds)
        return bool(finds)


    # With nothing left in the folder nobody can tell a disk that is not connected from files that were deleted.
    away = {name: sum(c["source"] == name for c in rows.table("chunk")) for name in folders_away(fs, sources, kb_dir, rows.table)}
    for raw in sources:
        if raw["name"] in away:
            continue
        src = resolve_source(raw, kb_dir, fs)
        adapter_name = pack.adapter_of(src.kind)
        adapter = evidence_adapters.get(adapter_name)
        vcs = vcs_by_kind.get(adapter_name) or vcs_by_kind.get("none")
        if vcs is None:
            errors.append(f"source {src.name!r}: missing VCS adapter")
            continue

        rules = [c for c in pack.chunkers if c.source_kind == src.kind or c.source_kind == adapter_name]
        if not rules:
            continue

        if adapter_name != "code":  # code in most languages gives rows and no pieces
            of_text.add(src.name)

        # Handle web snapshots under <kb_dir>/snapshots.
        if adapter_name == "web":
            snap_dir = fs.join_path(kb_dir, "snapshots")
            files = fs.list_files(snap_dir, "*.txt") + fs.list_files(snap_dir, "*.md")
            for fpath in files:
                name = "snapshots/" + fpath.replace("\\", "/").rsplit("/", 1)[-1]
                try:
                    text = fs.read_text(fpath)
                except (OSError, ValueError) as exc:
                    unread[(src.name, name)] = why_unreadable(exc)
                    continue
                meta_path = fpath + ".meta.json"
                retrieved_at = ""
                url = src.location
                if fs.exists(meta_path):
                    meta = fs.read_json(meta_path)
                    retrieved_at = str(meta.get("retrieved_at", ""))
                    url = str(meta.get("url", url))
                # A piece of a web page names its address; an address that holds personal data is not said.
                document = name if find_personal(url, settings.patterns) else url
                if not is_code_path(name) and keeps_back(src.name, document, text):
                    continue
                sha = _sha256_text(text)
                split = [c for c in chunk_web_sections(src.name, url, text) if says_something(c.text)]
                if find_values(url):
                    refused.append(Refusal("chunk", "chunk", src.name, f"{name}.meta.json:1", "url_credential"))
                    safe = []
                else:
                    safe = _safe_chunks(src.name, name, text, split, refused)
                if len(safe) != len(split):
                    refused_sources.add(src.name)
                for rc in safe:
                    anc = Anchor(kind="web", data={"retrieved_at": retrieved_at, "sha256": sha})
                    new_chunks.append(
                        {
                            "chunk_id": rc.chunk_id,
                            "source": src.name,
                            "locator_json": canonical_json(rc.locator),
                            "anchor_json": anc.to_json(),
                            "parent_id": rc.parent_id,
                            "text": rc.text,
                        }
                    )
            continue

        try:
            sha = vcs.head(src)
            rel_files = vcs.list_files(src, sha)
        except (RuntimeError, OSError) as exc:
            errors.append(f"source {src.name!r}: {exc}")
            continue
        for folder in vcs.closed_folders(src) if hasattr(vcs, "closed_folders") else ():
            unread[(src.name, f"{folder}/")] = FOLDER_CLOSED
        def rule_for(rel: str, rules: list[ChunkerRule] = rules) -> ChunkerRule | None:
            return next((r for r in rules if any(path_matches(rel, g) for g in r.globs)), None)

        chunked = [(rel, rule) for rel in rel_files if (rule := rule_for(rel))]
        not_here = {real: IN_THE_CLOUD for rel in rel_files if (real := in_the_cloud(rel)) and real not in rel_files and rule_for(real)}
        vcs.prefetch(src, sha, [rel for rel, _ in chunked])
        code: dict[str, str] = {}
        for rel in (rel for rel, rule in chunked if rule.strategy == "code_symbols"):
            try:
                code[rel] = vcs.show(src, sha, rel)
            except (RuntimeError, OSError, ValueError):
                continue  # named below
        if code:
            told += evidence_adapters["code"].confirm(src.name, code)
        for rel, matched_rule in one_by_one(chunked, src.name):
            try:
                text = vcs.show(src, sha, rel)
            except (RuntimeError, OSError, ValueError) as exc:
                unread[(src.name, rel)] = why_unreadable(exc)
                continue
            if is_lfs_pointer(text) and _had_text(rows, src.name, NAMES_FILE.get(adapter_name, ""), rel):
                not_here[rel] = LFS_POINTER
                continue
            if adapter_name == "doc" and matched_rule.strategy == "markdown_sections" and (
                    same := as_stored(src.name, rel, text, lambda: vcs.blob_sha(src, sha, rel))):
                new_chunks += same
                continue
            # As the pieces name it: those of web sections name the place of the source and no file.
            document = src.location if matched_rule.strategy == "web_sections" else rel
            if not is_code_path(rel) and keeps_back(src.name, document, text):
                continue
            raw_chunks = []
            if matched_rule.strategy == "markdown_sections":
                raw_chunks = chunk_markdown_sections(src.name, rel, text)
            elif matched_rule.strategy == "list_lines":
                raw_chunks = chunk_list_lines(src.name, rel, text)
            elif matched_rule.strategy == "code_symbols":
                try:
                    defined = evidence_adapters["code"].defined(rel, text)
                except RuntimeError as exc:  # a parser is not installed: the words say how to get it
                    unread[(src.name, rel)] = str(exc)
                    continue
                raw_chunks = chunk_code_symbols(src.name, rel, text, defined)
            elif matched_rule.strategy == "law_articles":
                raw_chunks = chunk_law_articles(src.name, rel, text)
            elif matched_rule.strategy == "paper_paragraphs":
                raw_chunks = chunk_paper_paragraphs(src.name, rel, text)
            elif matched_rule.strategy == "web_sections":
                raw_chunks = chunk_web_sections(src.name, src.location, text)
            elif matched_rule.strategy == "design_units":
                raw_chunks = chunk_design_units(src.name, rel, text)
            else:
                errors.append(f"unknown chunker strategy: {matched_rule.strategy!r}")
                continue

            if adapter_name == "code" and any("path" not in rc.locator for rc in raw_chunks):
                errors.append(
                    f"source {src.name!r}: {rel} is split by {matched_rule.strategy!r}, which a code "
                    "source cannot cite; register markdown folders as a 'doc' source"
                )
                continue

            # Left out here and not by the splitters: their numbers are part of citations, and a rule may be cited.
            raw_chunks = [c for c in raw_chunks if says_something(c.text)]
            safe = _safe_chunks(src.name, rel, text, raw_chunks, refused)
            if len(safe) != len(raw_chunks):
                refused_sources.add(src.name)
            before = len(new_chunks)
            for rc in safe:
                loc = Locator(kind=adapter_name, data=dict(rc.locator))
                if adapter_name == "code":
                    anc_data = {
                        "commit": sha,
                        "blob_sha": vcs.blob_sha(src, sha, rel),
                        "sha256": hashlib.sha256(rc.text.encode("utf-8")).hexdigest(),
                    }
                    anc = Anchor(kind="code", data=with_branch(anc_data, vcs.branch_read(src)))
                elif adapter_name == "law":
                    anc_data = {
                        "effective_from": str(rc.locator.get("effective_from", "")),
                        "version": str(rc.locator.get("version", "v1")),
                        "sha256": _sha256_text(rc.text),
                    }
                    anc = Anchor(kind="law", data=anc_data)
                elif adapter_name == "paper":
                    ver = str(src.settings.get("version", "v1"))
                    anc = Anchor(
                        kind="paper",
                        data={"version": ver, "sha256": _sha256_text(text)},
                    )
                else:
                    if adapter is not None:
                        try:
                            anc = adapter.anchor(src, loc)
                        except Exception:  # noqa: BLE001
                            anc = Anchor(kind=adapter_name, data={"sha256": _sha256_text(rc.text)})
                    else:
                        anc = Anchor(kind=adapter_name, data={"sha256": _sha256_text(rc.text)})

                new_chunks.append(
                    {
                        "chunk_id": rc.chunk_id,
                        "source": src.name,
                        "locator_json": loc.to_json(),
                        "anchor_json": anc.to_json(),
                        "parent_id": rc.parent_id,
                        "text": rc.text,
                    }
                )

            if matched_rule.strategy == "code_symbols":
                cut_elsewhere |= _cut_elsewhere(stored_pieces().get((src.name, rel), []), new_chunks[before:], text)

        for rel, why in not_here.items():
            unread[(src.name, rel)] = why

    kept_back = dict.fromkeys((source, document) for source, document, _, _ in personal)
    back_sources = {source for source, _ in kept_back}
    gave = {str(c["source"]) for c in new_chunks} | refused_sources | back_sources | set(away)  # before the old chunks of unread files are added
    if unread:
        names_file = {str(s["name"]): NAMES_FILE.get(pack.adapter_of(str(s["kind"])), "") for s in sources}
        nameless = {source for source, _ in unread if not names_file[source]}
        places = {(c["source"], c["locator_json"]) for c in new_chunks}
        for old_chunk in rows.table("chunk"):
            if old_chunk["source"] in nameless:
                if (old_chunk["source"], old_chunk["locator_json"]) not in places:
                    new_chunks.append(dict(old_chunk))
                continue
            where = json.loads(old_chunk["locator_json"]).get(names_file.get(old_chunk["source"], ""))
            if any(source == old_chunk["source"] and (where == at or at.endswith("/") and str(where).startswith(at)) for source, at in unread):
                new_chunks.append(dict(old_chunk))
    if kept_back:
        places = {(c["source"], c["locator_json"]) for c in new_chunks}
        new_chunks += [dict(c) for key in kept_back for c in stored_pieces().get(key, []) if (c["source"], c["locator_json"]) not in places]
    if errors:
        return rows, IngestOutcome(ok=False, chunks_written=0, errors=errors, refused=tuple(refused), personal=personal)
    without_text, lost = [], {}
    if not only_if_changed:
        half_read = {source for source, _ in unread}
        for name in (str(s["name"]) for s in sources if s["name"] not in gave):
            had = [c for c in rows.table("chunk") if c["source"] == name]
            if had and name in half_read:  # what could not be read may hold it: nobody emptied this source
                stays = {str(c["chunk_id"]) for c in new_chunks if c["source"] == name}
                new_chunks += [dict(c) for c in had if str(c["chunk_id"]) not in stays]
            elif had and go_on:
                if name in of_text and (out := {str(c["chunk_id"]) for c in had} - _reviewed_chunk_ids(rows)):
                    lost[name] = len(out)
            elif had:
                lost[name] = len(had)
            elif name in of_text and name not in half_read and not go_on:
                without_text.append(name)

    # Identical blocks under identical headings would share an id: number the repeats.
    seen: dict[str, int] = {}
    for c in new_chunks:
        cid = str(c["chunk_id"])
        seen[cid] = seen.get(cid, 0) + 1
        if seen[cid] > 1:
            c["chunk_id"] = stable_chunk_id(str(c["source"]), f"{cid}#{seen[cid]}", str(c["text"]))

    # Replace chunks for ingested sources cleanly (preserving other sources).
    affected_sources = {str(c["source"]) for c in new_chunks} | refused_sources | back_sources
    if go_on:
        affected_sources = {str(s["name"]) for s in sources if s["name"] not in away}
    if only_if_changed:
        affected_sources = {str(s["name"]) for s in sources if s["name"] not in away}

        def identity(chunks: list[dict[str, object]]) -> list[tuple[str, str]]:
            return sorted(
                (str(c["chunk_id"]), canonical_json(json.loads(str(c["locator_json"]))))
                for c in chunks
                if c["source"] in affected_sources
            )

        new_ids = {c["chunk_id"] for c in new_chunks}
        kept_old = _reviewed_chunk_ids(rows)
        old = [c for c in rows.table("chunk") if not (c["chunk_id"] in kept_old and c["chunk_id"] not in new_ids)]
        if identity(old) == identity(new_chunks):
            return rows, IngestOutcome(ok=True, chunks_written=0, errors=[], refused=tuple(refused), personal=personal)
    kept_chunks = [c for c in rows.table("chunk") if c["source"] not in affected_sources]
    # A chunk that carries a reviewed or evidenced link is never deleted: its evidence
    # and review history would dangle. It reads as changed and is filtered at search.
    reviewed = _reviewed_chunk_ids(rows)
    new_ids = {c["chunk_id"] for c in new_chunks}
    held = [
        c
        for c in rows.table("chunk")
        if c["source"] in affected_sources and c["chunk_id"] in reviewed and c["chunk_id"] not in new_ids
    ]
    rows = rows.copy()
    rows.set_table("chunk", kept_chunks + held + new_chunks)
    # Keep only valid chunk_node references.
    valid_cids = {c["chunk_id"] for c in rows.table("chunk")}
    kept_cn = [cn for cn in rows.table("chunk_node") if cn["chunk_id"] in valid_cids]
    linked = {(cn["chunk_id"], cn["node_id"]) for cn in kept_cn}
    for cn in rows.table("chunk_node"):  # a link goes with its text when only the cut has changed
        if cn["chunk_id"] not in valid_cids and (home := cut_elsewhere.get(str(cn["chunk_id"]))) is not None:
            if (home["chunk_id"], cn["node_id"]) not in linked:
                linked.add((home["chunk_id"], cn["node_id"]))
                kept_cn.append({**cn, "chunk_id": home["chunk_id"]})
    rows.set_table("chunk_node", kept_cn)
    # Keep JSON canonical for locator/anchor checks.
    for c in new_chunks:
        json.loads(str(c["locator_json"]))
        json.loads(str(c["anchor_json"]))

    return rows, IngestOutcome(ok=True, chunks_written=len(new_chunks), errors=[], refused=tuple(refused), unread=unread, without_text=tuple(without_text), away=away, lost=lost,
                              held=tuple(str(c["chunk_id"]) for c in held), personal=personal, told=tuple(told))


def ingest_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    source_filter: str | Collection[str] | None = None,
    only_if_changed: bool = False,
    go_on: bool = False,
    settled: Collection[str] = (),
) -> IngestOutcome:
    """The originals are read before the unit of work opens; again inside it when somebody wrote to the KB meanwhile."""

    def cut(stored: Rows) -> tuple[Rows | None, IngestOutcome]:
        """(the rows to write, None when there is nothing to write; what was found)."""
        rows, outcome = chunk_rows(
            fs,
            pack,
            vcs_by_kind,
            evidence_adapters,
            stored,
            kb_dir=kb_dir,
            source_filter=source_filter,
            only_if_changed=only_if_changed,
            go_on=go_on,
            settled=settled,
        )
        if not (outcome.ok and (outcome.chunks_written or outcome.refused or go_on or (outcome.personal and not only_if_changed))):
            return None, outcome
        sources = {str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(stored.table("source"))}
        rows = keep_stored_anchors(stored, rows, sources, vcs_by_kind.get("code"))
        before, now = ({str(c["text"]) for c in r.table("chunk")} for r in (stored, rows))
        return rows, replace(outcome, gone=len(before - now))

    with codec.look(dump_dir) as look:
        mark, (rows, outcome) = look.mark(), cut(look.everything())
    if rows is None:
        return outcome
    with codec.change(dump_dir) as unit:
        if unit.mark() != mark:
            rows, outcome = cut(unit.everything())
            if rows is None:
                return outcome
        unit.become(rows)
        late = unit.keep()
    if late:
        outcome = replace(
            outcome,
            chunks_written=outcome.chunks_written - sum(r.table == "chunk" for r in late),
            refused=outcome.refused + late,
        )
    return outcome
