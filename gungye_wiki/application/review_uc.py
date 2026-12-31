"""Review and promotion use cases (independent adversarial review, max 3 rounds per content)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes, open_again, record_row, screen_changes
from gungye_wiki.domain.alignment import OWN_WORDS
from gungye_wiki.domain.grouping import hand_problem
from gungye_wiki.domain.log_review import why_no_ai
from gungye_wiki.domain.model import PERSON, REVIEWABLE_TABLES, VERDICT_VALUES, ApplyResult, Change, Rows, canonical_json, row_pk_tuple, says_person
from gungye_wiki.domain.pack_merge import pack_of
from gungye_wiki.domain.pack_schema import CHECKLIST_OF_A_PERSON, Pack
from gungye_wiki.domain.row_hash import FACT_TABLES, checked_by_person, compute_row_sha256, parse_row_key, refuted_by_person, refused_as_is, row_key_for_row
from gungye_wiki.domain.row_time import times_of
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.who_wrote import who_of
from gungye_wiki.domain.writer_rules import FILLED, GAP, NONE, OPEN, attrs_of, import_problem
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker
from gungye_wiki.ports.rows import Why


# The limit counts verdicts on the same row_sha256; `round` keeps growing per row.
MAX_ROUNDS_PER_CONTENT = 3


@dataclass(frozen=True)
class ReviewItem:
    row_key: str
    table: str
    row: dict[str, Any]
    evidence: list[dict[str, Any]]
    row_sha256: str
    next_round: int


def _ev_by_key(rows: Rows) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in rows.table("evidence"):
        grouped[ev["row_key"]].append(ev)
    return grouped


def _rv_by_key(rows: Rows) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rv in rows.table("review"):
        grouped[rv["row_key"]].append(rv)
    return grouped


def _rounds_on(revs: list[dict[str, Any]], row_sha256: str) -> int:
    return sum(1 for rv in revs if rv["row_sha256"] == row_sha256)


def _a_person_refuted(row_key: str) -> str:
    return (
        f"a person refuted {row_key} as it stands, so a model's review cannot pass it: only a person can, with review.py add --by-person, "
        "or the row or its evidence changes and is reviewed anew"
    )


def _refused(row_key: str, reviews: Collection[Mapping[str, Any]], row_sha256: str) -> str:
    """Why no model can pass this row as it stands."""
    if refuted_by_person(reviews, row_sha256):
        return _a_person_refuted(row_key)
    if (review := refused_as_is(reviews, row_sha256)) is None:
        return ""
    return (
        f"round {review['round']} left {row_key} {review['verdict']!r} as it stands, and asking a model again does not change that: "
        "record new evidence for it or correct the row and have it reviewed anew, or a person decides with review.py add --by-person"
    )


def _read_again(row_key: str) -> str:
    return f"Read it again{in_powershell(row_key)}: uv run scripts/review.py next --row-key {quoted(row_key)}"


def _unproven(table: str, row_key: str, evidence: Collection[dict[str, Any]], by_person: bool) -> str:
    """Why a pass does not confirm this row: a model has nothing to check a fact against that cites nothing."""
    if table not in FACT_TABLES or evidence or by_person:
        return ""
    return (
        f"{row_key} has no evidence, so a model's review cannot confirm it: record its source with record.py --evidence and "
        "have it reviewed, or a person confirms it with review.py add --by-person"
    )


def gap_fillers(rows: Rows) -> frozenset[str]:
    """Row keys of the hand-written rows that fill a gap now, or say that no candidate fits."""
    gaps = [(row_key_for_row("node", n), attrs_of(n)) for n in rows.table("node") if n["type"] == GAP]
    return frozenset(str(a["filled_by"]) if a["state"] == FILLED else key for key, a in gaps if a["state"] in (FILLED, NONE))


def partly_shown(stored: Rows, shown: Rows) -> frozenset[str]:
    """Row keys of `shown` without all of their evidence. A verdict counts for the whole of it, so nobody can give one."""
    if stored is shown:
        return frozenset()
    there = {row_pk_tuple("evidence", e) for e in shown.table("evidence")}
    cut = {str(e["row_key"]) for e in stored.table("evidence") if row_pk_tuple("evidence", e) not in there}
    return frozenset(key for key in cut if shown.get(*parse_row_key(key)) is not None)


def next_review_item(
    rows: Rows, only: Collection[str] | None = None, also_confirmed: bool = False, but: Collection[str] = (),
    *, with_evidence: bool = False,
) -> ReviewItem | None:
    """Return the next heuristic row needing review (< 3 rounds on its current content), with NO writer notes.

    `only` limits it to these row keys. `also_confirmed`: a confirmed row too, when no pass backs it as it stands.
    `but`: never one of these. `with_evidence`: skip rows that cite no evidence.
    """
    return next(
        (item for item in _open_items(rows, only, also_confirmed) if item.row_key not in but and (not with_evidence or item.evidence)),
        None,
    )


def why_not_offered(rows: Rows, row_key: str) -> str:
    """Why a heuristic row waits for no model's review, or "" when nothing stands against it."""
    try:
        table, pk = parse_row_key(row_key)
    except ValueError:
        return ""
    row = rows.get(table, pk) if table in REVIEWABLE_TABLES else None
    if row is None or row.get("confidence") != "heuristic":
        return ""
    now = compute_row_sha256(table, row, _ev_by_key(rows).get(row_key, []))
    return _refused(row_key, _rv_by_key(rows).get(row_key, []), now)


@dataclass(frozen=True)
class QueueSummary:
    total: int
    with_evidence: int
    without_evidence: int
    by_table: dict[str, int]


def review_queue_summary(
    rows: Rows, only: Collection[str] | None = None, but: Collection[str] = (), *, with_evidence: bool = False,
) -> QueueSummary:
    """Count open review items matching the filter, split by whether they carry evidence."""
    items = [item for item in _open_items(rows, only) if item.row_key not in but]
    if with_evidence:
        items = [item for item in items if item.evidence]
    with_ev = sum(1 for item in items if item.evidence)
    by_table: dict[str, int] = defaultdict(int)
    for item in items:
        by_table[item.table] += 1
    return QueueSummary(total=len(items), with_evidence=with_ev, without_evidence=len(items) - with_ev, by_table=dict(sorted(by_table.items())))


def count_review_items(rows: Rows, but: Collection[str] = ()) -> int:
    """How many rows `next_review_item` would hand out, one after another."""
    return sum(1 for item in _open_items(rows, None) if item.row_key not in but)


def _open_items(rows: Rows, only: Collection[str] | None, also_confirmed: bool = False) -> Iterator[ReviewItem]:
    return (i for i in _items(rows, only, REVIEWABLE_TABLES, also_confirmed) if only is not None or not _is_own(i.table, i.row))


def review_items(rows: Rows, table: str) -> Iterator[ReviewItem]:
    """What still needs a verdict in one table."""
    return _items(rows, None, (table,))


def _is_own(table: str, row: dict[str, Any]) -> bool:
    """The everyday words of single rows, which `words.py --review` hands out, a whole row at once."""
    return any(str(row.get(c, "")).startswith(OWN_WORDS) for c in {"term": ("concept",), "node_concept": ("concept",), "concept": ("key",)}.get(table, ()))


def _items(rows: Rows, only: Collection[str] | None, tables: Collection[str], also_confirmed: bool = False) -> Iterator[ReviewItem]:
    grades = ("heuristic", "confirmed") if also_confirmed else ("heuristic",)
    ev_map = _ev_by_key(rows)
    rv_map = _rv_by_key(rows)
    for table in sorted(tables):
        for r in rows.table(table):
            if r.get("confidence") not in grades:
                continue
            rk = row_key_for_row(table, r)
            if only is not None and rk not in only:
                continue
            evs = ev_map.get(rk, [])
            cur_sha = compute_row_sha256(table, r, evs)
            revs = sorted(rv_map.get(rk, []), key=lambda x: int(x["round"]))
            if _rounds_on(revs, cur_sha) >= MAX_ROUNDS_PER_CONTENT:
                continue
            if refused_as_is(revs, cur_sha):
                continue  # no model can pass it
            if revs and revs[-1]["verdict"] == "pass" and revs[-1]["row_sha256"] == cur_sha:
                continue
            yield ReviewItem(
                row_key=rk,
                table=table,
                row=dict(r),
                evidence=list(evs),
                row_sha256=cur_sha,
                next_round=int(revs[-1]["round"]) + 1 if revs else 1,
            )


def _plan_review_verdict(
    rows: Rows,
    pack: Pack,
    *,
    row_key: str,
    verdict: str,
    reason: str,
    evs: Sequence[dict[str, Any]],
    existing_revs: Sequence[dict[str, Any]],
    reviewed_at: str,
    expected_sha256: str | None = None,
    by_person: bool = False,
    session: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """Validate one review verdict against `rows` and return `(rev_row, '')` or `(None, error)`."""
    if verdict not in VERDICT_VALUES:
        return None, f"invalid verdict {verdict!r}; must be one of {VERDICT_VALUES}"
    if not by_person and any(says_person(p.checklist_version) for p in pack.parts or (pack,)):
        return None, CHECKLIST_OF_A_PERSON
    try:
        table, pk_parts = parse_row_key(row_key)
    except ValueError as exc:
        return None, str(exc)
    if table not in REVIEWABLE_TABLES:
        return None, f"table {table!r} is not reviewable"
    target = rows.get(table, pk_parts)
    if target is None:
        return None, f"row not found: {row_key}"

    cur_sha = compute_row_sha256(table, target, list(evs))
    if expected_sha256 and expected_sha256 != cur_sha:
        return None, (
            f"{row_key} has changed since it was read (read {expected_sha256[:12]}, now {cur_sha[:12]}); nothing was written. "
            f"{_read_again(row_key)}")

    ordered = sorted(existing_revs, key=lambda x: int(x["round"]))
    next_round = (int(ordered[-1]["round"]) + 1) if ordered else 1
    if not by_person and _rounds_on(ordered, cur_sha) >= MAX_ROUNDS_PER_CONTENT:
        return None, f"max review rounds ({MAX_ROUNDS_PER_CONTENT}) reached for {row_key} with this content"
    if verdict == "pass" and not by_person and (problem := _refused(row_key, ordered, cur_sha)):
        return None, problem
    if verdict == "refuted" and not by_person and pack.person_refutes(target.get("type")) and target.get("confidence") != "heuristic":
        return None, (
            f"{row_key} says what a person wrote, what was confirmed, or what a commit proves; in this pack only a person refutes that. "
            "Tell the user what is wrong with it, so that they decide")
    if verdict == "pass" and not by_person and (problem := import_problem(rows, pack, row_key, evs)):
        return None, problem
    if verdict == "pass" and (problem := hand_problem(rows, pack, table, target) or _unproven(table, row_key, evs, by_person)):
        return None, problem
    if verdict == "pass" and not by_person and (problem := why_no_ai(rows, table, target, evs, session)):
        return None, problem
    if verdict == "pass" and not by_person and not expected_sha256:
        return None, (
            f"a model passes only what it has read: add --sha256 with the row_sha256 of the text of {row_key} that was read. {_read_again(row_key)}")

    return {
        "row_key": row_key,
        "round": next_round,
        "verdict": verdict,
        "row_sha256": cur_sha,
        "reason": reason,
        "reviewer_checklist_version": PERSON if by_person else pack_of(pack, rows, table, target).checklist_version,
        "reviewed_at": reviewed_at,
    }, ""


def _gap_reopen_changes(
    gaps: Sequence[dict[str, Any]],
    ev_map: Mapping[str, list[dict[str, Any]]],
    row_key: str,
) -> list[Change]:
    """Reopen gaps filled or answered 'none' by a row that review just refuted."""
    reopened = [
        Change(op="upsert", table="node", row={**n, "attrs_json": canonical_json({**attrs, "state": OPEN})})
        for n in gaps
        if (attrs := attrs_of(n)).get("filled_by") == row_key and attrs["state"] == FILLED
    ]
    answered = next((n for n in gaps if row_key_for_row("node", n) == row_key), None)
    if answered is not None and attrs_of(answered)["state"] == NONE:
        reopened.append(Change(op="upsert", table="node", row=open_again(answered, refuted=True)))
        reopened += [Change(op="delete", table="evidence", row=e) for e in ev_map.get(row_key, ()) if int(e["seq"]) > 1]
    return reopened


def _apply_review_batch(
    codec: DumpCodec,
    unit: Any,
    rows: Rows,
    pack: Pack,
    check_rows: RowChecker,
    main_changes: list[Change],
    gap_changes: list[Change],
    *,
    allow_confirmed: bool,
    by_person: bool,
) -> tuple[Rows | None, str]:
    updated, result = apply_gateway_changes(
        rows, main_changes, pack, check_rows, allow_confirmed=allow_confirmed, by_person=by_person)
    if not result.ok:
        return None, result.error
    if gap_changes:
        updated, done = apply_gateway_changes(updated, gap_changes, pack, check_rows, by_tool=True)
        if not done.ok:
            return None, done.error
    by_hand = [(c.table, row_pk_tuple(c.table, c.row)) for c in main_changes if c.table == "review"]
    screened, refused = screen_changes(codec, rows, updated, unit.deletions(), by_hand)
    if refused:
        return None, "; ".join(r.format() for r in refused)
    unit.become(screened, of=unit.mark())
    if kept_refused := unit.keep(Why(by_hand=by_hand, whole=True)):
        return None, "; ".join(r.format() for r in kept_refused)
    return screened, ""


def add_review_verdict(
    codec: DumpCodec,
    clock: Clock,
    dump_dir: str,
    pack: Pack, check_rows: RowChecker,
    *,
    row_key: str,
    verdict: str,
    reason: str,
    expected_sha256: str | None = None,
    by_person: bool = False,
    session: str = "",
) -> ApplyResult:
    """Add a verdict. The limit of rounds is for models: a person can always decide. `session`: the AI session that gives it, as it is stored.

    `expected_sha256`: the hash of what was read; a row that has another one now takes no verdict. A model's pass needs it."""
    with codec.locked(dump_dir):  # nobody writes between what is read here and the verdict
        with codec.look(dump_dir) as kb:
            rows = kb.everything()
            try:
                table, pk_parts = parse_row_key(row_key)
            except ValueError as exc:
                return ApplyResult(ok=False, error=str(exc))
            evs = kb.find("evidence", row_key=row_key) if table in REVIEWABLE_TABLES and kb.get(table, pk_parts) is not None else []
            existing_revs = kb.find("review", row_key=row_key) if evs or (table in REVIEWABLE_TABLES and kb.get(table, pk_parts) is not None) else []
            rev_row, err = _plan_review_verdict(
                rows, pack, row_key=row_key, verdict=verdict, reason=reason, evs=evs,
                existing_revs=existing_revs, reviewed_at=clock.now().isoformat(),
                expected_sha256=expected_sha256, by_person=by_person, session=session,
            )
            if rev_row is None:
                return ApplyResult(ok=False, error=err)
        return record_row(codec, dump_dir, pack, check_rows, "review", rev_row, by_person=by_person)


def review_and_promote_many(
    codec: DumpCodec,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
    check_rows: RowChecker,
    items: Sequence[Mapping[str, Any]],
    *,
    by_person: bool = False,
    session: str = "",
    precheck: Callable[[Rows], list[str]] | None = None,
) -> list[str]:
    """Validate and record review verdicts, promoting every `pass`, in one dump transaction.

    All items are checked before writing: any error writes none and returns the error messages.
    """
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        if precheck is not None and (pre_errors := precheck(rows)):
            return pre_errors
        ev_map, rv_map = _ev_by_key(rows), _rv_by_key(rows)
        gaps = [n for n in rows.table("node") if n["type"] == GAP]
        now_iso = clock.now().isoformat()
        errors: list[str] = []
        main_changes: list[Change] = []
        gap_changes: list[Change] = []
        seen_keys: set[str] = set()
        for item in items:
            row_key = str(item["row_key"])
            if row_key in seen_keys:
                errors.append(f"{row_key}: duplicate verdict in one batch")
                continue
            seen_keys.add(row_key)
            verdict = str(item["verdict"])
            evs = ev_map.get(row_key, [])
            rev_row, err = _plan_review_verdict(
                rows, pack, row_key=row_key, verdict=verdict, reason=str(item["reason"]),
                evs=evs, existing_revs=rv_map.get(row_key, ()), reviewed_at=now_iso,
                expected_sha256=item.get("expected_sha256"), by_person=by_person, session=session,
            )
            if rev_row is None:
                errors.append(f"{row_key}: {err}")
                continue
            rv_map[row_key].append(rev_row)
            main_changes.append(Change("upsert", "review", rev_row))
            if verdict == "pass":
                table, pk_parts = parse_row_key(row_key)
                target = rows.get(table, pk_parts)
                if target is not None:
                    main_changes.append(Change("upsert", table, {**target, "confidence": "confirmed"}))
            elif verdict == "refuted":
                gap_changes.extend(_gap_reopen_changes(gaps, ev_map, row_key))
        if errors or not main_changes:
            return errors
        _, apply_err = _apply_review_batch(
            codec, unit, rows, pack, check_rows, main_changes, gap_changes, allow_confirmed=True, by_person=by_person)
        return [apply_err] if apply_err else []


ONE_SESSION = "note: one AI session wrote this and recorded its review: right only if a helper, such as kb-reviewer, gave the verdict"
NOT_KNOWN = "note: not known whether the AI session that wrote this also recorded its review"


def told_of_sessions(codec: DumpCodec, dump_dir: str, row_key: str) -> str:
    """What a person should know about who wrote a row and who reviewed it last, "" when it is nothing. Two tools can hide one session, and
    a helper has the number of the session that started it: so this stops nothing."""
    table, key = parse_row_key(row_key)
    with codec.look(dump_dir) as kb:
        last = max(kb.find("review", row_key=row_key), key=lambda r: int(r["round"]), default=None)
        if last is None or says_person(last["reviewer_checklist_version"]):
            return ""
        line = times_of(kb.about([(table, key)]), kb.times([row_key]), [row_key]).get(row_key, {})
    writer, reviewer = who_of(line.get("said"))
    return "" if not writer else NOT_KNOWN if not reviewer else ONE_SESSION if writer == reviewer else ""


def promote_row(
    codec: DumpCodec,
    dump_dir: str,
    pack: Pack, check_rows: RowChecker,
    row_key: str,
) -> ApplyResult:
    try:
        table, pk_parts = parse_row_key(row_key)
    except ValueError as exc:
        return ApplyResult(ok=False, error=str(exc))
    if table not in REVIEWABLE_TABLES:
        return ApplyResult(ok=False, error=f"table {table!r} is not reviewable")

    with codec.locked(dump_dir):  # nobody writes between what is read here and the promotion
        with codec.look(dump_dir) as kb:
            rows, target = kb.everything(), kb.get(table, pk_parts)
            if target is None:
                return ApplyResult(ok=False, error=f"row not found: {row_key}")

            if problem := hand_problem(rows, pack, table, target):
                return ApplyResult(ok=False, error=problem)

            evs = kb.find("evidence", row_key=row_key)
            if row_key not in checked_by_person(rows) and (problem := import_problem(rows, pack, row_key) or why_no_ai(rows, table, target, evs)):
                return ApplyResult(ok=False, error=problem)

            revs = sorted(kb.find("review", row_key=row_key), key=lambda x: int(x["round"]))
            if not revs:
                return ApplyResult(ok=False, error=f"{row_key}: no review verdict found")
            cur_sha = compute_row_sha256(table, target, evs)
            latest = revs[-1]
            if problem := _refused(row_key, revs, cur_sha):
                return ApplyResult(ok=False, error=problem)
            if latest["verdict"] != "pass":
                return ApplyResult(
                    ok=False,
                    error=f"{row_key}: latest review round {latest['round']} verdict is {latest['verdict']!r}, not 'pass'",
                )
            if latest["row_sha256"] != cur_sha:
                return ApplyResult(
                    ok=False,
                    error=f"{row_key}: row_sha256 mismatch (reviewed {latest['row_sha256'][:12]}, current {cur_sha[:12]})",
                )

            # Who passed it is looked up only for a row that cites nothing: that reads every review.
            if problem := _unproven(table, row_key, evs, not evs and row_key in checked_by_person(rows)):
                return ApplyResult(ok=False, error=problem)

            promoted = dict(target, confidence="confirmed")
        return record_row(codec, dump_dir, pack, check_rows, table, promoted, allow_confirmed=True)


@dataclass(frozen=True)
class BatchDecision:
    """One review item for batch verdict recording."""

    row_key: str
    verdict: str
    reason: str
    tried: str = ""
    expected_sha256: str | None = None


def same_origin_siblings(
    rows: Rows, row_key: str, *, limit: int = 20, ev_map: Mapping[str, list[dict[str, Any]]] | None = None,
) -> list[str]:
    """Other unconfirmed heuristic rows made by the same origin and type/rel (same source first)."""
    try:
        table, pk = parse_row_key(row_key)
    except ValueError:
        return []
    target = rows.get(table, pk)
    if target is None or table not in REVIEWABLE_TABLES:
        return []
    kind_col = "rel" if table == "edge" else "type"
    origin = str(target.get("origin") or "")
    kind = str(target.get(kind_col) or "")
    evs = _ev_by_key(rows) if ev_map is None else ev_map
    target_sources = {str(e.get("source") or "") for e in evs.get(row_key, ())}
    candidates: list[tuple[bool, str]] = []
    for row in rows.table(table):
        key = row_key_for_row(table, row)
        if key == row_key or row.get("confidence") != "heuristic":
            continue
        if str(row.get("origin") or "") != origin or str(row.get(kind_col) or "") != kind:
            continue
        row_sources = {str(e.get("source") or "") for e in evs.get(key, ())}
        candidates.append((not bool(row_sources & target_sources), key))
    candidates.sort()
    return [key for _, key in candidates[: max(0, limit)]]


def _batch_reviews_one_by_one(
    codec: DumpCodec,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
    check_rows: RowChecker,
    items: Collection[BatchDecision],
    *,
    by_person: bool,
    session: str,
) -> dict[str, Any]:
    recorded: list[str] = []
    rejected: list[dict[str, str]] = []
    refuted: list[str] = []
    for item in items:
        reason = f"[tried: {item.tried}] {item.reason}" if item.tried else item.reason
        res = add_review_verdict(
            codec, clock, dump_dir, pack, check_rows,
            row_key=item.row_key, verdict=item.verdict, reason=reason,
            expected_sha256=item.expected_sha256, by_person=by_person, session=session,
        )
        if res.ok:
            recorded.append(item.row_key)
            if item.verdict == "refuted":
                refuted.append(item.row_key)
        else:
            rejected.append({"row_key": item.row_key, "error": res.error})
    siblings: dict[str, list[str]] = {}
    if refuted:
        with codec.look(dump_dir) as kb:
            after = kb.everything()
            ev_map = _ev_by_key(after)
            for rk in refuted:
                if found := same_origin_siblings(after, rk, ev_map=ev_map):
                    siblings[rk] = found
    return {
        "total": len(items),
        "recorded": len(recorded),
        "rejected": len(rejected),
        "recorded_keys": recorded,
        "rejected_items": rejected,
        "refuted_siblings": siblings,
    }


def apply_batch_reviews(
    codec: DumpCodec,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
    check_rows: RowChecker,
    items: Collection[BatchDecision],
    *,
    by_person: bool = False,
    session: str = "",
) -> dict[str, Any]:
    """Record many review verdicts in one dump transaction, falling back per item only if screening rejects the batch."""
    recorded: list[str] = []
    rejected: list[dict[str, str]] = []
    refuted: list[str] = []
    main_changes: list[Change] = []
    gap_changes: list[Change] = []
    after: Rows | None = None
    ev_map: dict[str, list[dict[str, Any]]] = {}
    batch_err = ""
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        ev_map, rv_map = _ev_by_key(rows), _rv_by_key(rows)
        gaps = [n for n in rows.table("node") if n["type"] == GAP]
        now_iso = clock.now().isoformat()
        for item in items:
            reason = f"[tried: {item.tried}] {item.reason}" if item.tried else item.reason
            rev_row, err = _plan_review_verdict(
                rows, pack, row_key=item.row_key, verdict=item.verdict, reason=reason,
                evs=ev_map.get(item.row_key, ()), existing_revs=rv_map.get(item.row_key, ()),
                reviewed_at=now_iso, expected_sha256=item.expected_sha256,
                by_person=by_person, session=session,
            )
            if rev_row is None:
                rejected.append({"row_key": item.row_key, "error": err})
                continue
            rv_map[item.row_key].append(rev_row)
            main_changes.append(Change("upsert", "review", rev_row))
            recorded.append(item.row_key)
            if item.verdict == "refuted":
                refuted.append(item.row_key)
                gap_changes.extend(_gap_reopen_changes(gaps, ev_map, item.row_key))
        if main_changes:
            after, batch_err = _apply_review_batch(
                codec, unit, rows, pack, check_rows, main_changes, gap_changes,
                allow_confirmed=False, by_person=by_person,
            )
    if batch_err:
        return _batch_reviews_one_by_one(
            codec, clock, dump_dir, pack, check_rows, items, by_person=by_person, session=session)
    siblings: dict[str, list[str]] = {}
    if refuted and after is not None:
        after_ev = _ev_by_key(after)
        for rk in refuted:
            if found := same_origin_siblings(after, rk, ev_map=after_ev):
                siblings[rk] = found
    return {
        "total": len(items),
        "recorded": len(recorded),
        "rejected": len(rejected),
        "recorded_keys": recorded,
        "rejected_items": rejected,
        "refuted_siblings": siblings,
    }
