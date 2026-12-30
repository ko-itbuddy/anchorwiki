"""Read the table definitions and the table use of the sources registered in a KB, then store them.

A source holds definitions when its settings say so: `{"ddl": {"group": "...", "schema": "...",
"paths": ["..."], "dialect": "mysql"|"postgres"}}`, all optional. Without such a source only the code is read that
names its tables itself, a class or a model of Mongoose; without such code nothing changes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from kagkit.application.db_schema_uc import DdlSource, read_db_schema
from kagkit.application.db_write_uc import (
    DB_RELS, DB_TYPES, GAP_KINDS, DbFacts, DbOutcome, DdlGap, Definitions, ReadSource, stored_counts, write_db,
)
from kagkit.application.fetch_uc import all_rows
from kagkit.application.gateway import apply_gateway_changes
from kagkit.application.index_uc import INDEX, STALE, USE_KIND, mixed_up
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.column_types import as_far_as_known
from kagkit.domain.code_files import language_without_reader
from kagkit.domain.code_map import is_test_file
from kagkit.domain.db_schema import MYSQL, POSTGRES, Column, Gap, Place, Statement, Table, TableKey, TableName
from kagkit.domain.model import Change, Locator, Rows, Source, canonical_json
from kagkit.domain.node_id import new_id
from kagkit.domain.pack_schema import Pack
from kagkit.domain.refuted import without_refuted
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.table_access import (
    MONGO_BASE, DELETE, READ, VALUE_UNREAD, AccessGap, CodeTable, NamedAt, NamedTable, OwnTables, Spot, SqlAt,
    TableLink, Target, join, own_tables,
)
from kagkit.domain.value_use import RULES, SETS_VALUE, USES_VALUE, ColumnOf, NotNamed, ValueLink, value_links
from kagkit.domain.writer_rules import CALLER_UNKNOWN, GAP, attrs_of
from kagkit.ports.ddl import DdlReader
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS
from kagkit.ports.route_map import SourceTree
from kagkit.ports.table_access import TableReader

DDL_KIND = "ddl"  # coverage and input name in the index of a source
_BASE = "db:"  # start of a binding's base when it names a database connection
_NOT_READ = ("too_large", "not_utf8", "symlink")
# Reasons that leave no table out: the statement was read, only a relation or the order is unsure.
_HARMLESS = frozenset({"reference-unresolved", "order-ambiguous", "routine-dynamic"})
Pinned = Mapping[str, tuple[Source, str]]


@dataclass(frozen=True)
class DdlSetting:
    group: str
    schema: str
    paths: tuple[str, ...]
    dialect: str = ""
    shared: bool = False


@dataclass
class DbRun:
    written: DbOutcome
    configured: bool = True  # some source holds definitions, or its rows are still stored
    unchanged: bool = False
    failed: dict[str, str] = field(default_factory=dict)
    low: dict[str, int] = field(default_factory=dict)  # source -> sites in the text, none of them read


class NamingFiles:
    """Files that can name their own tables or collections."""

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".java"):
            return "java"
        if rel_path.endswith(".xml") and rel_path.rsplit("/", 1)[-1] != "pom.xml":
            return "mapper-config"
        if rel_path.endswith((".d.ts", ".min.js")):
            return None
        return "typescript" if rel_path.endswith((".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")) else None


class SqlFiles:
    """What the definition reader wants from a source."""

    def language(self, rel_path: str) -> str | None:
        """SQL, ORM definitions and PHP migrations."""
        if rel_path.endswith(".php") and "migrations" in rel_path.split("/")[:-1]:
            return "migration"
        name = rel_path.rsplit("/", 1)[-1]
        if name.endswith((".prisma", ".ts")) and not name.endswith(".d.ts"):
            return "orm-definition"
        if name.startswith(".snapshot-") and name.endswith(".json"):
            return "orm-snapshot"
        return "sql" if rel_path.lower().endswith(".sql") else None


def ddl_setting(src: Source) -> DdlSetting | None:
    raw = src.settings.get("ddl")
    if raw is None:
        return None
    ok = isinstance(raw, dict) and not set(raw) - {"group", "schema", "paths", "dialect"}
    ok = ok and all(isinstance(raw.get(k, ""), str) and "/" not in raw.get(k, "") for k in ("group", "schema"))
    ok = ok and raw.get("dialect", MYSQL) in (MYSQL, POSTGRES)
    paths = raw.get("paths", []) if ok else None
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise ValueError(f"source {src.name!r}: settings 'ddl' takes the texts 'group' and 'schema', a list 'paths' and a 'dialect' ({MYSQL} or {POSTGRES})")
    return DdlSetting(
        raw.get("group") or src.name, raw.get("schema", ""), tuple(p.strip("/") for p in paths),
        raw.get("dialect", ""), bool(raw.get("group")),
    )


def code_sources(rows: Rows, pack: Pack, fs: WorkspaceFS, kb_dir: str) -> dict[str, Source]:
    return {
        str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(rows.table("source"))
        if (kind := pack.evidence_kinds.get(raw["kind"])) is not None and kind.adapter == "code"
    }


def _bindings(rows: Rows) -> dict[str, dict[str, tuple[str, str, bool]]]:
    """client -> base -> (source of the definitions, schema, reviewed)."""
    found: dict[str, dict[str, tuple[str, str, bool]]] = {}
    for node in without_refuted(rows).table("node"):
        if node["type"] == "binding" and str((attrs := attrs_of(node))["base"]).startswith(_BASE):
            target = (str(attrs["server"]), str(attrs.get("schema") or ""), node["confidence"] == "confirmed")
            found.setdefault(str(attrs["client"]), {})[str(attrs["base"])] = target
    return found


def _digest(*parts: object) -> str:
    return hashlib.sha256(canonical_json(parts).encode("utf-8")).hexdigest()[:12]


def _is_read(rows: Rows, source: str, tree: str, inputs: Mapping[str, str], nested: bool) -> bool:
    """These kinds were read from exactly this content, with the same tools and settings."""
    row = rows.get("node", (new_id(INDEX, source, ""),))
    old = attrs_of(row) if row else {}
    known = dict(p.split("=", 1) for p in old.get("inputs", "").split())
    cover = dict(p.split("=", 1) for p in old.get("coverage", "").split())
    if nested and mixed_up(old, inputs):
        return False
    return old.get("tree") == tree and inputs.items() <= known.items() and all(cover.get(k) not in (None, STALE) for k in inputs)


def _has_rows(rows: Rows) -> bool:
    return any(
        n["origin"] == "extract" and (n["type"] in DB_TYPES or n["type"] == GAP and attrs_of(n)["kind"] in GAP_KINDS)
        for n in rows.table("node")
    ) or any(e["rel"] in DB_RELS and e["origin"] == "extract" for e in rows.table("edge"))


def _ddl_gap(gap: Gap) -> DdlGap:
    raw = " ".join(p for p in (gap.reason, gap.kind, gap.detail) if p)
    return DdlGap(gap.place.source, gap.place.file, gap.place.line, gap.place.line_end, "ddl-unsupported", raw)


def _pin(registered: Mapping[str, Source], leave: Mapping[str, str], vcs: VersionControl) -> tuple[Pinned, dict[str, str], dict[str, str]]:
    """The latest commit of each source and the tree there; and why the others are not opened."""
    pinned: dict[str, tuple[Source, str]] = {}
    trees: dict[str, str] = {}
    failed: dict[str, str] = {}
    for name, src in sorted(registered.items()):
        if name in leave:
            failed[name] = leave[name]
            continue
        try:
            sha = vcs.head(src)
            trees[name] = vcs.blob_sha(src, sha, "")
            pinned[name] = (src, sha)
        except (RuntimeError, OSError) as exc:
            failed[name] = f"cannot read its latest commit ({exc})"
    return pinned, trees, failed


@dataclass
class _Use:
    """What the code of one source does with tables, gathered from every reader."""

    links: list[TableLink] = field(default_factory=list)
    gaps: list[AccessGap] = field(default_factory=list)
    code_tables: list[CodeTable] = field(default_factory=list)
    values: list[ValueLink] = field(default_factory=list)
    not_named: NotNamed = field(default_factory=dict)
    analyzers: dict[str, str] = field(default_factory=dict)
    unread: set[str] = field(default_factory=set)  # files not read
    partly: list[bool] = field(default_factory=list)  # for each reader that had files: something was missed
    sites: int = 0  # sites in the text where nothing was read
    other_code: bool = False  # code in a language without a reader


class _Values:
    """What the statements of the code do with the columns that somebody follows. Only a statement on a table of such a column is asked."""

    def __init__(self, tables: Sequence[Table], followed: Sequence[str]) -> None:
        self.sqlite = False  # whether the code that is read names SQLite
        self.tables, self.followed = {t.key: t for t in tables}, frozenset(followed)
        self.watched = {t.key for t in tables if self.followed & {t.column_id(c.name) for c in t.columns}}

    def of(self, statements: Sequence[SqlAt], links: Sequence[TableLink], shown: Sequence[CodeTable]) -> tuple[list[ValueLink], list[AccessGap], NotNamed]:
        """What was read, an open place for each use of such a table that shows no SQL text or one that is not settled, and for each
        statement on such a table the followed columns that it proved not to set."""
        in_code = {t.ref: t for t in shown}
        watched = self.watched | {ref for ref, t in in_code.items() if any(_column_id(ref, name) in self.followed for name in t.columns)}
        if not watched:
            return [], [], {}
        at: dict[tuple[Spot, str], dict[TableName, TableLink]] = {}
        for link in links:
            if link.access.named is None:
                at.setdefault((link.access.spot, link.access.base), {})[link.access.table] = link
        found: list[ValueLink] = []
        read: set[tuple[Spot, str]] = set()
        unsettled: set[tuple[Spot, str]] = set()
        silent: dict[tuple[Spot, TableKey], frozenset[str]] = {}
        for one in statements:
            named = at.get((one.spot, one.base), {})
            if any(link.table in watched for link in named.values()):
                steps, settled = self._asked(one, named, in_code)
                found += steps
                (read if settled else unsettled).add((one.spot, one.base))
                sets = {step.column for step in steps if step.rel == SETS_VALUE}
                for table in {link.table for link in named.values()} & watched:
                    left = {_column_id(table, name) for name in self._followed_of(table, in_code)} - sets if settled else set()
                    silent[one.spot, table] = silent.get((one.spot, table), frozenset()) | left
        read -= unsettled  # two statements on one line
        gaps = [self._unread(link, column) for link in links
                if link.table in watched and (link.access.named is not None or (link.access.spot, link.access.base) not in read)
                for column in self._followed_of(link.table, in_code)]
        return found, list(dict.fromkeys(gaps)), silent

    def _followed_of(self, table: TableKey, in_code: Mapping[TableKey, CodeTable]) -> list[str]:
        defined = self.tables.get(table)
        names = [c.name for c in defined.columns] if defined is not None else list(in_code[table].columns) if table in in_code else []
        return [name for name in names if _column_id(table, name) in self.followed]

    @staticmethod
    def _unread(link: TableLink, column: str) -> AccessGap:
        rel = USES_VALUE if link.access.rel in (READ, DELETE) else SETS_VALUE
        return AccessGap(link.access.spot, VALUE_UNREAD, rel, f"{link.table[2]}.{column}", candidates=((*link.table, column),))

    def _asked(self, one: SqlAt, named: Mapping[TableName, TableLink], in_code: Mapping[TableKey, CodeTable]) -> tuple[list[ValueLink], bool]:
        columns: dict[TableName, Sequence[Column]] = {}
        dialects = set()
        for name, link in named.items():
            if (table := self.tables.get(link.table)) is not None:
                columns[name] = as_far_as_known(table, self.sqlite)
                dialects.add(table.dialect)
            elif (shown := in_code.get(link.table)) is not None:  # only the names are known, not whether one takes NULL
                columns[name] = [Column(c, "", Place(at.file, at.line, at.line_end), nullable=None) for c, at in shown.columns.items()]

        def id_of(column: ColumnOf) -> str:
            return _column_id(named[column.table].table, column.column) if column.table in named else ""

        said = one.values(columns, dialects.pop() if len(dialects) == 1 else "")
        names = {name: {c.name for c in those} for name, those in columns.items()}
        strange = any(step.target is not None and step.target.column not in names.get(step.target.table, ()) for step in said.steps)  # it may be a followed one in other letters
        return value_links(said, id_of, self.followed, one.spot, all(link.exact for link in named.values())), not said.unsure and not strange


def _column_id(table: TableKey, column: str) -> str:
    group, schema, name = table
    return new_id("column", group, f"{schema}/{name}", column)


def _supplements(
    source: str, named: Sequence[NamedTable], own: OwnTables, targets: Mapping[str, Target], tables: Mapping[TableKey, Table],
) -> list[CodeTable]:
    """Use a resolved table's id for extra columns, retaining the source of each field."""
    found: dict[TableKey, CodeTable] = {}
    for item in named:
        if item.base == MONGO_BASE:
            continue
        ref = own.refs.get(item.table)
        if target := targets.get(item.base):
            schema = item.table.schema or target.schema
            name = item.table.name
            if target.folds and item.table.folds:
                schema, name = schema.lower(), name.lower()
            matches = [k for k in tables if k[0] in target.groups and k[2] == name and (not schema or schema == k[1])]
            ref = matches[0] if len(matches) == 1 else None
        if ref is None or ref not in tables:
            continue
        known = {c.name.casefold() for c in tables[ref].columns}
        if ref in found:
            known.update(c.casefold() for c in found[ref].columns)
        for column, line, end in (*item.columns, *getattr(item, "fields", ())):
            if column.casefold() not in known:
                known.add(column.casefold())
                found.setdefault(ref, CodeTable(source, ref)).columns[column] = NamedAt(item.at.file, line, end)
    return list(found.values())


def _read_use(
    name: str, tree: SourceTree, readers: tuple[TableReader, ...], targets: Mapping[str, Target],
    own_target: Target, values: _Values, available: set[str], shared: bool,
) -> _Use:
    used = _Use()
    broken: set[tuple[str, int, int]] = set()
    unread_code: set[str] = set()
    tables = [k for k in values.tables if k[0] in available]
    group = own_target.groups[0] if shared and own_target.groups else ""
    for reader in readers:
        loaded = tree.load(name, "", (reader,))
        use = reader.read(loaded.files)
        # A binding says where the tables of the statements are; collections are in no bound database.
        local = [n for n in use.named if n.base not in targets or n.base == MONGO_BASE]
        own = own_tables(name, local, tables, group=group, default_schema=own_target.schema)
        used.code_tables += own.shown.values()
        used.code_tables += _supplements(name, use.named, own, targets, values.tables)
        made, missed = join(use, targets, tables, own, fallback=own_target if group else None)
        made = [replace(link, exact=False) if getattr(link.access, "heuristic", False) else link for link in made]
        choices = {(u.spot, u.raw): getattr(u, "candidates", ()) for u in use.unsure}
        for i, gap in enumerate(missed):
            if candidates := choices.get((gap.spot, gap.raw)):
                missed[i] = replace(gap, candidates=tuple(sorted(k for k in tables if k[2] in candidates)))
        used.links += made
        values.sqlite = any("sqlite" in text.lower() for text in loaded.files.values())
        said, unread, silent = values.of(use.statements, made, list(own.shown.values()))
        used.values += said
        used.not_named |= silent
        used.gaps += [*missed, *unread, *_started_by_nobody_known(made)]
        used.analyzers[reader.name] = reader.version if use.files else ""
        used.other_code |= any(language_without_reader(u.file) for u in loaded.unread)
        lost_files = {u.file for u in loaded.unread if u.reason in _NOT_READ} | set(use.unread)
        used.unread |= lost_files
        unread_code |= lost_files
        if not made and not missed:
            used.sites += reader.count_sites(loaded.files)
        if use.files:
            used.partly.append(bool(lost_files or use.unsure or use.broken))
        broken.update(use.broken)
    used.gaps += [
        AccessGap(Spot(f, "", "function", (1, 1), start, end), "parse-error", READ, "statement not read")
        for f, start, end in sorted(broken)
    ]
    used.gaps += [AccessGap(Spot(f, "", "function", (1, 1), 1, 1), "parse-error", READ, "file not read") for f in sorted(unread_code)]
    used.gaps = _one_binding_gap(used.gaps)
    return used


def _connection_targets(
    name: str, settings: Mapping[str, DdlSetting], bound: Mapping[str, tuple[str, str, bool]],
    targets_of: Callable[[str, str, bool], Target],
) -> tuple[Target, dict[str, Target]]:
    caller = settings.get(name)
    group = caller.group if caller and caller.shared else ""
    own = targets_of(name, "", True)
    targets: dict[str, Target] = {}
    for base, (server, schema, exact) in bound.items():
        target = settings.get(server)
        other = target.group if target and target.shared else ""
        if other != group:
            targets[base] = Target((), schema, False, False)
        else:
            targets[base] = targets_of(server, schema, exact)
    return own, targets


def _same_name_notices(
    facts: DbFacts, settings: Mapping[str, DdlSetting], tell: Callable[[str], None],
) -> None:
    by_name: dict[str, set[str]] = {}
    shared = {source for source, setting in settings.items() if setting.shared}
    for table in facts.tables:
        for place in [table.place, *table.changed_at]:
            if place.source not in shared:
                by_name.setdefault(table.name.casefold(), set()).add(place.source)
    for shown in facts.code_tables:
        if not shown.engine and shown.source not in shared:
            by_name.setdefault(shown.ref[2].casefold(), set()).add(shown.source)
    for name, sources in sorted(by_name.items()):
        if len(sources) > 1:
            tell(f"{name}: same-name tables exist in {len(sources) - 1} other sources; DB sharing is unset. "
                 'Set it with add_source.py --settings \'{"ddl": {"group": "..."}}\'.')


def _started_by_nobody_known(links: Sequence[TableLink]) -> list[AccessGap]:
    """An open place for each use of a table in a function without a name that no route is served by."""
    return list(dict.fromkeys(
        AccessGap(link.access.spot, CALLER_UNKNOWN, link.access.rel, link.table[2], candidates=(link.table,))
        for link in links if link.access.spot.nameless and not link.access.spot.qualname and not is_test_file(link.access.spot.file)))


def _use_coverage(used: _Use) -> str:
    if not used.partly:
        return "none"
    return "partial" if any(used.partly) or used.sites or used.other_code else "full"


def draw_tables(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    tree_at: Callable[[Pinned], SourceTree],
    make_readers: Callable[[], tuple[DdlReader, tuple[TableReader, ...]]],
    *,
    names_tables: Callable[[Mapping[str, str]], bool],
    defined_in: Definitions,
    kb_dir: str,
    dump_dir: str,
    only: Sequence[str] = (),
    full: bool = False,
    dry_run: bool = False,
    follow: Sequence[str] = (),
    leave: Mapping[str, str] | None = None,
    tell: Callable[[str], None] = lambda line: None,
) -> DbRun:
    """Store tables and their use. Definitions are always read together, since one source may change
    a table of another; `only` limits the sources whose code is read. `make_readers` is called
    only when there is something to read: a definition, or code that names its tables (`names_tables`). `leave`: sources
    not to open, with the reason. `follow`: ids of the columns whose value is followed through the statements. `tell` gets what the user must know before anything is written."""
    rows = all_rows(codec, dump_dir)
    registered = code_sources(rows, pack, fs, kb_dir)
    if unknown := sorted(set(only) - set(registered)):
        return DbRun(DbOutcome(False, (f"no registered code source: {', '.join(unknown)}",)))
    try:
        settings = {n: s for n, src in registered.items() if (s := ddl_setting(src)) is not None}
    except ValueError as exc:
        return DbRun(DbOutcome(False, (str(exc),)))
    pinned, trees, failed = _pin(registered, leave or {}, vcs)
    if lost := sorted(set(settings) & set(failed)):
        # Without all definitions a table that is only not read would look deleted.
        return DbRun(DbOutcome(False, (f"definitions of {', '.join(lost)} cannot be read; nothing was written",)), failed=failed)
    tree = tree_at(pinned)
    naming = set() if settings else {n for n in pinned if names_tables(tree.load(n, "", (NamingFiles(),)).files)}
    if not settings and not naming and not _has_rows(rows):
        return DbRun(DbOutcome(True), configured=False)
    ddl_reader, readers = make_readers()
    bindings = _bindings(rows)
    ddl_input = _digest(ddl_reader.name, {n: [trees[n], s.group, s.schema, s.paths, s.dialect, s.shared] for n, s in settings.items()})
    use_tools = sorted([r.name, r.version] for r in readers)
    followed = [[RULES, *sorted(follow)]] if follow else []  # without any the input stays what it was
    inputs = {n: {USE_KIND: _digest(use_tools, ddl_input, bindings.get(n, {}), *followed)} for n in pinned}
    for name in settings:
        inputs[name][DDL_KIND] = ddl_input
    same = {n for n in pinned if not full and _is_read(rows, n, trees[n], inputs[n], vcs.has_nested(*pinned[n]))}
    wanted = [n for n in pinned if n not in same and (not only or n in only or n in settings)]
    if not wanted:
        return DbRun(DbOutcome(True, counts=stored_counts(rows)), unchanged=True, failed=failed)
    facts, targets_of, routines = _read_ddl(pinned, settings, tree_at, ddl_reader)
    values = _Values(facts.tables, follow)
    links: dict[str, Sequence[TableLink]] = {}
    said: dict[str, Sequence[ValueLink]] = {}
    gaps: dict[str, Sequence[AccessGap]] = {}
    sources: dict[str, ReadSource] = {}
    low: dict[str, int] = {}
    code_tables: list[CodeTable] = []
    definitions = dict(facts.sources)
    for name in pinned:
        # Every source may hold rows of definitions it no longer has a setting for.
        analyzers: dict[str, str] = {}
        coverage: dict[str, str] = {}
        given: dict[str, str] = {}
        unread: set[str] = set()
        if name in settings:
            read = definitions[name]
            analyzers |= read.analyzers
            coverage |= read.coverage
            given[DDL_KIND] = ddl_input
            unread |= read.unread
        uses = name in wanted
        if uses and (settings or name in naming):
            own, targets = _connection_targets(name, settings, bindings.get(name, {}), targets_of)
            shared = bool(name in settings and settings[name].shared)
            available = set(own.groups) if shared else {s.group for s in settings.values() if not s.shared}
            used = _read_use(name, tree, readers, targets, own, values, available, shared)
            code_tables += used.code_tables
            analyzers |= used.analyzers
            unread |= used.unread
            links[name], gaps[name], said[name], facts.not_named[name] = used.links, used.gaps, used.values, used.not_named
            if used.sites:
                low[name] = used.sites
            coverage[USE_KIND], given[USE_KIND] = _use_coverage(used), inputs[name][USE_KIND]
        elif uses:
            coverage[USE_KIND], given[USE_KIND] = "none", inputs[name][USE_KIND]
        sources[name] = ReadSource(pinned[name][1], analyzers, coverage, given, ddl=True, uses=uses, unread=frozenset(unread))
    facts.links, facts.gaps, facts.sources, facts.code_tables, facts.values = links, gaps, sources, code_tables, said
    _same_name_notices(facts, settings, tell)
    known = {t.column_id(c.name) for t in facts.tables for c in t.columns} | {_column_id(t.ref, name) for t in code_tables for name in t.columns}
    for column in sorted(set(follow) - known) if len(wanted) == len(pinned) else ():
        tell(f"{column!r} is followed in kb.toml ([values] follow), but no table that was read has this column")
    written = write_db(fs, codec, pack, check_rows, vcs, adapter, facts, defined_in, kb_dir=kb_dir,
                       dump_dir=dump_dir, dry_run=dry_run, tell=tell)
    if written.ok and not written.refused and not dry_run and routines:
        written = _store_routines(codec, pack, check_rows, adapter, pinned, dump_dir, routines, facts.tables, written)
    return DbRun(written, failed=failed, low=low)


def _one_binding_gap(gaps: Sequence[AccessGap]) -> list[AccessGap]:
    """Two readers of one source may both miss the binding of the same connection."""
    found: dict[str, AccessGap] = {}
    rest = []
    for gap in gaps:
        if not gap.base:
            rest.append(gap)
        elif gap.base in found:
            first = found[gap.base]
            both = tuple(sorted(set(first.candidates) & set(gap.candidates)))
            found[gap.base] = AccessGap(first.spot, first.reason, first.rel, "", gap.base, both, first.waits + gap.waits)
        else:
            found[gap.base] = gap
    return rest + list(found.values())


def _read_ddl(
    pinned: Pinned, settings: Mapping[str, DdlSetting], tree_at: Callable[[Pinned], SourceTree], reader: DdlReader
) -> tuple[DbFacts, Callable[[str, str, bool], Target], list[Statement]]:
    tree = tree_at(pinned)
    sources: list[DdlSource] = []
    gaps: list[DdlGap] = []
    unread: dict[str, set[str]] = {}
    for name, setting in settings.items():
        def inside(path: str, setting: DdlSetting = setting) -> bool:
            return not setting.paths or any(path == p or path.startswith(f"{p}/") for p in setting.paths)

        loaded = tree.load(name, "", (SqlFiles(),))
        sources.append(DdlSource(name, {f: t for f, t in loaded.files.items() if inside(f)}, setting.group, setting.schema, setting.dialect))
        lost = sorted((u.file, u.reason) for u in loaded.unread if u.reason in _NOT_READ and inside(u.file))
        unread[name] = {f for f, _ in lost}
        gaps += [DdlGap(name, f, 1, 1, "parse-error", why) for f, why in lost]
    found = read_db_schema(sources, reader)
    doubtful = {settings[g.source].group for g in gaps}
    doubtful |= {settings[g.place.source].group for g in found.gaps if g.reason not in _HARMLESS}
    missed = {g.source for g in gaps} | {g.place.source for g in found.gaps}
    gaps += [_ddl_gap(g) for g in found.gaps]
    tools = dict(part.split("/", 1) for part in reader.name.split())
    read = {
        s.name: ReadSource(
            pinned[s.name][1], tools, {DDL_KIND: "none" if not s.files else "partial" if s.name in missed else "full"},
            {}, unread=frozenset(unread[s.name]))
        for s in sources
    }

    dialects: dict[str, set[str]] = {}
    for table in found.catalog.tables.values():
        dialects.setdefault(table.group, set()).add(table.dialect)

    def target(server: str, schema: str, exact: bool) -> Target:
        setting = settings.get(server)
        if setting is None:
            return Target((), schema, exact, False)
        folds = dialects.get(setting.group) == {POSTGRES}
        usual = setting.schema or ("public" if folds else "")
        return Target((setting.group,), schema or usual, exact, setting.group not in doubtful, folds)

    tables = [t for _, t in sorted(found.catalog.tables.items())]
    return DbFacts(tables, found.catalog.all_schemas(), found.references, gaps, sources=read), target, found.routines


def _routine_changes(
    rows: Rows, pack: Pack, adapter: EvidenceAdapter, pinned: Pinned, routines: Sequence[Statement], tables: Sequence[Table],
) -> list[Change]:
    changes: list[Change] = []
    node_attrs = {"origin": "extract", "confidence": "heuristic"}
    for routine in routines:
        kind = "trigger" if routine.kind == "TRIGGER" else "procedure"
        if kind not in pack.node_types:
            continue
        at = routine.place
        source, commit = pinned[at.source]
        node = new_id(kind, source.name, at.file, routine.name)
        loc = {"path": at.file, "line": at.line, "line_end": at.line_end}
        anchor = adapter.anchor(source, Locator("code", {**loc, "commit": commit}))
        proof = {"seq": 1, "kind": source.kind, "source": source.name, "anchor_json": anchor.to_json(),
                 "locator_json": Locator("code", loc).to_json()}
        candidates: list[tuple[str, dict[str, str], tuple[str, ...]]] = [("node", {**node_attrs, "id": node, "type": kind, "label": routine.name, "summary": "",
                               "attrs_json": "{}"}, (node,))]
        names = set(routine.mentions)
        if routine.table:
            names.add(".".join(filter(None, (routine.table.schema, routine.table.name))))
        if (spec := pack.rels.get("references")) and spec.allows(kind, "table"):
            for name in sorted(names):
                schema, _, label = name.rpartition(".")
                matches = [t.id for t in tables if t.name == label and t.place.source == at.source
                           and (not schema or schema == t.schema)]
                if len(matches) == 1 and rows.get("node", (matches[0],)):
                    edge = {**node_attrs, "src": node, "rel": "references", "dst": matches[0]}
                    candidates.append(("edge", edge, (node, "references", matches[0])))
        if "procedure" in pack.node_types and (spec := pack.rels.get("references")) and spec.allows(kind, "procedure"):
            for name in routine.calls:
                matches = [r.place.file for r in routines if r.place.source == at.source and r.kind != "TRIGGER" and r.name == name]
                if len(matches) == 1:
                    target = new_id("procedure", at.source, matches[0], name)
                    candidates.append(("edge", {**node_attrs, "src": node, "rel": "references", "dst": target},
                                       (node, "references", target)))
        for table, row, key in candidates:
            current = rows.get(table, key)
            if current is None or current["origin"] == "extract" and current["confidence"] == "heuristic":
                changes.extend((Change("upsert", table, row),
                                Change("upsert", "evidence", {**proof, "row_key": row_key_for_row(table, row)})))
    return changes


def _store_routines(
    codec: DumpCodec, pack: Pack, check_rows: RowChecker, adapter: EvidenceAdapter, pinned: Pinned, dump_dir: str,
    routines: Sequence[Statement], tables: Sequence[Table], outcome: DbOutcome,
) -> DbOutcome:
    with codec.look(dump_dir) as look:
        rows, mark = look.everything(), look.mark()
    changes = _routine_changes(rows, pack, adapter, pinned, routines, tables)
    if not changes:
        return outcome
    updated, check = apply_gateway_changes(rows, changes, pack, check_rows, by_tool=True)
    if not check.ok:
        return replace(outcome, ok=False, errors=(check.error,))
    with codec.change(dump_dir) as unit:
        unit.become(updated, of=mark)
        refused = unit.keep()
    return replace(outcome, refused=(*outcome.refused, *refused))
