"""Versioned pack migration runner operating on canonical dumps."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain import former_names
from gungye_wiki.domain.model import REVIEWABLE_TABLES, TABLE_ORDER, DumpState, Rows, Source, canonical_json, row_pk_tuple
from gungye_wiki.domain.node_id import evidence_by_key, held_rows, in_file, new_id, old_form_nodes, old_ids, pending_old_ids, renamed_key
from gungye_wiki.domain.old_refs import id_mapping, left_copies, translate
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.pack_steps import add_seed_words, number_gaps, numbered, unknown_step
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.domain.qualified_name import last
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.removal import LIVE, Deletions, take_out
from gungye_wiki.domain.rekey import History, Rekey, ResolveError, UnaccountedError, move_path
from gungye_wiki.domain.row_hash import format_row_key, parse_row_key, row_key_for_row
from gungye_wiki.domain.row_time import TIMED_TABLES
from gungye_wiki.domain.table_files import DEEPEST, names_of, path_of
from gungye_wiki.ports.protocols import (
    Clock,
    CodeAnalyzer,
    DefinitionReader,
    DumpCodec,
    EvidenceAdapter,
    RowChecker,
    SourceArchive,
    VersionControl,
    WorkspaceFS,
)
from gungye_wiki.ports.rows import Why

# Written to kb.toml by the id migration: a program that does not know it stops instead of
# extracting the old ids again. The dumps look the same as those of `sqldump`.
CURRENT_CODEC = "sqldump-2"
CODECS = ("sqldump", "sqldump-2", "sqldump-3", "sqldump-4", "sqldump-5", "sqldump-6")  # oldest first


@dataclass(frozen=True)
class MigrationStatus:
    ok: bool
    applied: list[str]
    errors: list[str]
    refused: tuple[Refusal, ...] = ()


def check_migrations(rows: Rows, pack: Pack) -> list[str]:
    """Check C2: numbering gaps, sha256 tampering, or pending migrations."""
    errors: list[str] = []
    if not pack.migrations:
        return ["empty input"]

    errors += number_gaps(pack)
    recorded = {r["version"]: r for r in rows.table("schema_migration")}
    wanted = numbered(pack, recorded.values())

    for ver, rec in sorted(recorded.items()):
        if ver not in wanted:
            errors.append(unknown_step(pack, rec))
        elif rec["sha256"] != (sha := wanted[ver][1].sha256):
            errors.append(f"migration {ver} sha256 mismatch (recorded {rec['sha256'][:12]}, pack {sha[:12]})")

    for ver, (_, mig) in wanted.items():
        if ver not in recorded:
            errors.append(f"pending migration {ver}_{mig.slug}")
    return errors


def _apply_step(rows: Rows, step_op: str, params: dict[str, Any]) -> None:
    if step_op in ("add_type", "add_rel"):
        # Schema vocabularies come directly from the pack at build time.
        return

    if step_op == "add_field":
        node_type = str(params["type"])
        field_name = str(params["field"])
        default_val = params.get("default")
        new_nodes: list[dict[str, Any]] = []
        for node in rows.table("node"):
            if node["type"] == node_type:
                attrs = json.loads(node["attrs_json"] or "{}")
                if field_name not in attrs:
                    attrs[field_name] = default_val
                    node = dict(
                        node,
                        attrs_json=canonical_json(attrs),
                        confidence="heuristic",
                    )
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    if step_op == "rename_field":
        node_type = str(params["type"])
        old_name = str(params["from"])
        new_name = str(params["to"])
        new_nodes = []
        for node in rows.table("node"):
            if node["type"] == node_type:
                attrs = json.loads(node["attrs_json"] or "{}")
                if old_name in attrs:
                    attrs[new_name] = attrs.pop(old_name)
                    node = dict(
                        node,
                        attrs_json=canonical_json(attrs),
                        confidence="heuristic",
                    )
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    if step_op == "rename_type":
        old_type = str(params["from"])
        new_type = str(params["to"])
        new_nodes = []
        for node in rows.table("node"):
            if node["type"] == old_type:
                node = dict(node, type=new_type, confidence="heuristic")
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    if step_op == "retire_type":
        old_type = str(params["type"])
        retype_to = params.get("retype_to")
        existing = [n for n in rows.table("node") if n["type"] == old_type]
        if existing and not retype_to:
            raise ValueError(
                f"cannot retire type {old_type!r}: {len(existing)} row(s) still present"
            )
        if existing and retype_to:
            new_nodes = []
            for node in rows.table("node"):
                if node["type"] == old_type:
                    node = dict(node, type=str(retype_to), confidence="heuristic")
                new_nodes.append(node)
            rows.set_table("node", new_nodes)
        return

    if step_op == "map_values":
        node_type = str(params["type"])
        field_name = str(params["field"])
        mapping = dict(params.get("mapping", {}))
        new_nodes = []
        for node in rows.table("node"):
            if node["type"] == node_type:
                attrs = json.loads(node["attrs_json"] or "{}")
                cur = attrs.get(field_name)
                key = str(cur)
                if key in mapping:
                    attrs[field_name] = mapping[key]
                    node = dict(
                        node,
                        attrs_json=canonical_json(attrs),
                        confidence="heuristic",
                    )
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    raise ValueError(f"unknown migration op {step_op!r}")


def migrate_rows(rows: Rows, pack: Pack, now_iso: str) -> tuple[Rows, MigrationStatus]:
    """Apply pending pack migrations in memory."""
    if not pack.migrations:
        return rows, MigrationStatus(ok=False, applied=[], errors=["empty input: pack has zero migrations"])

    if gaps := number_gaps(pack):
        return rows, MigrationStatus(ok=False, applied=[], errors=gaps)

    recorded = {r["version"]: r for r in rows.table("schema_migration")}
    wanted = numbered(pack, recorded.values())
    errors: list[str] = []
    for ver, rec in sorted(recorded.items()):
        if ver not in wanted:
            errors.append(unknown_step(pack, rec))
        elif rec["sha256"] != wanted[ver][1].sha256:
            errors.append(f"migration {ver} sha256 mismatch (history was edited)")
    if errors:
        return rows, MigrationStatus(ok=False, applied=[], errors=errors)

    applied: list[str] = []
    working = rows.copy()
    for ver, (part, mig) in wanted.items():
        if ver in recorded:
            continue
        try:
            for step in mig.steps:
                _apply_step(working, step.op, step.params)
        except ValueError as exc:
            return rows, MigrationStatus(ok=False, applied=applied, errors=[f"migration {ver}: {exc}"])
        working.upsert(
            "schema_migration",
            {
                "version": ver,
                "pack": part.name,
                "applied_at": now_iso,
                "sha256": mig.sha256,
            },
        )
        if pack.parts and not any(r["pack"] == part.name for r in recorded.values()) and mig is part.migrations[0]:
            add_seed_words(working, part)  # with its first change, so that a pack is never there by half
        applied.append(f"{ver}_{mig.slug}")

    if applied:
        # Ensure mutated rows remain structurally clean for review keys.
        _ = {row_key_for_row(t, r) for t in REVIEWABLE_TABLES for r in working.table(t)}
    return working, MigrationStatus(ok=True, applied=applied, errors=[])


def upgraded_rows(rows: Rows, pack: Pack, seen: Collection[str], recorded: Iterable[Mapping[str, Any]] = ()) -> Rows:
    """Rows from a deletion, taken through the steps that they have not seen. `recorded`: the changes of the KB, for its numbers."""
    working = rows.copy()
    for mig in (m for ver, (_, m) in numbered(pack, recorded).items() if ver not in seen):
        for step in mig.steps:
            _apply_step(working, step.op, step.params)
    return working


@locks_dumps
def apply_pending_migrations(
    codec: DumpCodec,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
    read: tuple[Rows, str] | None = None,
) -> MigrationStatus:
    """`read`: the rows and their mark, when the caller, holding the lock, has read them already."""
    if read is None:
        with codec.look(dump_dir) as look:
            read = look.everything(), look.mark()
    rows, mark = read
    working, status = migrate_rows(rows, pack, clock.now().isoformat())
    if status.ok and status.applied:
        # All or nothing: a half-applied migration recorded as applied could never be rerun.
        _, refused = codec.screen(working, rows)
        if refused:
            return MigrationStatus(ok=False, applied=[], errors=[], refused=refused)
        with codec.change(dump_dir) as unit:
            unit.become(working, of=mark)
            unit.keep()
    return status


# --- `migrate.py --ids` -------------------------------------------------------------------


class UnreadableHistoryError(Exception):
    """A recorded commit or the history needed to decide is not available: nothing is written."""


@dataclass(frozen=True)
class IdMigration:
    ok: bool
    exit_code: int = 0
    errors: tuple[str, ...] = ()
    applied: int = 0  # rows that are, or would be, different
    outcomes: dict[str, int] = field(default_factory=dict)
    held: dict[str, str] = field(default_factory=dict)
    lowered: tuple[str, ...] = ()
    deleted: tuple[str, ...] = ()
    moved: dict[str, str] = field(default_factory=dict)
    replaced: tuple[str, ...] = ()
    refused: tuple[Refusal, ...] = ()
    table_path: str = ""
    still_deleted: tuple[str, ...] = ()  # rows at their new place whose deletion went along with the move


def _tables(fs: WorkspaceFS, kb_dir: str) -> list[dict[str, Any]]:
    return [fs.read_json(path) for path in fs.list_files(kb_dir, "id-migration-*.json")]


def new_table(fs: WorkspaceFS, kb_dir: str, fingerprint: str) -> tuple[str, list[str]]:
    """Path of the table of this run, and the names of those that were there before it.

    The names follow the content of the dumps, so they tell no order. A run on the same dumps as an
    earlier one takes the place of its table, unless other ids moved after that.
    """
    found = {path.replace("\\", "/").rpartition("/")[2]: fs.read_json(path) for path in fs.list_files(kb_dir, "id-migration-*.json")}
    followed = {name for table in found.values() for name in table.get("after", ())}
    name, number = f"id-migration-{fingerprint}.json", 1
    while name in followed:
        number += 1
        name = f"id-migration-{fingerprint}-{number}.json"
    return fs.join_path(kb_dir, name), sorted(found.keys() - {name})


def listed_held(fs: WorkspaceFS, kb_dir: str) -> frozenset[str]:
    """Row keys a migration table says were kept under the old id on purpose."""
    return frozenset(key for table in _tables(fs, kb_dir) for key in table.get("held", {}))


def still_held(fs: WorkspaceFS, kb_dir: str, rows: Rows, pack: Pack) -> list[str]:
    """Row keys that wait for a choice: as many as the last `--ids` run printed as `held:`."""
    return held_rows(rows, pack, listed_held(fs, kb_dir), frozenset(left_copies(_tables(fs, kb_dir))))


def listed_reviews(fs: WorkspaceFS, kb_dir: str) -> frozenset[tuple[str, int]]:
    """(row key, round) of every review a migration table has accounted for."""
    found: set[tuple[str, int]] = set()
    for table in _tables(fs, kb_dir):
        for item in table.get("outcomes", []):
            if item["table"] == "review":
                for pair in (item["key"], item["to"]):
                    if isinstance(pair, list) and len(pair) == 2:
                        found.add((str(pair[0]), int(pair[1])))
    return frozenset(found)


class _SourceHistory:
    """The `History` of `domain.rekey`, read from the git sources and the KB's own repository."""

    def __init__(
        self,
        pack: Pack,
        codec: DumpCodec,
        vcs: VersionControl,
        archive: SourceArchive,
        analyzers: dict[str, CodeAnalyzer],
        sources: dict[str, Source],
        current_sources: set[tuple[str, str]],
        kb_dir: str,
        old: dict[str, dict[str, Any]],
        definitions: DefinitionReader | None,
    ) -> None:
        """`old`: old node id -> its first evidence. `definitions` reads what the pack's rules do not."""
        self.pack, self.codec, self.vcs, self.archive = pack, codec, vcs, archive
        self.old, self.definitions = old, definitions
        self.analyzers, self.sources = analyzers, sources
        self.current_sources, self.kb_dir = current_sources, kb_dir
        self.rules = [r for r in pack.extractors if r.source_kind == "code"]
        self._paths: dict[str, list[str]] = {}
        self._missing: list[str] | None = None

    @staticmethod
    def _recorded(evidence: dict[str, Any]) -> tuple[str, str, int]:
        locator, anchor = json.loads(evidence["locator_json"]), json.loads(evidence["anchor_json"])
        return str(anchor.get("commit", "")), str(locator.get("path", "")), int(locator.get("line", 0))

    def definition_at(self, node: dict[str, Any], evidence: dict[str, Any]) -> str | None:
        from gungye_wiki.application.code_rows import analyze_source

        src = self.sources.get(str(evidence["source"]))
        commit, path, line = self._recorded(evidence)
        if src is None or not commit:
            return None
        name = json.loads(node["attrs_json"])["symbol"]
        if not self._by_rules(path):
            # A person wrote this row: the line may be any line of the definition.
            around = {
                s.qualname for s in self._drawn(src, commit, path, str(node["type"]), name) if s.line <= line <= s.line_end
            }
            return around.pop() if len(around) == 1 else None
        facts = analyze_source(src, commit, [path], self.analyzers)[0]
        hits = {
            s.qualname
            for s in facts.symbols
            if s.kind == node["type"] and s.line == line and last(s.qualname) == name
        }
        return hits.pop() if len(hits) == 1 else None

    def _by_rules(self, path: str) -> bool:
        """Does `extract.py` make the ids of this file? Otherwise only the map does."""
        return path.endswith(".py") or any(r.kind == "symbol" and path_matches(path, g) for r in self.rules for g in r.globs)

    def _drawn(self, src: Source, commit: str, path: str, node_type: str, name: str) -> list[SymbolFact]:
        """The definitions of `name` the map would draw from this file."""
        reader = self.definitions
        if reader is None or not reader.reads(path) or reader.missing() or self.archive.blob_at(src, commit, path) is None:
            return []
        return [
            s
            for s in reader.definitions(src, commit, path)
            if s.kind == node_type and last(s.qualname) == name
        ]

    def not_found(self, node: dict[str, Any], evidence: dict[str, Any]) -> str:
        """Why the row stays, with the ids to choose from or at least the form of one."""
        node_type, source = str(node["type"]), str(evidence["source"])
        path, name = self._recorded(evidence)[1], str(json.loads(node["attrs_json"])["symbol"])
        form = f"the new id looks like {new_id(node_type, source, path)}::<full name of {name}>"
        if source not in self.sources:
            return f"definition-not-found: {source} is not a code source of this KB; {form}"
        by_rules = self._by_rules(path)
        if not by_rules and self.definitions is not None and self.definitions.reads(path):
            if missing := self.definitions.missing():
                return f"definition-not-looked-up: start this command with `{missing}` to see the ids; {form}"
        if ids := sorted(new_id(node_type, *p) for p in self.producers(node) if p[2] != "?"):
            return f"definition-not-found at the recorded line: choose from {', '.join(ids)}"
        return f"definition-not-found: {form}"

    def unparsed(self, evidence: dict[str, Any]) -> bool:
        """Can the file not be parsed, as recorded or as it is now?"""
        from gungye_wiki.application.code_rows import analyze_source

        src = self.sources.get(str(evidence["source"]))
        commit, path, _ = self._recorded(evidence)
        if src is None or not commit or not path.endswith(".py"):
            return False
        return any(
            self.archive.blob_at(src, sha, path) is not None
            and analyze_source(src, sha, [path], self.analyzers)[0].error
            for sha in (commit, self.vcs.head(src))
        )

    def _defines(self, text: str, path: str, node_type: str, name: str) -> bool:
        """Did the old regex rules see `name` in this content?"""
        return any(
            match.group(1) == name
            for rule in self.rules
            if rule.kind == "symbol" and rule.node_type == node_type and any(path_matches(path, g) for g in rule.globs)
            for match in re.finditer(rule.pattern, text, re.MULTILINE)
        )

    def producers(self, node: dict[str, Any]) -> set[tuple[str, str, str]]:
        from gungye_wiki.application.code_rows import analyze_source

        node_id, node_type = str(node["id"]), str(node["type"])
        name = str(json.loads(node["attrs_json"] or "{}").get("symbol", ""))
        globs = [g for r in self.rules for g in r.globs]
        recorded = self._recorded(self.old[node_id])[1] if node_id in self.old else ""
        # Only a person could write a row about a file the rules do not read, and give it such an id.
        by_hand = bool(recorded) and not self._by_rules(recorded)
        ending = recorded.rsplit("/", 1)[-1].rpartition(".")[2]

        def possible(path: str) -> bool:
            if any(path_matches(path, g) for g in globs):
                return True
            drawn = self.definitions is not None and self.definitions.reads(path)
            return by_hand and (drawn or path.endswith(f".{ending}"))

        found: set[tuple[str, str, str]] = set()
        for source, src in self.sources.items():
            if source not in self._paths:
                self._paths[source] = list(self.archive.paths_ever(src))
            for path in self._paths[source]:
                if node_id not in old_ids(node_type, source, path, name) or not possible(path):
                    continue
                if node_type == "module":
                    found.add((source, path, ""))
                    continue
                for commit in self.archive.commits_of(src, path):
                    if not self._by_rules(path):
                        found.update((source, path, s.qualname) for s in self._drawn(src, commit, path, node_type, name))
                        continue
                    if not self._defines(self.vcs.show(src, commit, path), path, node_type, name):
                        continue
                    facts = analyze_source(src, commit, [path], self.analyzers)[0]
                    if facts.error:
                        found.add((source, path, "?"))
                    found.update(
                        (source, path, s.qualname)
                        for s in facts.symbols
                        if s.kind == node_type and last(s.qualname) == name
                    )
        return found

    def newer(self, a: dict[str, Any], b: dict[str, Any]) -> bool:
        first, second = self._recorded(a)[0], self._recorded(b)[0]
        if a["source"] != b["source"] or first == second or a["source"] not in self.sources:
            return False
        return self.vcs.is_ancestor(self.sources[a["source"]], second, first)

    def unchanged(self, evidence: dict[str, Any]) -> bool:
        src = self.sources.get(str(evidence["source"]))
        commit, path, _ = self._recorded(evidence)
        if src is None or not commit:
            return False
        recorded = self.archive.blob_at(src, commit, path)
        return recorded is not None and recorded == self.archive.blob_at(src, self.vcs.head(src), path)

    def missing_sources(self) -> list[str]:
        """Code sources the KB's committed `source.sql` had that are not configured any more."""
        if self._missing is None:
            self._missing = self._read_missing_sources()
        return self._missing

    def _read_missing_sources(self) -> list[str]:
        kb = Source(name="knowledge base", kind="code", location=self.kb_dir)
        names = [f"dumps/{path_of(name)}" for digits in range(DEEPEST) for name in names_of("source", digits)]
        try:
            shallow = self.archive.is_shallow(kb)
        except RuntimeError:
            return []  # the KB is not in git: there is no history to read
        if shallow:
            raise UnreadableHistoryError("the knowledge base repository is shallow; run: git fetch --unshallow")
        if not self.archive.has_commit(kb, "HEAD"):
            return []
        missing: set[str] = set()
        for name, commit in ((name, commit) for name in names for commit in self.archive.commits_of(kb, name)):
            for row in self.codec.parse_table("source", self.vcs.show(kb, commit, name)):
                if self.pack.adapter_of(row["kind"]) != "code":
                    continue
                if (row["name"], row["location"]) not in self.current_sources:
                    missing.add(f"{row['name']} ({row['location']})")
        return sorted(missing)


def _unreadable_nodes(
    rows: Rows,
    old: dict[str, dict[str, Any]],
    sources: dict[str, Source],
    archive: SourceArchive,
    hold_unreadable: frozenset[str],
) -> frozenset[str]:
    """Stop unless every recorded commit of the old rows can be read."""
    needed = list(old.items())
    by_key = evidence_by_key(rows)
    for edge in rows.table("edge"):
        if edge["src"] in old or edge["dst"] in old:
            key = f"edge:{edge['src']}|{edge['rel']}|{edge['dst']}"
            needed += [("", e) for e in by_key.get(key, []) if e["source"] in sources]
    # Every code source, not only the recorded ones: `producers` reads all their histories.
    for name in sorted(sources):
        if archive.is_shallow(sources[name]):
            raise UnreadableHistoryError(
                f"recorded commits not readable: source {name!r} is a shallow clone; run: git fetch --unshallow"
            )
    lost: dict[tuple[str, str], list[str]] = {}
    for node_id, evidence in needed:
        commit = str(json.loads(evidence["anchor_json"]).get("commit", ""))
        source = str(evidence["source"])
        if source in sources and commit and not archive.has_commit(sources[source], commit):
            lost.setdefault((source, commit), []).append(node_id)
    blocking = sorted(f"{s}@{c[:12]}" for s, c in lost if s not in hold_unreadable)
    if blocking:
        raise UnreadableHistoryError(
            f"recorded commits not readable: {', '.join(blocking)}; fetch the full history "
            "(git fetch --unshallow), or for commits that are gone for good pass --hold-unreadable <source>"
        )
    return frozenset(node_id for ids in lost.values() for node_id in ids if node_id)


def _sorted_rows(rows: Rows) -> dict[tuple[str, tuple[Any, ...]], dict[str, Any]]:
    return {(table, row_pk_tuple(table, row)): row for table in TABLE_ORDER for row in rows.table(table)}


def _unapplied(planned: Rows, stored: Rows) -> list[str]:
    """Rows that differ from the plan: not written, not deleted, or gone without being planned."""
    want, have = _sorted_rows(planned), _sorted_rows(stored)
    keys = sorted((k for k in want.keys() | have.keys() if k[0] != former_names.TABLE and want.get(k) != have.get(k)), key=repr)
    return [f"{table}:{'|'.join(map(str, pk))}" for table, pk in keys]


def _keys_before(stored: Rows, placed: dict[str, str], rekey: Rekey, moved: dict[str, str]) -> dict[str, list[str]]:
    """New row key -> the keys it had, so that the times of a row go along with it.

    `placed`: absent old ids an earlier migration table explains; `moved`: ids of files that moved.
    """
    present = {str(n["id"]) for n in stored.table("node")}
    placed = {old: new for old, new in placed.items() if old not in present}
    found: dict[str, list[str]] = {}
    for table in TIMED_TABLES:
        for row in stored.table(table):
            key = row_key_for_row(table, row)
            now = renamed_key(key, placed)
            what, to = rekey.fate.get(parse_row_key(now), ("mapped", now))
            if what == "deleted":
                continue
            targets = to if what == "regenerated" else [to if what in ("mapped", "merged") and isinstance(to, str) else now]
            for target in (renamed_key(t, moved) for t in targets):
                if target != key:
                    found.setdefault(target, []).append(key)
    return found


def set_codec(fs: WorkspaceFS, kb_dir: str, name: str = CURRENT_CODEC) -> None:
    path = fs.join_path(kb_dir, "kb.toml")
    text = fs.read_kept(kb_dir, "kb.toml")
    line = f'codec = "{name}"'
    current = re.search(r"(?m)^codec[ \t]*=[ \t]*[\"']([^\"']*)", text)
    if current and current[1] not in CODECS[: CODECS.index(name)]:
        return  # never back to an older format: an old program would then read a KB it does not know
    replaced, count = re.subn(r"(?m)^codec[ \t]*=.*$", line, text)
    if not count:
        replaced = f"{line}\n{text}"
    if replaced != text:
        fs.replace_text(path, replaced)


def _code_sources(rows: Rows, pack: Pack, fs: WorkspaceFS, kb_dir: str) -> tuple[set[tuple[str, str]], dict[str, Source]]:
    """The code sources of the KB: (name, location as written), and by name the place to read."""
    current: set[tuple[str, str]] = set()
    sources: dict[str, Source] = {}
    for raw in own_sources(rows.table("source")):
        if pack.adapter_of(str(raw["kind"])) == "code":
            current.add((raw["name"], raw["location"]))
            sources[raw["name"]] = resolve_source(raw, kb_dir, fs)
    return current, sources


@dataclass
class _Carried:
    """The rows under their new ids, and what became of them on the way."""

    rows: Rows
    rekey: Rekey
    downgraded: list[str]  # by the program's rows made from the code
    moved: dict[str, str]  # node ids that a named path moves: old -> new
    lowered: list[str]  # by those moves
    deleted: list[str]  # by those moves


def _move_paths(
    final: Rows, deletions: Deletions, resolve_paths: tuple[tuple[str, str, str], ...]
) -> tuple[Rows, dict[str, str], list[str], list[str]]:
    """The rows of each (source, old path, new path) moved: the rows, the ids moved, what was lowered and deleted by it."""
    moved: dict[str, str] = {}
    lowered: list[str] = []
    deleted: list[str] = []
    for source, old_path, new_path in resolve_paths:
        there = {str(n["id"]) for n in final.table("node")}
        named = {old: new for old in deletions.node_ids() - there if (new := in_file(old, source, old_path, new_path))}
        followed = any(new in there and deletions.status(f"node:{old}") != LIVE for old, new in named.items())
        try:
            move = move_path(final, source, old_path, new_path)
        except ResolveError:
            if not followed:
                raise
            moved.update(named)
            continue
        final = move.rows
        moved.update(named)
        moved.update(move.mapping)
        lowered += move.lowered
        deleted += move.deleted
    return final, moved, lowered, deleted


def _carry(
    rows: Rows, pack: Pack, deletions: Deletions, *, codec: DumpCodec, vcs: VersionControl, archive: SourceArchive,
    adapter: EvidenceAdapter, analyzers: dict[str, CodeAnalyzer], check_rows: RowChecker, kb_fs: WorkspaceFS, kb_dir: str,
    code: tuple[set[tuple[str, str]], dict[str, Source]], resolve: dict[str, list[str]] | None,
    resolve_paths: tuple[tuple[str, str, str], ...], hold_unreadable: frozenset[str], definitions: DefinitionReader | None,
) -> _Carried | tuple[str, ...]:
    """Every row under its new id; where that would make new errors, what they are."""
    from gungye_wiki.application.code_rows import extract_code_rows

    current, sources = code
    old = old_form_nodes(rows, pack)
    unreadable = _unreadable_nodes(rows, old, sources, archive, hold_unreadable) if old else frozenset()
    history = _SourceHistory(pack, codec, vcs, archive, analyzers, sources, current, kb_dir, old, definitions)
    rekey = Rekey(
        rows,
        pack,
        History(history.definition_at, history.producers, history.newer, history.unchanged, history.missing_sources,
                history.unparsed, history.not_found),
        lambda rows: check_rows(rows, pack),
        unreadable=unreadable,
        resolve=resolve,
        copies=left_copies(_tables(kb_fs, kb_dir)),
    )
    working = rekey.carry()
    made: set[str] = set()
    downgraded: list[str] = []
    if old:
        code_rows = extract_code_rows(working, pack, list(sources.values()), vcs, adapter, analyzers, frozenset(rekey.reviewed))
        made, downgraded = code_rows.made, code_rows.downgraded
    final, moved, lowered, deleted = _move_paths(rekey.settle(working, made), deletions, resolve_paths)
    rekey.target.update(moved)
    before: dict[str, list[str]] = {}
    for was, now in moved.items():
        before.setdefault(format_row_key("node", (now,)), []).append(format_row_key("node", (was,)))
    final = former_names.settled(final, before)  # an old name leads to the row where it is now
    if errors := rekey.new_errors(final):
        return tuple(f"new error, nothing written: {e}" for e in errors[:10])
    return _Carried(final, rekey, downgraded, moved, lowered, deleted)


def _apply_ids(
    kb_fs: WorkspaceFS, kb_dir: str, codec: DumpCodec, dump_dir: str, carried: _Carried, *, state: DumpState,
    placed: dict[str, str], final: Rows, beside: Mapping[str, Any], changed: bool, stray: bool, lowered: tuple[str, ...],
) -> IdMigration | str:
    """Write the old-to-new table, `kb.toml` and the dumps: the path of the table, or why the rows did not arrive."""
    rekey, moved = carried.rekey, carried.moved
    table_path = ""
    after: list[str] = []
    if changed or moved or stray or set(rekey.held) - listed_held(kb_fs, kb_dir):
        table_path, after = new_table(kb_fs, kb_dir, codec.fingerprint(dump_dir)[:8])
        kb_fs.write_json(table_path, {
            "after": after,
            "outcomes": [{"table": table, "key": list(pk), "outcome": what, "to": to} for (table, pk), (what, to) in rekey.fate.items()],
            "held": rekey.held,
            "copies": rekey.left,
            "lowered": list(lowered),
            "reviews_restamped": rekey.restamped,
            "moved_paths": moved,
            "replaced_hand_edits": rekey.replaced,
        })
    config_path = kb_fs.join_path(kb_dir, "kb.toml")
    config = kb_fs.read_kept(kb_dir, "kb.toml")
    set_codec(kb_fs, kb_dir)
    if not changed:
        return table_path
    try:
        with codec.change(dump_dir) as unit:
            unit.become(final, of=state.fingerprint)
            refused = unit.keep(Why(moved=_keys_before(state.rows, placed, rekey, moved), deletions=codec.settled(state, beside) if beside else None))
    except ValueError as exc:
        kb_fs.replace_text(config_path, config)
        kb_fs.write_json(table_path, {"failed": True, "after": after, "unapplied": [], "held": {}})
        return IdMigration(False, 1, (f"dumps not written and kb.toml restored: {exc}",))
    with codec.look(dump_dir) as look:
        unapplied = _unapplied(final, look.everything())
    if refused or unapplied:
        # The table must not count anything as moved that did not arrive.
        kb_fs.write_json(table_path, {"failed": True, "after": after, "unapplied": unapplied, "held": rekey.held})
        message = (
            f"written dumps differ from the plan: {', '.join(unapplied)}; "
            "restore dumps/ and kb.toml from git, fix the cause and rerun"
        )
        return IdMigration(False, 1, (message, *(r.format() for r in refused)), table_path=table_path)
    return table_path


def migrate_ids(
    fs: WorkspaceFS,
    kb_fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
    vcs: VersionControl,
    archive: SourceArchive,
    adapter: EvidenceAdapter,
    analyzers: dict[str, CodeAnalyzer],
    check_rows: RowChecker,
    *,
    kb_dir: str,
    dump_dir: str,
    apply: bool = False,
    resolve: dict[str, list[str]] | None = None,
    resolve_paths: tuple[tuple[str, str, str], ...] = (),
    hold_unreadable: frozenset[str] = frozenset(),
    definitions: DefinitionReader | None = None,
) -> IdMigration:
    """Re-key old code node ids. `fs` reads the sources, `kb_fs` reads and writes the KB folder.

    Write order: the old-to-new table, then `kb.toml`, then the dumps in one commit. Stopping
    anywhere before the last step leaves the old dumps, and a rerun does the same again.
    """
    with codec.locked(dump_dir):
        with codec.look(dump_dir) as look:
            state = look.whole()
        rows, deletions = state.rows, state.deletions
        pending = check_migrations(rows, pack)
        if pending:
            return IdMigration(False, 1, (*pending, "apply pack migrations first: migrate.py without --ids"))
        code = _code_sources(rows, pack, fs, kb_dir)
        stored = rows
        stray, _ = pending_old_ids(rows, pack, listed_held(kb_fs, kb_dir), listed_reviews(kb_fs, kb_dir))
        placed = id_mapping(_tables(kb_fs, kb_dir))
        refs = translate(rows, pack, placed)
        if refs.unknown:
            message = (
                f"rows point at old ids that no id-migration table places: {', '.join(refs.unknown)}; "
                "bring back the node rows they name (from the branch that added them) or take those "
                "rows out of the merge and record them with the new ids, then rerun"
            )
            return IdMigration(False, 1, (message,))
        try:
            carried = _carry(
                refs.rows, pack, deletions, codec=codec, vcs=vcs, archive=archive, adapter=adapter, analyzers=analyzers,
                check_rows=check_rows, kb_fs=kb_fs, kb_dir=kb_dir, code=code, resolve=resolve, resolve_paths=resolve_paths,
                hold_unreadable=hold_unreadable, definitions=definitions)
        except UnreadableHistoryError as exc:
            return IdMigration(False, 4, (str(exc),))
        except (ResolveError, UnaccountedError, RuntimeError, FileNotFoundError) as exc:
            return IdMigration(False, 1, (str(exc),))
        if not isinstance(carried, _Carried):
            return IdMigration(False, 1, carried)
        rekey = carried.rekey

        # What is deleted stays deleted, under its new id too.
        final, beside = take_out(carried.rows, deletions.after_move(carried.moved).keys())

        _, refused = codec.screen(final, stored)
        if refused:
            return IdMigration(False, 1, refused=tuple(refused))
        was, now = _sorted_rows(stored), _sorted_rows(final)
        changed = {k for k in was.keys() | now.keys() if was.get(k) != now.get(k)}
        lowered = tuple(sorted({*rekey.lowered, *carried.downgraded, *refs.lowered, *carried.lowered}))
        deleted = tuple(
            f"{table}:{'|'.join(map(str, pk))}" for (table, pk), (what, _) in rekey.fate.items() if what == "deleted"
        ) + tuple(carried.deleted)
        table_path = ""
        if apply:
            written = _apply_ids(
                kb_fs, kb_dir, codec, dump_dir, carried, state=state, placed=placed, final=final, beside=beside,
                changed=bool(changed), stray=bool(stray), lowered=lowered)
            if isinstance(written, IdMigration):
                return written
            table_path = written
        return IdMigration(
            True,
            applied=len(changed),
            outcomes=dict(Counter(what for what, _ in rekey.fate.values())),
            held=rekey.held,
            lowered=lowered,
            deleted=deleted,
            moved=carried.moved,
            replaced=tuple(sorted(rekey.replaced)),
            table_path=table_path,
            still_deleted=tuple(sorted({k for c in beside.values() for k in c.keys()})),
        )
