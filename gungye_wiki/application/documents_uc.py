"""The rows of documents: one for each, drawn from its text, and what becomes of them when files change, move or go.

`follow_documents` comes before the evidence is compared: a renamed document takes its row, reviews and citations
along, and one that a commit deleted goes through the usual deletion. Only git says where a file went; without a
commit that says so nothing is followed or deleted. `draw_documents` comes after the passages were cut.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.ingest_uc import NAMES_FILE
from gungye_wiki.application.follow_renames_uc import write_renamed
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.removal_uc import delete_rows, restore_rows
from gungye_wiki.application.snapshot_uc import folders_away
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.application.drawing import SUMMARY
from gungye_wiki.domain.chunking import TITLES_MODE
from gungye_wiki.domain.documents import (
    ADAPTER, DOCUMENT, FILE_HASH, Block, NAMED_PARTS, NAMES, below, blocks_of, is_mention, linked_paths, names_of, path_below, quoted_names, ticket_keys, title_of,
)
from gungye_wiki.domain.model import Rows, Source, canonical_json
from gungye_wiki.domain.node_id import evidence_by_key, new_id, place_of
from gungye_wiki.domain.pack_schema import FOLLOW, Pack
from gungye_wiki.domain.removal import DELETED, LIVE
from gungye_wiki.domain.renamed import Renames, take_along
from gungye_wiki.domain.row_hash import ITEMS_READ, format_row_key, row_key_for_row
from gungye_wiki.domain.stand_in import in_the_cloud
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.path_history import PathHistory
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker, VersionControl, WorkspaceFS

GONE = "the document is gone"  # the reason of a deletion by this module: only those come back by themselves
MAX_DOC_BYTES = 2 * 1024 * 1024
MANY = 5  # so many documents of one source, and more than half of them, do not go without a word

Row = dict[str, Any]
Place = tuple[str, str]  # source, document


@dataclass
class Followed:
    renamed: dict[str, str] = field(default_factory=dict)  # id of a document -> its new id
    deleted: list[str] = field(default_factory=list)  # row keys
    with_them: int = 0  # rows that hung on those
    restored: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)  # documents that are gone and that something written by hand still needs
    missing: list[Place] = field(default_factory=list)  # not there, and no commit says why
    stopped: dict[str, tuple[int, int]] = field(default_factory=dict)  # source -> (documents that are gone, documents it had)
    errors: list[str] = field(default_factory=list)


def _doc_sources(rows: Rows, pack: Pack, leave: Collection[str] = ()) -> list[Row]:
    def reads(kind: str) -> bool:
        return (spec.adapter if (spec := pack.evidence_kinds.get(kind)) else kind) == ADAPTER

    return [s for s in own_sources(rows.table("source")) if reads(str(s["kind"])) and s["name"] not in leave]


def _files(vcs: VersionControl, src: Source) -> tuple[set[str], bool]:
    """(the files of the source, whether the list is complete). A file that waits in the cloud is there."""
    files = vcs.list_files(src, vcs.head(src))
    closed = vcs.closed_folders(src)
    return {in_the_cloud(f) or f for f in files}, not closed


def _cited(item: Mapping[str, Any]) -> Place:
    return str(item["source"]), str(json.loads(str(item["locator_json"])).get(NAMES_FILE[ADAPTER]) or "")


def _documents(rows: Rows) -> dict[Place, Row]:
    """The rows of documents that the program made."""
    return {(at[1], at[2]): n for n in rows.table("node") if n["type"] == DOCUMENT and n["origin"] == "extract" and (at := place_of(str(n["id"])))}


def file_hashes(rows: Rows) -> dict[str, str]:
    """Id of a document -> the hash of the file that its row was drawn from."""
    ids = {format_row_key("node", (str(n["id"]),)): str(n["id"]) for n in _documents(rows).values()}
    return {ids[key]: str(json.loads(str(e["anchor_json"])).get(FILE_HASH) or "") for e in rows.table("evidence") if (key := str(e["row_key"])) in ids}


def document_report(before: Mapping[str, str], after: Mapping[str, str], followed: Followed) -> str:
    """What a run did to the documents, in one line; "" when nothing changed."""
    was = {followed.renamed.get(nid, nid): digest for nid, digest in before.items()}
    back = {key.removeprefix("node:") for key in followed.restored}
    counts = (
        (len(after.keys() - was.keys() - back), "new"), (sum(after[i] != was[i] for i in after.keys() & was.keys()), "changed"),
        (len(followed.renamed), "renamed"), (len(followed.deleted), f"deleted with {followed.with_them} row(s) that hung on them"),
        (len(followed.restored), "back again"), (len(followed.kept), "gone and kept, because a relation written by hand needs them"))
    said = [f"{count} {what}" for count, what in counts if count]
    return f"documents: {', '.join(said)}" if said else ""


def _held(rows: Rows) -> set[str]:
    """The nodes that a relation written by hand joins."""
    return {str(e[end]) for e in rows.table("edge") if e["origin"] != "extract" for end in ("src", "dst")}


@dataclass
class FolderGone:
    source: Row
    new: str = ""  # where it is now; "" = not clear, or this KB may not read there
    places: tuple[str, ...] = ()  # where its files went, the most first


def folders_moved(fs: WorkspaceFS, rows: Rows, pack: Pack, history: PathHistory, may_read: Callable[[str], bool], *, kb_dir: str) -> list[FolderGone]:
    """Sources of documents whose whole folder commits moved inside its repository. Clear: more than half of the documents went to one."""
    missing = [(raw, src) for raw in _doc_sources(rows, pack) if not fs.exists((src := resolve_source(raw, kb_dir, fs)).location)]
    if not missing:
        return []
    paths: dict[str, set[str]] = {}
    for chunk in rows.table("chunk"):
        source, path = _cited(chunk)
        paths.setdefault(source, set()).add(path)
    found = []
    for raw, src in missing:
        mine = paths.get(src.name, set())
        went = sorted(((count, folder) for folder, count in history.folders_went(src, sorted(mine)).items() if fs.exists(folder)), reverse=True)
        if went:
            count, folder = went[0]
            clear = count * 2 > len(mine) and may_read(folder)
            found.append(FolderGone(raw, folder if clear else "", tuple(place for _, place in went)))
    return found


@dataclass
class _Asked:
    """What git says of the documents that are stored."""

    done: Followed
    documents: dict[Place, Row]
    present: dict[str, set[str]]  # source -> its files
    gone: set[Place]
    moves: dict[Place, Place]


def _ask_git(
    fs: WorkspaceFS, rows: Rows, pack: Pack, vcs: VersionControl, history: PathHistory, *, kb_dir: str, leave: Collection[str], let_go: Collection[str],
) -> _Asked:
    done, documents = Followed(), _documents(rows)
    sources = _doc_sources(rows, pack, leave) if DOCUMENT in pack.node_types else []
    away = set(folders_away(fs, sources, kb_dir, rows.table)) if sources else set()
    present: dict[str, set[str]] = {}
    gone: set[Place] = set()
    moves: dict[Place, Place] = {}
    for raw in sources:
        name = str(raw["name"])
        if name in away:
            continue
        src = resolve_source(raw, kb_dir, fs)
        try:
            files, complete = _files(vcs, src)
            present[name] = files
            lost = {path for source, path in documents if source == name and path not in files}
            went = history.went(src, sorted(lost)) if lost and complete else {}
        except (OSError, RuntimeError, ValueError) as exc:
            done.errors.append(f"source {name!r}: {' '.join(str(exc).split())}")
            continue
        moves |= {(name, old): (name, new) for old, new in went.items() if new in files}
        left = {path for path, new in went.items() if new is None}
        done.missing += [(name, path) for path in sorted(lost) if path not in left and went.get(path) not in files]
        total = sum(source == name for source, _ in documents)
        if len(left) >= MANY and len(left) * 2 > total and name not in let_go:
            done.stopped[name] = (len(left), total)
            continue
        gone |= {(name, path) for path in left}
    return _Asked(done, documents, present, gone, {old: new for old, new in moves.items() if old[0] not in done.stopped})


def follow_documents(
    fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, check_rows: RowChecker, vcs: VersionControl, history: PathHistory, *,
    kb_dir: str, dump_dir: str, leave: Collection[str] = (), let_go: Collection[str] = (),
) -> Followed:
    """`let_go`: sources of which any share of the documents may go at once.

    Git is asked before the KB is locked; again under the lock when somebody wrote to the KB meanwhile."""

    def ask(rows: Rows) -> _Asked:
        return _ask_git(fs, rows, pack, vcs, history, kb_dir=kb_dir, leave=leave, let_go=let_go)

    with codec.look(dump_dir) as look:
        mark, asked = look.mark(), ask(look.everything())
    return _follow(fs, codec, clock, pack, check_rows, ask, asked, mark, kb_dir=kb_dir, dump_dir=dump_dir)


@locks_dumps
def _follow(
    fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, check_rows: RowChecker, ask: Callable[[Rows], _Asked], asked: _Asked, mark: str, *,
    kb_dir: str, dump_dir: str,
) -> Followed:
    """Writes what git said. `asked`: what it said of the state `mark`."""
    with codec.look(dump_dir, "source") as look:
        same = look.mark() == mark
    if not same:
        with codec.look(dump_dir) as look:
            asked = ask(look.everything())
    done, gone = asked.done, set(asked.gone)
    if asked.moves:
        gone |= _rename(fs, codec, asked.documents, asked.moves, done, kb_dir, dump_dir)
    _bring_back(codec, clock, pack, check_rows, asked.present, done, dump_dir)
    if gone:
        _delete(codec, clock, pack, asked.documents, gone, done, dump_dir)
    return done


def _rename(
    fs: WorkspaceFS, codec: DumpCodec, documents: Mapping[Place, Row], moves: Mapping[Place, Place], done: Followed, kb_dir: str, dump_dir: str,
) -> set[Place]:
    """Writes the new names; the documents whose name another row has already are given back: those go."""
    with codec.look(dump_dir) as look:
        rows, deletions, mark = look.everything(), look.deletions(), look.mark()
    held, reviewed = _held(rows), {str(r["row_key"]) for r in rows.table("review")}
    nodes, double, taken, back = {}, set(), set(), set()
    for old, new in sorted(moves.items()):
        was, now = str(documents[old]["id"]), new_id(DOCUMENT, *new)
        there = rows.get("node", (now,))
        key = format_row_key("node", (now,))
        free = there is None or there["origin"] == "extract" and there["confidence"] == "heuristic" and now not in held and key not in reviewed
        if not free or now in taken or deletions.status(key) != LIVE:
            back.add(old)
            continue
        taken.add(now)
        nodes[was] = now
        if there is not None:  # read before it was committed: the older row is the same document
            double.add(now)
    if not nodes:
        return back
    if double:
        with codec.change(dump_dir) as unit:  # alone, so that its number is free for the older row
            unit.become(_without(rows, double), of=mark)
            done.errors += [r.format() for r in unit.keep()]
        with codec.look(dump_dir) as look:
            rows, mark = look.everything(), look.mark()
    renamed, moved = take_along(rows, Renames(nodes=nodes))
    followed = {old: new for old, new in moves.items() if old not in back}
    evidence = []
    for item in renamed.table("evidence"):
        if (moved_to := followed.get(_cited(item))) is not None:
            item = {**item, "locator_json": canonical_json({**json.loads(str(item["locator_json"])), NAMES_FILE[ADAPTER]: moved_to[1]})}
        evidence.append(item)
    renamed.set_table("evidence", evidence)
    refused = write_renamed(fs, codec, kb_dir, dump_dir, renamed, nodes, moved, mark)
    done.errors += [r.format() for r in refused]
    done.renamed = nodes
    return back


def _without(rows: Rows, ids: Collection[str]) -> Rows:
    """`rows` without these nodes and what the program hung on them."""
    left = rows.copy()
    gone = {format_row_key("node", (i,)) for i in ids}
    for table, ends in (("node", ("id",)), ("edge", ("src", "dst")), ("chunk_node", ("node_id",)), ("node_concept", ("node_id",))):
        kept = []
        for row in rows.table(table):
            if any(row[end] in ids for end in ends):
                gone.add(row_key_for_row(table, row))
            else:
                kept.append(row)
        left.set_table(table, kept)
    left.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] not in gone])
    return left


def _bring_back(codec: DumpCodec, clock: Clock, pack: Pack, check_rows: RowChecker, present: Mapping[str, Collection[str]], done: Followed, dump_dir: str) -> None:
    """A document that this module deleted and that is there again gets its row back, with its reviews and its number."""
    with codec.look(dump_dir) as look:
        deletions = look.deletions()
    keys = []
    for key in deletions.entries:
        if not key.startswith("node:") or deletions.status(key) != DELETED:
            continue
        entries = [e for e in deletions.holding(key) if e.line["reason"] == GONE]
        cited = {_cited(item) for e in entries for item in e.content.rows.get("evidence", ()) if item["row_key"] == key}
        if cited and all(path in present.get(source, ()) for source, path in cited):
            keys.append(key)
    for key in sorted(keys):
        back = restore_rows(codec, dump_dir, pack, clock, [key], check_rows, apply=True)
        if back.ok:
            done.restored.append(key)
        else:
            done.errors.append(f"{key}: {back.error}")


def _delete(codec: DumpCodec, clock: Clock, pack: Pack, documents: Mapping[Place, Row], gone: Collection[Place], done: Followed, dump_dir: str) -> None:
    with codec.look(dump_dir) as look:
        rows = look.everything()
    held, evidence = _held(rows), evidence_by_key(rows)
    keys: list[str] = []
    for node in rows.table("node"):
        key, nid = row_key_for_row("node", node), str(node["id"])
        if node["type"] == DOCUMENT and node["origin"] == "extract":
            goes = (at := place_of(nid)) is not None and (at[1], at[2]) in gone
        else:  # a type of the pack that follows its original goes when all that it was read from is gone
            spec, cited = pack.node_types.get(node["type"]), evidence.get(key, [])
            goes = spec is not None and spec.original == FOLLOW and bool(cited) and all(_cited(item) in gone for item in cited)
        if goes:
            (done.kept if nid in held else keys).append(key)
    for some in ([k for k in keys if k.startswith(f"node:{DOCUMENT}.")], [k for k in keys if not k.startswith(f"node:{DOCUMENT}.")]):
        if not some:
            continue
        out = delete_rows(codec, dump_dir, pack, clock, some, reason=GONE, apply=True)
        if out.ok:
            done.deleted += some
            done.with_them += len(out.with_them) + sum(out.beside.values())
        else:
            done.kept += some
            done.errors.append(out.error)


# ---- the rows of the text --------------------------------------------------------------------------


def draw_documents(
    fs: WorkspaceFS, pack: Pack, vcs: VersionControl, rows: Rows, *, kb_dir: str,
    observe: Callable[[Source, str, str, Mapping[str, Row]], None] | None = None,
    listed: dict[str, set[str]] | None = None,
) -> tuple[Rows, int, int]:
    """(`rows` with a row for each document that has passages and with what the documents name, documents, relations).

    Every document of the KB is looked at, not only those of the sources that changed: what one names may be new
    in another source. A text that is not stored, for whatever reason, says nothing here.
    """
    keeps_documents = DOCUMENT in pack.node_types
    sources = _doc_sources(rows, pack) if keeps_documents or observe is not None else []
    if not sources:
        return rows, 0, 0
    away = set(folders_away(fs, sources, kb_dir, rows.table))
    chunks: dict[str, dict[str, Row]] = {}
    for chunk in rows.table("chunk"):
        chunks.setdefault(str(chunk["source"]), {})[str(chunk["chunk_id"])] = chunk
    nodes, evidence = {str(n["id"]): n for n in rows.table("node")}, evidence_by_key(rows)
    reviewed = {str(r["row_key"]) for r in rows.table("review")}
    drawn = 0
    texts: list[tuple[str, str, str, list[tuple[Block, Row]]]] = []
    places: dict[str, set[str]] = {}
    for raw in sources:
        name = str(raw["name"])
        stored = chunks.get(name, {}) if keeps_documents else {}
        if name in away or (not stored and observe is None):
            continue
        src = resolve_source(raw, kb_dir, fs)
        folder = src.location.replace("\\", "/")
        try:
            files = vcs.list_files(src, sha := vcs.head(src))
            if listed is not None and not vcs.closed_folders(src):
                listed[name] = {in_the_cloud(f) or f for f in files}
        except (OSError, RuntimeError, ValueError):
            continue
        if files == [folder.rpartition("/")[2]] and not fs.exists(fs.join_path(src.location, files[0])):
            folder = folder.rpartition("/")[0]
        with_text = {_cited(c)[1] for c in stored.values()}
        for path in files:
            inspect = observe is not None and path.lower().endswith((".md", ".markdown", ".mdown", ".mkd"))
            if not inspect and path not in with_text:
                continue
            try:
                text = vcs.show(src, sha, path)
                if inspect and observe is not None and len(text) <= MAX_DOC_BYTES and len(text.encode("utf-8")) <= MAX_DOC_BYTES:
                    observe(src, path, text, stored)
                if path not in with_text:
                    continue
                digest = vcs.blob_sha(src, sha, path)
            except (OSError, RuntimeError, ValueError):
                continue
            blocks = [b for b in blocks_of(name, path, text, titles_only=src.settings.get("mode") == TITLES_MODE) if b.chunk_id in stored]
            if not blocks:
                continue
            title = title_of(text)
            first = next((b for b in blocks if title and below(b.section, title)), None)
            label = title if first else path.rpartition("/")[2].rsplit(".", 1)[0]
            first = first or blocks[0]
            nid = new_id(DOCUMENT, name, path)
            if _draw_document(nid, label, first.text, str(raw["kind"]), stored[first.chunk_id], digest, nodes, evidence):
                drawn += 1
            places.setdefault(path_below(folder, path), set()).add(nid)
            texts.append((nid, f"{folder}/{path}".rpartition("/")[0], str(raw["kind"]), [(b, stored[b.chunk_id]) for b in blocks]))
    names = _names(nodes.values(), pack)
    edges = {row_key_for_row("edge", e): e for e in rows.table("edge")}
    said, before = 0, dict[str, list[str]]()
    for key, edge in edges.items():
        if key not in reviewed and is_mention("edge", edge) and len(evidence.get(key, [])) <= 1:
            before.setdefault(str(edge["src"]), []).append(key)
    for nid, folder, kind, chunked in texts:
        now: dict[str, tuple[Row, Row]] = {}
        for block, chunk in chunked:
            for other in _named(block, folder, places, names):
                row = {"src": nid, "rel": NAMES, "dst": other}
                if other != nid and other in nodes and pack.rels[NAMES].allows(DOCUMENT, nodes[other]["type"]):
                    now.setdefault(row_key_for_row("edge", row), (row, chunk))
        said += _draw_mentions(kind, now, before.get(nid, []), edges, evidence, reviewed)
    result = rows.copy()
    result.set_table("node", list(nodes.values()))
    result.set_table("edge", list(edges.values()))
    result.set_table("evidence", [item for items in evidence.values() for item in items])
    return result, drawn, said


def _item(key: str, kind: str, chunk: Row, digest: str = "", read: str = "") -> Row:
    anchor = json.loads(str(chunk["anchor_json"])) | ({ITEMS_READ: read} if read else {})
    return {"row_key": key, "seq": 1, "kind": kind, "source": chunk["source"], "locator_json": chunk["locator_json"],
            "anchor_json": canonical_json({**anchor, **({FILE_HASH: digest} if digest else {})})}


def _draw_document(
    nid: str, label: str, text: str, kind: str, chunk: Row, digest: str, nodes: dict[str, Row], evidence: dict[str, list[Row]],
) -> bool:
    key, stored = format_row_key("node", (nid,)), nodes.get(nid)
    if stored is not None and (stored["type"] != DOCUMENT or stored["origin"] != "extract"):
        return False
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), label)
    row = {"id": nid, "type": DOCUMENT, "label": label, "summary": line[:SUMMARY], "attrs_json": "{}", "origin": "extract"}
    read = next((json.loads(str(e["anchor_json"])).get(ITEMS_READ) for e in evidence.get(key, []) if int(e["seq"]) == 1), "")
    item, others = _item(key, kind, chunk, digest, str(read or "")), [e for e in evidence.get(key, []) if int(e["seq"]) != 1]
    same = stored is not None and all(stored[k] == v for k, v in row.items())
    if stored is not None and stored["confidence"] == "confirmed" and not same:
        return True  # what somebody confirmed is not rewritten: its evidence tells that the text changed
    nodes[nid] = {**(stored or {}), **row, "confidence": stored["confidence"] if same and stored else "heuristic"}
    evidence[key] = [item, *others]
    return True


def _names(nodes: Iterable[Row], pack: Pack) -> dict[str, dict[str, set[str]]]:
    """What a name in backticks and the key of a ticket mean. Every row of the KB counts: a name of two rows means none."""
    named: dict[str, set[str]] = {}
    tickets: dict[str, set[str]] = {}
    for node in nodes:
        if node["type"] == DOCUMENT:
            continue
        attrs, spec = attrs_of(node), pack.node_types.get(node["type"])
        for name in names_of(node, attrs):
            named.setdefault(name, set()).add(str(node["id"]) if spec and spec.part in NAMED_PARTS else "")
        if attrs.get("ticket_key") and attrs.get("unit_id"):
            tickets.setdefault(str(attrs["ticket_key"]).upper(), set()).add(str(node["id"]))
    return {"name": named, "ticket": tickets}


def _named(block: Block, folder: str, places: Mapping[str, set[str]], names: Mapping[str, Mapping[str, set[str]]]) -> Iterable[str]:
    for found, meant in (
            (linked_paths(block.links, folder), places), (ticket_keys(block.said), names["ticket"]), (quoted_names(block.spans), names["name"])):
        for name in found:
            if len(ids := meant.get(name, set())) == 1 and "" not in ids:
                yield next(iter(ids))


def _draw_mentions(
    kind: str, now: Mapping[str, tuple[Row, Row]], before: Iterable[str], edges: dict[str, Row], evidence: dict[str, list[Row]], reviewed: Collection[str],
) -> int:
    for key in before:
        if key not in now:
            del edges[key]
            evidence.pop(key, None)
    for key, (row, chunk) in now.items():
        stored = edges.get(key)
        if stored is not None and (key in reviewed or not is_mention("edge", stored)):
            continue
        edges[key] = {**(stored or {}), **row, "origin": "extract", "confidence": stored["confidence"] if stored else "heuristic"}
        evidence[key] = [_item(key, kind, chunk)]
    return len(now)
