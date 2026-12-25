"""Write gateway: the one path that checks rows and changes them through the port for rows; the storage behind it exports the SQL files."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from kagkit.domain.decision import write_problem as decision_problem
from kagkit.domain.grouping import drop_memberships, hand_problem
from kagkit.domain.imported import unmarked
from kagkit.domain.model import (
    DEFAULT_FORMAT,
    REVIEWABLE_TABLES,
    TABLE_SPECS,
    TOOL_CHECKED,
    ApplyResult,
    Change,
    KBConfig,
    Rows,
    canonical_json,
    normalize_row,
    row_pk_tuple,
    says_person,
    unsafe_relpath,
)
from kagkit.domain.pack_schema import TWO_WAY, Pack
from kagkit.domain.pack_steps import add_seed_words, numbered
from kagkit.domain.peers import Identity
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import not_deleted, take_out
from kagkit.domain.row_hash import compute_row_sha256, content_key, deciding, row_key_for_row
from kagkit.domain.signatures import carried, hand_problem as signature_problem
from kagkit.domain.row_time import with_merge_attributes
from kagkit.domain.row_uids import NUMBERED
from kagkit.domain.faults import in_words
from kagkit.domain.stale_note import Seen, subject_of
from kagkit.domain.stored_tables import with_parents
from kagkit.domain.writer_rules import FILLED, GAP, NONE, OPEN, SOURCE_FIRST, STATEMENTS, attrs_of, hand_write_problem, import_problem, said_without_source
from kagkit.ports.protocols import Clock, DumpCodec, PackLoader, RowChecker, WorkspaceFS
from kagkit.ports.rows import Change as Unit, Why


def apply_gateway_changes(
    rows: Rows,
    changes: list[Change],
    pack: Pack, check_rows: RowChecker,
    *,
    allow_confirmed: bool = False,
    by_tool: bool = False,
    by_person: bool = False,
) -> tuple[Rows, ApplyResult]:
    """Validate and apply changes to a copy of `rows` using pack rules.

    Rows are validated once all changes are in, so the order of changes does not matter.
    `by_tool` is for the use cases that write what an analyzer found, never for `record`.
    `by_person` is for `review.py add --by-person` alone, after somebody typed the answer in a terminal.
    """
    working = rows.copy()
    tables: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    touched: list[tuple[str, tuple[Any, ...]]] = []
    applied = 0

    def table_of(name: str) -> dict[tuple[Any, ...], dict[str, Any]]:
        if name not in tables:
            tables[name] = {row_pk_tuple(name, r): r for r in working.table(name)}
        return tables[name]

    for ch in changes:
        if ch.table not in TABLE_SPECS:
            return rows, ApplyResult(ok=False, error=f"unknown table {ch.table!r}")
        if ch.op == "upsert":
            try:
                norm = normalize_row(ch.table, ch.row)
            except ValueError as exc:
                return rows, ApplyResult(ok=False, error=str(exc))
            if ch.table == "term":
                norm["term"] = norm["term"].lower()
            if ch.table == "review":
                if says_person(norm["reviewer_checklist_version"]) and not by_person:
                    return rows, ApplyResult(
                        ok=False, error="a person's verdict is written only by review.py add --by-person, which asks them in a terminal")
                pk = row_pk_tuple("review", norm)
                if pk in table_of("review"):
                    return rows, ApplyResult(
                        ok=False,
                        error=f"review table is append-only; round already exists for {pk}",
                    )
            if (
                not allow_confirmed
                and ch.table in REVIEWABLE_TABLES
                and norm.get("confidence") == "confirmed"
            ):
                return rows, ApplyResult(
                    ok=False,
                    error=(
                        f"cannot write {ch.table} row directly as 'confirmed'; "
                        "record as 'heuristic', review, and run promote.py"
                    ),
                )
            if not by_tool and norm.get("confidence") == TOOL_CHECKED:
                return rows, ApplyResult(ok=False, error=f"only a tool can write a row as {TOOL_CHECKED!r}")
            if ch.table in ("chunk", "evidence"):
                locator = json.loads(norm["locator_json"])
                for key in ("path", "doc_id", "file", "snapshot"):
                    if unsafe_relpath(str(locator.get(key) or "")):
                        return rows, ApplyResult(ok=False, error=f"locator {key} leaves the source folder")
            pk = row_pk_tuple(ch.table, norm)
            table_of(ch.table)[pk] = norm
            touched.append((ch.table, pk))
            applied += 1
        elif ch.op == "delete":
            if ch.table == "review":
                return rows, ApplyResult(ok=False, error="review table is append-only")
            table_of(ch.table).pop(row_pk_tuple(ch.table, ch.row), None)
            applied += 1
        else:
            return rows, ApplyResult(ok=False, error=f"unknown op {ch.op!r}")

    for name, items in tables.items():
        working.set_table(name, list(items.values()))
    left = {str(ch.row["id"]) for ch in changes if ch.table == "node" and ch.op == "delete"}
    drop_memberships(working, pack, {i for i in left if (i,) not in tables["node"]})
    if errs := _faults_of_touched(rows, working, pack, check_rows, touched):
        return rows, ApplyResult(ok=False, error="; ".join(errs[:20]))
    return working, ApplyResult(ok=True, applied=applied)


def _source_problem(unit: Unit, before: Rows, after: Rows, written: Sequence[tuple[str, tuple[Any, ...]]]) -> str:
    """Why rows written by hand are refused for citing nothing; "" when they may be written."""
    if not said_without_source(before, after, written):
        return ""
    # What hangs on a deleted row is left to the write, which says that it is deleted and how to bring it back.
    shown = take_out(after, unit.deletions().keys())[0]
    bare = said_without_source(before, shown, written)
    return f"{', '.join(bare[:5])}: no row without a source; {SOURCE_FIRST}" if bare else ""


def _refused(error: str) -> tuple[ApplyResult, Why]:
    return ApplyResult(ok=False, error=error), Why()


def _put(
    unit: Unit, before: Rows, after: Rows, changes: list[Change], allow_confirmed: bool, result: ApplyResult,
) -> tuple[ApplyResult, Why]:
    """Puts what `put_row` has found good into the unit, unless it cites nothing."""
    by_hand = [] if allow_confirmed else [(c.table, row_pk_tuple(c.table, c.row)) for c in changes]
    # Cited just now: the text holds again, also when an earlier change of it was noted.
    cited = frozenset(subject_of(c.row) for c in changes if c.table == "evidence")
    if problem := _source_problem(unit, before, after, by_hand):
        return _refused(problem)
    unit.become(after, of=unit.mark())
    return result, Why(by_hand=by_hand, seen=Seen(holds=cited), whole=True)


def _faults_of_touched(before: Rows, after: Rows, pack: Pack, check_rows: RowChecker, touched: Sequence[tuple[str, tuple[Any, ...]]]) -> list[str]:
    """What is wrong with the rows that a change writes, and what is wrong with others because of it. An old fault of another row stops nothing."""
    looked_at = with_parents(after, touched)
    if not (found := check_rows(looked_at, pack)):
        return []
    written, rest = set(touched), Rows()
    for table in TABLE_SPECS:
        rest.set_table(table, [row for row in looked_at.table(table) if (table, row_pk_tuple(table, row)) not in written])
    own = tuple(f"{in_words(table, row)}: " for table in TABLE_SPECS for row in looked_at.table(table) if (table, row_pk_tuple(table, row)) in written)
    known = {*check_rows(rest, pack), *check_rows(with_parents(before, touched), pack)}
    return [f for f in found if f.startswith(own) or f not in known]


def keep_out_of_git(fs: WorkspaceFS, kb_dir: str) -> bool:
    """What one machine keeps for itself must not reach others, who would take it for their own: its state, and the
    search database, which `build.py` makes again from the dumps. True when `.gitignore` had to be changed."""
    ignore = fs.join_path(kb_dir, ".gitignore")
    ignored = fs.read_text(ignore).splitlines() if fs.exists(ignore) else []
    if missing := [line for line in (".state/", "kb.db", "kb.db-*") if line not in ignored]:
        fs.write_text(ignore, "\n".join([*ignored, *missing]) + "\n")
    return bool(missing)


def init_kb(
    fs: WorkspaceFS,
    pack_loader: PackLoader,
    codec: DumpCodec,
    clock: Clock,
    *,
    kb_dir: str,
    pack_rel: str,
    pack_abs: str,
    store_name: str = "sqlite",
    codec_name: str = DEFAULT_FORMAT,
    cache_name: str = "sqlite-cache",
    overwrite: bool = False,
    identity: Identity = Identity(),
    refresh: str = "",
    team: bool = False,
) -> None:
    """Create an empty KB. An existing one is emptied only with `overwrite`."""
    existing = fs.join_path(kb_dir, "dumps")
    if not overwrite and (
        fs.exists(fs.join_path(kb_dir, "kb.toml")) or (fs.exists(existing) and fs.list_files(existing, "*.sql"))
    ):
        raise ValueError(f"a knowledge base already exists at {kb_dir}")
    pack = pack_loader.load(pack_abs)
    if fs.exists(existing):
        with codec.look(existing) as held:
            held.everything()  # the write below refuses what this format cannot read: find out before kb.toml changes
    fs.mkdir(kb_dir)
    dump_dir = fs.join_path(kb_dir, "dumps")
    fs.mkdir(dump_dir)
    fs.mkdir(fs.join_path(kb_dir, "snapshots"))

    rows = Rows.empty()
    now_iso = clock.now().isoformat()
    for number, (part, mig) in numbered(pack, ()).items():
        rows.upsert(
            "schema_migration",
            {
                "version": number,
                "pack": part.name,
                "applied_at": now_iso,
                "sha256": mig.sha256,
            },
        )
    # Seed pack concepts and owner terms.
    for part in pack.parts or (pack,):
        add_seed_words(rows, part)
    # Before kb.toml: words of a pack that break a rule leave the folder without a wiki, or with the one of before.
    with codec.change(dump_dir) as unit:
        unit.become(rows, of=unit.mark())
        refused = unit.keep()
    if refused:
        raise ValueError("; ".join(r.format() for r in refused))

    cfg = KBConfig(pack=(pack_rel,), store=store_name, codec=codec_name, cache=cache_name, identity=identity, refresh=refresh, team=team)
    fs.write_kb_config(kb_dir, cfg)
    keep_out_of_git(fs, kb_dir)

    attributes = fs.join_path(dump_dir, ".gitattributes")
    fs.write_text(attributes, with_merge_attributes(fs.read_text(attributes) if fs.exists(attributes) else "", codec_name))


def same_place(item: Mapping[str, Any]) -> tuple[str, str]:
    """The cited place, whoever wrote it: a tool also names the symbol there."""
    where = item["locator_json"]
    where = where if isinstance(where, dict) else json.loads(where)
    return str(item["source"]), canonical_json({k: v for k, v in where.items() if k != "symbol"})


def _same_piece(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Both cite the same text at the same place."""
    alike = {**one, "locator_json": other["locator_json"]}  # `same_place` has compared it
    return same_place(one) == same_place(other) and content_key("evidence", alike) == content_key("evidence", dict(other))


def _at_its_number(table: str, row: dict[str, Any], stored: Collection[dict[str, Any]]) -> dict[str, Any]:
    """The row for a number that was given with it. `stored`: the rows of its table for the same owner. A number that is taken replaces
    nothing: the row that has it is returned when it says the same, else ValueError names the next free number."""
    number = NUMBERED[table]
    there = next((r for r in stored if int(r[number]) == int(row[number])), None)
    if there is None:
        return row
    if there == row or table == "evidence" and _same_piece(row, there):
        return dict(there)
    free = max(int(r[number]) for r in stored) + 1
    how = "; a piece whose text has changed goes when its row is recorded again with --evidence and --instead-of" if table == "evidence" else ""
    raise ValueError(f"{in_words(table, row)} is there already and says something else, so it stays: the next free number is {free}{how}")


def _with_gap_evidence(
    unit: Unit, row_key: str, row: dict[str, Any], gap_id: str, given: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The gap's statement and the definition of the target, before what the writer gave."""
    first: dict[str, dict[str, Any]] = {}
    known = set()
    for item in unit.find("evidence", row_key={row_key, f"node:{gap_id}", f"node:{row['dst']}"}):
        if int(item["seq"]) == 1 and item["row_key"] in (f"node:{gap_id}", f"node:{row['dst']}"):
            first[item["row_key"]] = {k: item[k] for k in ("kind", "source", "locator_json", "anchor_json")}
        if item["row_key"] == row_key:
            known.add(same_place(item))
    own = [first[k] for k in (f"node:{gap_id}", f"node:{row['dst']}") if k in first]
    given = [e for e in given if same_place(e) not in {same_place(o) for o in own}]
    own = [e for e in own if same_place(e) not in known]
    # A given item may have a number of its own; the added ones must not take it.
    return own + [{k: v for k, v in e.items() if k != "seq"} for e in given] if own else given


def _refuted_as_is(unit: Unit, table: str, row: dict[str, Any], written: list[dict[str, Any]]) -> bool:
    """The review that counts refuted exactly this row with this evidence."""
    key = row_key_for_row(table, row)
    reviews = unit.find("review", row_key=key)
    if not any(r["verdict"] == "refuted" for r in reviews):
        return False
    evidence = {int(e["seq"]): e for e in unit.find("evidence", row_key=key)}
    evidence.update({int(e["seq"]): e for e in written})
    now = compute_row_sha256(table, row, list(evidence.values()))
    last = deciding(reviews, now)
    return last is not None and last["verdict"] == "refuted" and last["row_sha256"] == now


def open_again(gap: dict[str, Any], *, refuted: bool = False) -> dict[str, Any]:
    """The gap as a tool draws it, after an answer "none of the candidates" no longer holds.

    `refuted`: one of these candidates fits, so they stay in the row and the same answer is not taken twice.
    """
    attrs = {k: v for k, v in attrs_of(gap).items() if k != "candidates" or refuted}
    return {**gap, "origin": "extract", "confidence": TOOL_CHECKED, "attrs_json": canonical_json({**attrs, "state": OPEN})}


def record_none(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, gap_id: str, candidates: Sequence[str], found: Sequence[Change]
) -> ApplyResult:
    """Store that an uncertain call means none of its candidates. Review checks it like any row.

    `found` are the gap and the caller as a tool draws them. The row lists the candidates that
    were looked at: the next map opens the gap again when there is another one.
    """
    with codec.change(dump_dir) as unit:
        known = unit.get("node", (gap_id,))
        lines = len(unit.find("evidence", row_key=f"node:{gap_id}"))
        given = sum(c.table == "evidence" and c.row["row_key"] == f"node:{gap_id}" for c in found)
        without_line = known is not None and attrs_of(known)["state"] == NONE and lines < 2 <= given  # from before it needed one
        if known is not None and attrs_of(known)["state"] != OPEN and not without_line:
            return ApplyResult(ok=False, error=f"gap {gap_id!r} is {attrs_of(known)['state']}, not open")
        changes: list[Change] = []
        for ch in found:
            if ch.table == "node" and ch.row["id"] == gap_id:
                attrs = {**attrs_of(ch.row), "state": NONE, "candidates": canonical_json(sorted(candidates))}
                row = {**ch.row, "origin": "agent", "confidence": "heuristic", "attrs_json": canonical_json(attrs)}
                written = [c.row for c in found if c.table == "evidence" and c.row["row_key"] == f"node:{gap_id}"]
                told = known is not None and attrs_of(known)["state"] == OPEN and attrs_of(known).get("candidates") == attrs["candidates"]
                if told or _refuted_as_is(unit, "node", row, written):
                    return ApplyResult(ok=False, error=f"review found that one of the candidates of gap {gap_id!r} fits; fill it instead")
                changes.append(Change("upsert", "node", row))
            elif ch.table == "node" and unit.get("node", (ch.row["id"],)) is not None:
                continue
            elif ch.table == "evidence" and ch.row["row_key"] != f"node:{gap_id}" and unit.get("node", (ch.row["row_key"].partition(":")[2],)) is not None:
                continue
            else:
                changes.append(ch)
        updated, result = apply_gateway_changes(unit.everything(), changes, pack, check_rows, by_tool=True)
        if not result.ok:
            return result
        unit.become(updated, of=unit.mark())
        refused = unit.keep(Why(whole=True))
        return ApplyResult(ok=False, error="; ".join(r.format() for r in refused)) if refused else result


def _type_problem(rows: Rows, pack: Pack, row: dict[str, Any]) -> str:
    """A row keeps a type that its relations and its evidence allow; else no command could read the KB any more."""
    stored = rows.get("node", (row["id"],))
    if stored is None or stored["type"] == row["type"]:
        return ""
    for edge in rows.table("edge"):
        rel = pack.rels.get(edge["rel"])
        for end, allowed in (("src", rel.src), ("dst", rel.dst)) if rel else ():
            if edge[end] == row["id"] and row["type"] not in allowed:
                return f"{row['id']!r} cannot become {row['type']!r}: {row_key_for_row('edge', edge)} needs {', '.join(allowed)} there"
        if rel and row["id"] in (edge["src"], edge["dst"]):
            first, second = (row if edge[end] == row["id"] else rows.get("node", (edge[end],)) for end in ("src", "dst"))
            if first is not None and second is not None and not rel.allows(first["type"], second["type"]):
                return f"{row['id']!r} cannot become {row['type']!r}: no pack joins the ends of {row_key_for_row('edge', edge)} then"
    for item in rows.table("evidence"):
        kind = pack.evidence_kinds.get(item["kind"])
        if kind and item["row_key"] == row_key_for_row("node", row) and kind.node_types and not {"*", row["type"]} & set(kind.node_types):
            return f"{row['id']!r} cannot become {row['type']!r}: its evidence of the kind {item['kind']!r} does not go with that"
    return ""


def one_way_round(unit: Unit | Rows, pack: Pack, edge: dict[str, Any]) -> dict[str, Any]:
    """A two-way relation is one row whichever end is said first: the way that is stored, else the smaller id first."""
    src, rel, dst = edge["src"], edge["rel"], edge["dst"]
    first, second = unit.get("node", (src,)), unit.get("node", (dst,))
    if first is None or second is None or unit.get("edge", (src, rel, dst)) or not (meant := pack.meaning(rel, first["type"], second["type"])):
        return edge
    turned = unit.get("edge", (dst, rel, src)) or (src > dst and pack.rels[rel].allows(second["type"], first["type"]))
    return {**edge, "src": dst, "dst": src} if meant.way == TWO_WAY and turned else edge


def _own_changes(
    unit: Unit, pack: Pack, table: str, row_data: dict[str, Any], evidence_list: list[dict[str, Any]] | None, gap_id: str
) -> list[Change]:
    """The row as it is stored, and after it its evidence. An error says what is wrong with what was given."""
    norm_row = normalize_row(table, row_data)
    if table == "term":
        norm_row["term"] = norm_row["term"].lower()
    if table == "edge":
        norm_row = one_way_round(unit, pack, norm_row)
    if table == "node":
        current = unit.get("node", (norm_row["id"],))
        if problem := signature_problem(norm_row, current):
            raise ValueError(problem)
        norm_row = carried(norm_row, current)
    if table == "evidence":
        norm_row["anchor_json"] = canonical_json(unmarked(json.loads(norm_row["anchor_json"])))
    if table in NUMBERED:
        norm_row = _at_its_number(table, norm_row, unit.find(table, row_key=norm_row["row_key"]))
    changes: list[Change] = [Change(op="upsert", table=table, row=norm_row)]
    if table == "edge" and gap_id:
        evidence_list = _with_gap_evidence(unit, row_key_for_row(table, norm_row), norm_row, gap_id, evidence_list or [])
    if not evidence_list:
        return changes
    rk = row_key_for_row(table, norm_row)
    # The same lines cited again keep their number: they are no new evidence.
    pieces = list(unit.find("evidence", row_key=rk))
    stored = {(e["kind"], *same_place(e)): e for e in pieces}
    next_seq = max((int(e["seq"]) for e in pieces), default=0) + 1
    for ev in evidence_list:
        ev_row = normalize_row(
            "evidence",
            {
                "row_key": rk,
                "seq": int(ev.get("seq", next_seq)),
                "kind": ev["kind"],
                "source": ev["source"],
                "locator_json": ev["locator_json"],
                "anchor_json": ev["anchor_json"],
            },
        )
        ev_row["anchor_json"] = canonical_json(unmarked(json.loads(ev_row["anchor_json"])))
        again = stored.get((ev_row["kind"], *same_place(ev_row)))
        if again is not None and ev.get("seq") in (None, again["seq"]):
            if json.loads(again["anchor_json"]).get("sha256") == json.loads(ev_row["anchor_json"]).get("sha256", ""):
                ev_row = dict(again)
            ev_row = {**ev_row, "seq": int(again["seq"]), "locator_json": again["locator_json"]}
        else:
            ev_row = _at_its_number("evidence", ev_row, pieces)
            next_seq = max(next_seq, ev_row["seq"] + 1)
            pieces.append(ev_row)
        changes.append(Change(op="upsert", table="evidence", row=ev_row))
    return changes


def record_row(
    codec: DumpCodec,
    dump_dir: str,
    pack: Pack, check_rows: RowChecker,
    table: str,
    row_data: dict[str, Any],
    evidence_list: list[dict[str, Any]] | None = None,
    *,
    allow_confirmed: bool = False,
    by_person: bool = False,
    gap_id: str = "",
    found: Sequence[Change] = (),
    also: Sequence[Change] = (),
) -> ApplyResult:
    """Write one row, in a unit of work of its own. The arguments are those of `put_row`."""
    with codec.change(dump_dir) as unit:
        result, why = put_row(
            unit, pack, check_rows, table, row_data, evidence_list,
            allow_confirmed=allow_confirmed, by_person=by_person, gap_id=gap_id, found=found, also=also)
        refused = unit.keep(why) if result.ok else ()
        return ApplyResult(ok=False, error="; ".join(r.format() for r in refused)) if refused else result


class Batch:
    """Many rows in one unit of work: each is checked as if it were written alone and sees those before it. `keep` writes all, or none."""

    def __init__(self, codec: DumpCodec, unit: Unit) -> None:
        self._codec, self._unit = codec, unit
        self._by_hand: set[tuple[str, tuple[Any, ...]]] = set()
        self._holds: set[str] = set()

    def add(
        self, pack: Pack, check_rows: RowChecker, table: str, row_data: dict[str, Any], evidence_list: list[dict[str, Any]] | None = None,
        *, gap_id: str = "", found: Sequence[Change] = (), also: Sequence[Change] = (),
    ) -> ApplyResult:
        """The arguments of `put_row`. What is refused, also by a ValueError, leaves the unit as it was."""
        unit, before, good = self._unit, self._unit.everything(), None
        try:
            result, why = put_row(unit, pack, check_rows, table, row_data, evidence_list, gap_id=gap_id, found=found, also=also)
            if result.ok:
                there = not_deleted(unit.everything(), unit.deletions(), why.by_hand)
                rows, refused = self._codec.screen(there, before, why.by_hand)
                if refused:
                    return ApplyResult(ok=False, error="; ".join(r.format() for r in refused))
                good = rows
                self._by_hand.update(why.by_hand)
                self._holds.update(why.seen.holds)
            return result
        finally:
            unit.become(before if good is None else good, of=unit.mark())

    def keep(self) -> tuple[Refusal, ...]:
        return self._unit.keep(Why(by_hand=self._by_hand, seen=Seen(holds=frozenset(self._holds)), whole=True))


def put_row(
    unit: Unit,
    pack: Pack, check_rows: RowChecker,
    table: str,
    row_data: dict[str, Any],
    evidence_list: list[dict[str, Any]] | None = None,
    *,
    allow_confirmed: bool = False,
    by_person: bool = False,
    gap_id: str = "",
    found: Sequence[Change] = (),
    also: Sequence[Change] = (),
) -> tuple[ApplyResult, Why]:
    """One row, checked and put into the unit, and what `keep` has to be told of it. `gap_id` names the open gap that a hand-written
    code relation fills. A refused row can leave a part of it in the unit.

    `found` are tool rows that go in with it: a gap that was no row yet, and the definitions it
    names. A relation that fills a gap cites the gap's statement and its target by itself.
    """
    rows = unit.everything()
    if table in (*STATEMENTS, "evidence") and not (allow_confirmed or gap_id):  # before `found` takes the evidence that says it
        try:
            about = str(row_data["row_key"]) if table == "evidence" else row_key_for_row(table, row_data)
        except KeyError:
            about = ""  # the row itself is refused below
        if problem := import_problem(rows, pack, about):
            return _refused(problem)
    if found:
        rows, added = apply_gateway_changes(rows, list(found), pack, check_rows, by_tool=True)
        if not added.ok:
            return added, Why()
        unit.become(rows, of=unit.mark())
    try:
        changes = _own_changes(unit, pack, table, row_data, evidence_list, gap_id)
    except (ValueError, KeyError, TypeError) as exc:
        return _refused(str(exc))
    norm_row = changes[0].row

    if problem := hand_problem(rows, pack, table, norm_row):
        return _refused(problem)
    # A promotion changes only the grade of a row that already passed this rule.
    if table in ("node", "edge") and not allow_confirmed:
        written = [c.row for c in changes if c.table == "evidence"]
        if problem := hand_write_problem(rows, pack, table, norm_row, written, gap_id):
            return _refused(problem)
        if table == "node" and (problem := _type_problem(rows, pack, norm_row)):
            return _refused(problem)
        quoted = bool(written) or bool(unit.find("evidence", row_key=row_key_for_row(table, norm_row)))
        if problem := decision_problem(rows, pack, table, norm_row, quoted):
            return _refused(problem)
        if gap_id and _refuted_as_is(unit, table, norm_row, written):
            return _refused(f"{row_key_for_row(table, norm_row)} was refuted by review; give another target or new evidence")
    elif gap_id:
        return _refused("--gap is only for relations and node types that tools write")

    changes = [*changes, *also]  # written with the row, under the same rules
    updated, result = apply_gateway_changes(
        rows, changes, pack, check_rows, allow_confirmed=allow_confirmed, by_person=by_person
    )
    if result.ok and table == "review" and norm_row["verdict"] == "refuted":
        gaps = unit.find("node", type=GAP)
        reopened = [
            Change(op="upsert", table="node", row={**n, "attrs_json": canonical_json({**attrs, "state": OPEN})})
            for n in gaps
            if (attrs := attrs_of(n)).get("filled_by") == norm_row["row_key"] and attrs["state"] == FILLED
        ]
        answered = next((n for n in gaps if row_key_for_row("node", n) == norm_row["row_key"]), None)
        if answered is not None and attrs_of(answered)["state"] == NONE:
            reopened.append(Change(op="upsert", table="node", row=open_again(answered, refuted=True)))
            # The lines that were to show it are no part of the open gap.
            reopened += [
                Change(op="delete", table="evidence", row=e) for e in unit.find("evidence", row_key=norm_row["row_key"])
                if int(e["seq"]) > 1]
        updated, done = apply_gateway_changes(updated, reopened, pack, check_rows, by_tool=True)
        if not done.ok:
            return done, Why()
    if result.ok and gap_id:
        gap = unit.get("node", (gap_id,)) or {}
        attrs = {**attrs_of(gap), "state": FILLED, "filled_by": row_key_for_row(table, norm_row)}
        if attrs["reason"] == "call-ambiguous":
            attrs.pop("candidates", None)  # of an answer "none of these" that was refuted
        fill = Change(op="upsert", table="node", row={**gap, "attrs_json": canonical_json(attrs)})
        updated, filled = apply_gateway_changes(updated, [fill], pack, check_rows, by_tool=True)
        if not filled.ok:
            return filled, Why()
    if not result.ok:
        return result, Why()
    return _put(unit, rows, updated, changes, allow_confirmed, result)
