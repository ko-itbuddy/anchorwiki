"""Turn files of lessons into rows. The file is the original: a row says where a lesson stands and what holds of it, and none of its words."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.ingest_uc import IngestOutcome
from gungye_wiki.application.lesson_doubles_uc import OF_A_FILE, OF_A_LINE, Beside, open_doubles
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.log_index_uc import CannotIndex, refuse_torn, with_blocks
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.chunking import RawChunk, chunk_lessons
from gungye_wiki.domain.lesson_doubles import Doubles, twins
from gungye_wiki.domain.lesson_files import LESSONS, Lesson, read_lessons
from gungye_wiki.domain.lesson_list import LessonList, ListedFiles, ListedLine
from gungye_wiki.domain.log_lines import LESSON, PERSON, TODO, WAITING, Drawn
from gungye_wiki.domain.model import TOOL_CHECKED, Change, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.not_seen import FOLDER_AWAY
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import looks_like
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.row_hash import compute_row_sha256, row_key_for_row
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS

CORRECTS = "corrects"
At = tuple[str, int, str]  # file, line, and what is said about it


@dataclass(frozen=True)
class FromFiles:
    """What one source gave. In its files stand `lessons`, and beside them `left_out` and `twice`: together all that begins like a lesson."""

    name: str
    files: int = 0
    lessons: int = 0
    overruled: int = 0
    new: int = 0
    changed: int = 0
    left_out: tuple[At, ...] = ()
    twice: tuple[At, ...] = ()  # the same sentence again, with the place of the one that counts
    not_read: tuple[tuple[str, str], ...] = ()  # file, "" for the whole source -> why; nothing of it was changed
    gone: tuple[str, ...] = ()  # rows whose lesson is in no file any more, though its file was read
    state: str = ""  # of its files before they were read; "" when one of them was not

    @property
    def in_force(self) -> int:
        return self.lessons - self.overruled


@dataclass(frozen=True)
class LessonsIndexed:
    sources: tuple[FromFiles, ...] = ()
    doubles: tuple[Beside, ...] = ()  # with a line of a day
    counted: Doubles = Doubles()
    kept: tuple[str, ...] = ()  # ties that no file says any more, but that were reviewed
    refused: tuple[str, ...] = ()
    for_hook: LessonList = LessonList()

    @property
    def whole(self) -> bool:
        return not (self.refused or any(one.left_out or one.not_read for one in self.sources))


@dataclass(frozen=True)
class _Placed:
    source: Mapping[str, Any]
    file: str
    lesson: Lesson
    passage: RawChunk
    anchor_json: str

    @property
    def node(self) -> str:
        return f"{OF_A_FILE}{self.source['name']}.{self.lesson.id}"

    @property
    def at(self) -> str:
        return f"{self.file}:{self.lesson.line}"


@dataclass
class _Read:
    """What stands in the files of one source, before anything is compared with the rows."""

    source: Mapping[str, Any]
    place: str
    project: str
    files: list[str] = field(default_factory=list)
    counted: dict[str, _Placed] = field(default_factory=dict)  # id -> the lesson that gets the row
    ids: set[str] = field(default_factory=set)  # of all that were read, also of those that get no row
    left_out: list[At] = field(default_factory=list)
    twice: list[At] = field(default_factory=list)
    not_read: dict[str, str] = field(default_factory=dict)
    state: str = ""


@locks_dumps
def index_lessons(
    fs: WorkspaceFS, codec: DumpCodec, pack: Pack, check_rows: RowChecker, vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter], *, kb_dir: str, dump_dir: str, gone: Collection[str] = (),
) -> LessonsIndexed:
    """Every lesson of the registered files becomes its row. The same files again change nothing.

    `gone`: rows whose line is in no day any more, so the hook is not told of them."""
    refuse_torn(fs, dump_dir)
    with codec.look(dump_dir, "source") as seen:
        sources = [s for s in own_sources(seen.find("source")) if s["kind"] == LESSONS and is_read(s)]
    if not sources:
        return LessonsIndexed()
    with codec.look(dump_dir) as seen:
        stored = seen.everything()
        cut, outcome = with_blocks(fs, pack, vcs_by_kind, evidence_adapters, stored, kb_dir, [str(s["name"]) for s in sources])
        reads = [_read(source, fs, vcs_by_kind[LESSONS], cut, outcome, kb_dir) for source in sources]
        deleted = seen.deletions().keys()
        updated, found = _indexed(cut, reads, pack, check_rows, deleted)
        updated, refusals = codec.screen(updated, stored)
        mark = seen.mark()
    with codec.change(dump_dir) as unit:
        unit.become(updated, of=mark)
        unit.keep()  # touches only the files whose content changed
    beside, counted = open_doubles(updated, {one.node: one.lesson for read in reads for one in read.counted.values()}, deleted, gone)
    return replace(found, refused=tuple(r.format() for r in refusals), doubles=beside, counted=counted, for_hook=_for_hook(updated, reads, gone))


def _read(source: Mapping[str, Any], fs: WorkspaceFS, vcs: VersionControl, cut: Rows, outcome: IngestOutcome, kb_dir: str) -> _Read:
    name = str(source["name"])
    src, project = resolve_source(dict(source), kb_dir, fs), str(json.loads(str(source["settings_json"] or "{}")).get("project") or "")
    read = _Read(source, src.location, project, not_read={file: why for (of, file), why in outcome.unread.items() if of == name})
    if name in outcome.away:
        read.not_read[""] = FOLDER_AWAY
        return read
    try:
        read.state = vcs.head(src)
        files = vcs.list_files(src, "")
    except OSError as exc:
        read.not_read = {"": str(exc)}
        return read
    personal = {(file, line): kind for of, file, line, kind in outcome.personal if of == name}
    passages = {str(c["chunk_id"]): c for c in cut.table("chunk") if c["source"] == name}
    placed: list[_Placed] = []
    for file in files:
        if file in read.not_read:
            continue
        there = read_lessons(vcs.show(src, "", file).encode("utf-8", "surrogateescape"), place=file, project=project)
        read.files.append(file)
        read.left_out += [(file, one.line, one.why) for one in there.unread]
        for lesson, passage in zip(there.lessons, chunk_lessons(name, file, there.lessons), strict=True):
            read.ids.add(lesson.id)
            if kept := passages.get(passage.chunk_id):
                placed.append(_Placed(source, file, lesson, passage, str(kept["anchor_json"])))
            else:
                kinds = [looks_like(personal[at]) for at in ((file, lesson.line), (file, lesson.line + 1)) if at in personal]
                read.left_out.append((file, lesson.line, ', '.join(kinds) or 'looks like a password or a key'))
    _one_each(read, placed)
    return read


def _one_each(read: _Read, placed: Iterable[_Placed]) -> None:
    """The newest of those with one id gets the row. Of two sentences with one id neither does: a tie would name the wrong one."""
    alike: dict[str, list[_Placed]] = {}
    for one in placed:
        alike.setdefault(one.lesson.id, []).append(one)
    for lesson_id, same in alike.items():
        if len({one.lesson.sentence for one in same}) > 1:
            read.left_out += [
                (one.file, one.lesson.line, f"another lesson has the same id {lesson_id}: {', '.join(x.at for x in same if x is not one)}")
                for one in same]
            continue
        newest = max(same, key=lambda one: one.lesson.day)
        read.counted[lesson_id] = newest
        read.twice += [(one.file, one.lesson.line, newest.at) for one in same if one is not newest]


def _draw(reads: Sequence[_Read]) -> list[Drawn]:
    """The rows that the files say."""
    by_id: dict[str, list[_Placed]] = {}
    for read in reads:
        for lesson_id, one in read.counted.items():
            by_id.setdefault(lesson_id, []).append(one)
    drawn: list[Drawn] = []

    def add(table: str, row: dict[str, Any], one: _Placed, sure: bool) -> None:
        row = {**row, "origin": "extract", "confidence": TOOL_CHECKED if sure else "heuristic"}
        drawn.append(Drawn(table, row, ({
            "row_key": row_key_for_row(table, row), "seq": 1, "kind": LESSONS, "source": str(one.source["name"]),
            "locator_json": canonical_json(one.passage.locator), "anchor_json": one.anchor_json},)))

    for one in (one for read in reads for one in read.counted.values()):
        lesson, corrected = one.lesson, []
        for other in lesson.overruled_by:
            found = by_id.get(other, [])
            newer = next((x for x in found if x.source is one.source), found[0] if found else None)
            corrected.append(newer.node if newer else other)
            if newer and newer.node != one.node:
                add("edge", {"src": newer.node, "rel": CORRECTS, "dst": one.node}, one, True)
        attrs = {
            "day": lesson.day, "learned_on": lesson.day, "line_id": lesson.id, "project": lesson.project, "files": ", ".join(lesson.files),
            "held_by": lesson.held_by, "by": PERSON if lesson.by_user else "", "corrected_by": ", ".join(corrected)}
        add("node", {
            "id": one.node, "type": LESSON, "label": f"lesson {lesson.id}", "summary": "",
            "attrs_json": canonical_json({key: value for key, value in attrs.items() if value or key == "project"})}, one, lesson.by_user)
    return drawn


def _indexed(rows: Rows, reads: Sequence[_Read], pack: Pack, check_rows: RowChecker, deleted: Collection[str]) -> tuple[Rows, LessonsIndexed]:
    """`deleted`: keys of rows that somebody took out of the wiki. Their lessons stand in the file still, and no index brings the rows back."""
    evidence: dict[str, list[dict[str, Any]]] = {}
    for proof in rows.table("evidence"):
        evidence.setdefault(str(proof["row_key"]), []).append(proof)
    known = {str(n["id"]): n for n in rows.table("node") if n["type"] == LESSON}
    wanted = [
        item for item in _draw(reads)
        if item.key not in deleted and not any(f"node:{item.row[end]}" in deleted for end in ("src", "dst") if end in item.row)]
    changes: list[Change] = []
    changed: set[str] = set()
    for item in wanted:
        old, before = rows.get(item.table, row_pk_tuple(item.table, item.row)), evidence.get(item.key, [])
        if old is not None and old["confidence"] in ("confirmed", item.row["confidence"]) and (
                compute_row_sha256(item.table, old, before) == compute_row_sha256(item.table, item.row, list(item.evidence))):
            continue  # it stands on another line by now, or was reviewed: both stay as they are stored
        changed.add(item.key)
        changes += [Change("upsert", item.table, item.row), *(Change("delete", "evidence", e) for e in before if e["seq"] != 1)]
        changes += [Change("upsert", "evidence", e) for e in item.evidence]
    unsaid, kept = _unsaid(rows, {item.key for item in wanted}, {one.node for read in reads for one in read.counted.values()})
    for row, key in unsaid:
        changes += [Change("delete", "evidence", e) for e in evidence.get(key, [])]
        changes.append(Change("delete", "edge", row))
    updated, result = apply_gateway_changes(rows, changes, pack, check_rows, by_tool=True)
    if not result.ok:
        raise CannotIndex(result.error)
    files_of = {
        key.removeprefix("node:"): {str(json.loads(e["locator_json"]).get("doc_id")) for e in items}
        for key, items in evidence.items() if key.startswith(f"node:{OF_A_FILE}")}
    return updated, LessonsIndexed(tuple(_told(read, known, changed, files_of) for read in reads), kept=tuple(kept))


def _for_hook(rows: Rows, reads: Sequence[_Read], gone: Collection[str]) -> LessonList:
    """What the rows know and no file says: which lessons are not shown, which lines of the days are lessons, and what is not done yet."""
    there = {str(node["id"]): node for node in rows.table("node") if node["type"] in (LESSON, TODO, WAITING)}
    wrong = {key.removeprefix("node:") for key in refuted_rows(rows)}
    files = []
    for read in reads:
        begins = f"{OF_A_FILE}{read.source['name']}."
        stored = {name.removeprefix(begins): name in wrong for name in there if name.startswith(begins)}
        hidden = {one for one, refuted in stored.items() if refuted} | (read.ids - stored.keys())
        files.append(ListedFiles(str(read.source["name"]), read.place, read.project, len(stored), tuple(sorted(hidden))))
    lines: list[ListedLine] = []
    left: dict[str, dict[str, int]] = {}
    held = {name: attrs_of(node) for name, node in there.items() if node["type"] == LESSON and name.startswith(OF_A_LINE)}
    lessons = {one.node: one.lesson for read in reads for one in read.counted.values()}
    overruled = {line for line, one in twins(held, lessons).items() if lessons[one].overruled_by}  # the file says it of the same lesson
    for name, node in sorted(there.items()):
        attrs, kind = attrs_of(node), str(node["type"])
        if name in wrong or name in gone or not name.startswith(OF_A_LINE):
            continue
        project = str(attrs.get("project") or "")
        if kind == LESSON and not attrs.get("corrected_by") and name not in overruled:
            lines.append(ListedLine(str(attrs["day"]), str(attrs["line_id"]), project))
        elif attrs.get("status") == "open":
            of = left.setdefault(project, {})
            of[kind] = of.get(kind, 0) + 1
    return LessonList(files=tuple(files), lines=tuple(lines), open=left)


def _unsaid(rows: Rows, wanted: set[str], here: set[str]) -> tuple[list[tuple[dict[str, Any], str]], list[str]]:
    """Ties that a lesson which is there does not say any more. They go; a reviewed one stays."""
    found = [
        (row, key) for row in rows.table("edge")
        if row["origin"] == "extract" and row["rel"] == CORRECTS and row["dst"] in here  # the lesson that is overruled says it
        and (key := row_key_for_row("edge", row)) not in wanted]
    reviewed = {str(r["row_key"]) for r in rows.table("review")}
    return [item for item in found if item[1] not in reviewed], sorted(key for _, key in found if key in reviewed)


def _told(read: _Read, known: Mapping[str, Any], changed: set[str], files_of: Mapping[str, set[str]]) -> FromFiles:
    nodes = [one.node for one in read.counted.values()]
    written = [node for node in nodes if f"node:{node}" in changed]
    begins = f"{OF_A_FILE}{read.source['name']}."
    gone = [] if "" in read.not_read else [
        node for node in known if node.startswith(begins) and node.removeprefix(begins) not in read.ids
        and not files_of.get(node, set()) & read.not_read.keys()]
    return FromFiles(
        name=str(read.source["name"]), files=len(read.files), lessons=len(nodes),
        overruled=sum(bool(one.lesson.overruled_by) for one in read.counted.values()),
        new=sum(node not in known for node in written), changed=sum(node in known for node in written),
        left_out=tuple(sorted(read.left_out)), twice=tuple(sorted(read.twice)), not_read=tuple(sorted(read.not_read.items())),
        gone=tuple(sorted(gone)), state="" if read.not_read else read.state)
