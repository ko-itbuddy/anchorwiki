"""The codec of a wiki as a command has it, with the clock and the pack of the tests."""

from __future__ import annotations

import json
import shutil
import tempfile
import tomllib
from collections import defaultdict
from collections.abc import Collection, Mapping
from contextlib import AbstractContextManager
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.codec.on_disk import files_in
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec, _encoded, state_in
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.row_ids import RowIds
from gungye_wiki.adapters.store import living_codec
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.store.import_files import FileImport
from gungye_wiki.domain import tsid
from gungye_wiki.domain.disclosure import Guard
from gungye_wiki.domain.model import DEFAULT_FORMAT, DUMP_FORMATS, TABLE_ORDER, TABLE_SPECS, DumpState, Rows, local_columns
from gungye_wiki.domain.pack_schema import EvidenceKindSpec, FieldSpec, NodeTypeSpec, Pack, RelSpec
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.row_uids import COLUMN as UID, key_of
from gungye_wiki.ports.protocols import Attach, Clock
from gungye_wiki.ports.rows import Change, Key, Look, Why
from tests.rows_contract import CLOCK, PACK, ROOT

WITH_TEXT = "sqldump-4"
_FIELD_TYPES = {str: "text", bool: "bool", int: "int", float: "float"}
_OF_THE_FILES = ("name", "tables", "dump_format", "attaches", "screen", "settled", "parse_table")  # asked without a folder


def format_of(dump_dir: str) -> str:
    """The format that the kb.toml beside this folder names, where this program writes it."""
    settings = Path(dump_dir).parent / "kb.toml"
    named = tomllib.loads(settings.read_text(encoding="utf-8")).get("codec") if dump_dir and settings.is_file() else None
    return named if named in DUMP_FORMATS else DEFAULT_FORMAT


def rows_here(kb: Path, sources: str = "skip") -> Rows:
    """The rows with the texts of the passages, as a command on this computer sees them that opens no original. A wiki with
    `cache = "null"` has no text then: there "read" gives them, as to a question."""
    from scripts._wiring import load_kb_context

    ctx = load_kb_context(str(kb), sources=sources)
    return read_rows(ctx.codec, str(ctx.dump_dir))


def passages_here(kb: Path) -> str:
    return "\n".join(sorted(str(row) for row in rows_here(kb).table("chunk")))


@lru_cache(maxsize=None)
def _example_rows(name: str) -> Rows:
    from gungye_wiki.application.sources import resolve_source
    from gungye_wiki.domain.model import Anchor, Locator
    from scripts._wiring import make_evidence_adapters

    kb = ROOT / "examples" / name / "kb"
    rows, adapters = said_by_files(str(kb / "dumps")).rows, make_evidence_adapters(kb)
    sources = {s["name"]: resolve_source(s, str(kb), LocalFS(ROOT)) for s in rows.table("source")}

    def text(row: dict[str, Any]) -> str:
        source = sources[row["source"]]
        place, anchor = Locator(source.kind, json.loads(row["locator_json"])), Anchor(source.kind, json.loads(row["anchor_json"]))
        said: str = adapters[source.kind].read(source, place, anchor)
        return said

    rows.set_table("chunk", [{**row, "text": text(row)} for row in rows.table("chunk")])
    return rows


def example_rows(name: str) -> Rows:
    """The rows of an example, with the texts of its passages read from the originals beside it."""
    return _example_rows(name).copy()


def example_with_texts(name: str, into: Path) -> Path:
    """A copy of an example whose files hold the texts of its passages (`WITH_TEXT`). Returns the folder of its wiki."""
    shutil.copytree(ROOT / "examples" / name, into, ignore=shutil.ignore_patterns(".state", "kb.db*", "dumps"))
    of_the_format_before(into / "kb")
    with tempfile.TemporaryDirectory() as apart:  # what a write leaves beside the files is no part of the copy
        dumps = Path(apart) / "wiki" / "kb" / "dumps"
        WikiCodec(dump_format=WITH_TEXT).write(str(dumps), example_rows(name))
        shutil.copytree(dumps, into / "kb" / "dumps")
    return into / "kb"


def of_the_format_before(kb: Path) -> None:
    """The settings of this wiki name the format whose files hold the text of passages. Its files must hold none yet."""
    settings = kb / "kb.toml"
    lines = settings.read_text(encoding="utf-8").split("\n")
    assert any(line.startswith("codec =") for line in lines), f"{settings} names no format"
    settings.write_text("\n".join(f'codec = "{WITH_TEXT}"' if line.startswith("codec =") else line for line in lines), encoding="utf-8")


def said_by_files(dump_dir: str, dump_format: str | None = None) -> DumpState:
    """What the parser of the SQL files reads there, with no database in between."""
    folder, form = Path(dump_dir), dump_format or format_of(dump_dir)
    return state_in(folder, {name: path.read_bytes() for name, path in files_in(folder).items()}, DUMP_FORMATS[form], form)


def without_texts(rows: Rows) -> Rows:
    """The rows as files say them that hold no text."""
    bare = rows.copy()
    bare.set_table("chunk", [{**c, "text": None} for c in rows.table("chunk")])
    return bare


def read_rows(codec: Any, dump_dir: str) -> Rows:
    """All rows, as a command sees them that has this codec."""
    with codec.look(dump_dir) as unit:
        rows: Rows = unit.everything()
        return rows


def whole_state(codec: Any, dump_dir: str) -> DumpState:
    with codec.look(dump_dir) as unit:
        state: DumpState = unit.whole()
        return state


def write_rows(codec: Any, dump_dir: str, rows: Rows, by_hand: Collection[tuple[str, Key]] = (), **why: Any) -> tuple[Refusal, ...]:
    """These rows and no others, through the one way of the commands."""
    if isinstance(codec, WikiCodec):
        codec = codec.that_takes(dump_dir, rows)
    with codec.change(dump_dir) as unit:
        unit.become(rows, of=unit.mark())
        refused: tuple[Refusal, ...] = unit.keep(Why(by_hand=by_hand, **why))
        return refused


def read_dump_files(files: Mapping[str, bytes], dump_format: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """Parses `name -> bytes` (with or without `.sql`) into logical row dicts per table via the format's codec."""
    from gungye_wiki.adapters.codec import sqldump, sqldump6

    named = {name.removesuffix(".sql"): data for name, data in files.items() if name.endswith(".sql") or "." not in name}
    use_v6 = dump_format == "sqldump-6" or (dump_format is None and sqldump6.has_sqldump6_files(named))
    if use_v6:
        parsed, _ = sqldump6.parse_files(named, strict=True, uids={})
    else:
        form = dump_format or DEFAULT_FORMAT
        parsed, _ = sqldump._parse_files(named, DUMP_FORMATS[form], strict=True, uids={}, dump_format=form)
    out: dict[str, list[dict[str, Any]]] = {}
    for table, rows in parsed.items():
        if table == "deleted_row":
            out[table] = [dict(row) for row in rows]
        else:
            out[table] = [{k: v for k, v in row.items() if k != UID} for row in rows]
    return out


def plant_rows(dump_dir: str, rows: Rows) -> None:
    """The files say these rows then, whatever rule they break, as after a merge or an edit by hand. No command writes such rows."""
    from gungye_wiki.adapters.codec import sqldump6

    folder, state = Path(dump_dir), said_by_files(dump_dir)
    new, form = RowIds(SystemClock(), state.uids.values()), format_of(dump_dir)
    if form == "sqldump-6":
        rows_by_table: dict[str, list[dict[str, Any]]] = {}
        uids_by_table: dict[str, list[str]] = {}
        for table in TABLE_ORDER:
            items = list(rows.table(table))
            rows_by_table[table] = items
            uids_by_table[table] = [tsid.to_text(state.uids.get(key_of(table, row)) or new.new()) for row in items]
        emitted = sqldump6.encode_tables(rows_by_table, uids_by_table, deleted_lines=None)
        for name, data in emitted.items():
            (folder / f"{name}.sql").write_bytes(data)
        for path in list(folder.glob("*.sql")):
            stem = path.stem
            if stem not in emitted and (sqldump6.is_node_subtype(stem) or sqldump6.is_edge_subtype(stem) or (stem in sqldump6.DETAIL_TABLES and not stem.startswith("deleted_row_"))):
                path.unlink()
        return
    for table in TABLE_ORDER:
        lines = [{**row, UID: tsid.to_text(state.uids.get(key_of(table, row)) or new.new())} for row in rows.table(table)]
        if lines or (folder / f"{table}.sql").exists():
            columns = (*(c for c in TABLE_SPECS[table][0] if c not in local_columns(form, table)), UID)
            (folder / f"{table}.sql").write_text("".join(f"{line}\n" for line in _encoded(table, columns, lines)), encoding="utf-8", newline="\n")


def pack_that_takes(rows: Rows, pack: Pack = PACK) -> Pack:
    """`pack`, and every type, field, relation and kind of evidence that these rows have: for a test that is not about the rules of a pack,
    or whose rows a later pack does not know."""
    fields: dict[str, dict[str, FieldSpec]] = defaultdict(dict)
    for row in rows.table("node"):
        fields[row["type"]] |= {name: FieldSpec(name, _FIELD_TYPES.get(type(value), "text"), False) for name, value in json.loads(row["attrs_json"]).items()}
    kinds = {row["kind"]: pack.evidence_kinds.get(row["kind"], EvidenceKindSpec(row["kind"], row["kind"]))
             for table in ("evidence", "source") for row in rows.table(table)}
    types = pack.node_types | {t: NodeTypeSpec(t, t) for t in fields if t not in pack.node_types}
    return replace(
        pack,
        node_types={t: replace(spec, fields={n: replace(f, required=False) for n, f in spec.fields.items()} | {
            n: f for n, f in fields.get(t, {}).items() if n not in spec.fields}) for t, spec in types.items()},
        rels=pack.rels | {rel: RelSpec(rel, rel, tuple(types), tuple(types)) for rel in {row["rel"] for row in rows.table("edge")}},
        concept_rels=(*pack.concept_rels, *{row["rel"] for row in rows.table("concept_rel")} - set(pack.concept_rels)),
        evidence_kinds=pack.evidence_kinds | {kind: replace(spec, node_types=()) for kind, spec in kinds.items()},
    )


class LivingCodec:
    """`cache`: the folder of the database, by default one beside each knowledge base. `dump_format`: by default the one of the kb.toml."""

    document_cache = None
    document_pack: Pack | None = None
    restore_documents = None

    def __init__(self, cache: Path | None = None, clock: Clock = CLOCK, pack: Pack = PACK, dump_format: str | None = None) -> None:
        self._cache, self._clock, self._pack, self._format = cache, clock, pack, dump_format

    def _files(self, first: RowsFirst | None = None, dump_dir: str = "") -> SqlDumpCodec:
        return SqlDumpCodec(self._format or format_of(dump_dir), clock=self._clock, first=first)

    def _of(self, dump_dir: str) -> living_codec.LivingCodec:
        base = Path(dump_dir)
        folder = self._cache or base.parents[1] / "cache" / base.parent.name
        first = RowsFirst(lambda: folder, self._pack)
        return living_codec.LivingCodec(self._files(first, dump_dir), first, self._clock)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):  # `copy` asks for these before there is a clock
            raise AttributeError(name)
        if name in _OF_THE_FILES:
            return getattr(self._files(), name)
        if not (hasattr(living_codec.LivingCodec, name) or hasattr(SqlDumpCodec, name)):
            raise AttributeError(name)
        return lambda dump_dir, *given, **named: getattr(self._of(dump_dir), name)(dump_dir, *given, **named)

    def indexed_local_documents(self, rows: Rows) -> set[str]:
        return set()

    def keep_texts(self, dump_dir: str, texts: Mapping[str, str], tried: Collection[Any] = ()) -> int:
        return self._of(dump_dir).keep_texts(dump_dir, texts, tried)

    def look(self, dump_dir: str, *tables: str) -> AbstractContextManager[Look]:
        return self._of(dump_dir).look(dump_dir, *tables)

    def change(self, dump_dir: str) -> AbstractContextManager[Change]:
        return self._of(dump_dir).change(dump_dir)

    def locked(self, dump_dir: str) -> AbstractContextManager[bool]:
        return self._files(dump_dir=dump_dir).locked(dump_dir)

    def read(self, dump_dir: str) -> Rows:
        return read_rows(self, dump_dir)

    def load(self, dump_dir: str) -> DumpState:
        return whole_state(self, dump_dir)

    def write(self, dump_dir: str, rows: Rows, by_hand: Collection[tuple[str, Key]] = (), **why: Any) -> tuple[Refusal, ...]:
        return write_rows(self, dump_dir, rows, by_hand, **why)

    def way(self, dump_dir: str) -> FileImport:
        codec = self._of(dump_dir)
        return codec.way(codec._first.databases()[0], dump_dir)


@lru_cache(maxsize=None)
def _pack_in(kb_dir: Path, settings: bytes) -> Pack:
    from scripts._wiring import open_packs, resolve_packs

    return open_packs(TomlPackLoader(), resolve_packs(LocalFS(ROOT).read_kb_config(str(kb_dir)), kb_dir))


class WikiCodec(LivingCodec):
    """The same without a file for the database, with the time of now and the pack that the wiki names. `pack` goes before that one. Without
    it a write of whole rows takes whatever a pack could allow (`pack_that_takes`): the rules that no pack can lift stay."""

    def __init__(self, clock: Clock | None = None, guard: Guard | None = None, attach: Attach | None = None, pack: Pack | None = None,
                 dump_format: str | None = None) -> None:
        super().__init__(clock=clock or SystemClock(), dump_format=dump_format)
        self._guard, self._attach, self._given = guard, attach, pack
        self._made: dict[tuple[str, int, str], living_codec.LivingCodec] = {}

    def _files(self, first: RowsFirst | None = None, dump_dir: str = "") -> SqlDumpCodec:
        return SqlDumpCodec(self._format or format_of(dump_dir), self._guard, self._clock, first, self._attach)

    def _named(self, dump_dir: str) -> Pack:
        settings = Path(dump_dir).parent / "kb.toml"
        return self._given or (_pack_in(settings.parent, settings.read_bytes()) if settings.is_file() else PACK)

    def _of(self, dump_dir: str) -> living_codec.LivingCodec:
        pack = self._named(dump_dir)
        if (key := (str(dump_dir), id(pack), self._format or format_of(dump_dir))) not in self._made:
            first = RowsFirst(lambda: None, pack)
            self._made[key] = living_codec.LivingCodec(self._files(first, dump_dir), first, self._clock)
        return self._made[key]

    def that_takes(self, dump_dir: str, rows: Rows) -> WikiCodec:
        return self if self._given else WikiCodec(self._clock, self._guard, self._attach, pack_that_takes(rows, self._named(dump_dir)), self._format)
