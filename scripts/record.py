"""CLI: uv run scripts/record.py TABLE --json '{...}' [--evidence PLACE ...] [--gap ID] [--kb DIR]
     uv run scripts/record.py none --gap ID --evidence PLACE [--kb DIR]   (the call means none of the listed candidates)
     uv run scripts/record.py show --row ROW_KEY [--kb DIR]   (a stored row as one line, to change and give back as --json)

PLACE is <source>:<path>:<line> or <source>:<path>:<first>-<last> in code, and
<source>:<document>:<heading> in documents (#2 behind it: its second paragraph).
A ticket, page or screen is cited whole: <source>:<number or name>, as in tickets:SHOP-7.
The place exactly as an answer prints it is taken for every kind of source. Commit and hash are worked out from the pushed state.

A decision has a state in its attrs_json. Name a role, not a person:
  open:  {"state": "open", "question": "...", "owner": "<role that decides>", "default": "<what is used until then, or none>"}
  valid: {"state": "valid", "decided_on": "YYYY-MM-DD", "decided_by": "<role>"} with --evidence that quotes it
A new decision replaces an old one by an edge with the relation `replaces`; the old row stays as it is."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("record")  # before an import that such a Python cannot do

from kagkit.domain.redaction import mask_tree, mask_values  # noqa: E402
from kagkit.domain.decision import decision_types, named_by_mail  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.fitting_relations import fitting  # noqa: E402
from kagkit.domain.keyword_choice import Limits  # noqa: E402
from kagkit.domain.model import JSON_COLUMNS, TABLE_SPECS, Change, DriftStatus, normalize_row  # noqa: E402
from kagkit.domain.node_id import evidence_by_key  # noqa: E402
from kagkit.domain.removal import PURGED  # noqa: E402
from kagkit.domain.repository import REPOSITORY, repository_in  # noqa: E402
from kagkit.domain.row_hash import parse_row_key, row_key_for_row  # noqa: E402
from kagkit.domain.shell_words import in_powershell, quoted  # noqa: E402
from kagkit.domain.writer_rules import attrs_of, fills_no_gap  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, make_vcs_by_kind, named_row, packs_that_know  # noqa: E402

if TYPE_CHECKING:
    from scripts._wiring import KBContext


def _chunk_kind(ctx, source: str) -> str:
    rows = ctx.codec.read(str(ctx.dump_dir)).table("source")
    return next((str(r["kind"]) for r in rows if r["name"] == source), "")


def _cited(ctx, values: list[str]) -> list[dict]:
    """The evidence rows of --evidence; ValueError when one cannot be cited or is not what the source says now."""
    from kagkit.application.cite_uc import evidence_at

    if not values:
        return []
    adapters = make_evidence_adapters(ctx.kb_dir)
    found = evidence_at(values, ctx.codec.read(str(ctx.dump_dir)), ctx.pack, ctx.fs, str(ctx.kb_dir), adapters)
    for ev in found:
        normalize_row("evidence", {"row_key": "node:_check", "seq": int(ev.get("seq", 1)), **{
            k: ev[k] for k in ("kind", "source", "locator_json", "anchor_json")}})
    return found


def _masked_fields(row: dict) -> list[str]:
    """Names of the fields that an output would mask, never their values."""
    found = []
    for name, value in mask_tree(row).items():
        if value == row[name]:
            continue
        attrs = json.loads(row[name]) if name in JSON_COLUMNS else None
        inner = [f"{name}.{k}" for k, v in mask_tree(attrs).items() if v != attrs[k]] if isinstance(attrs, dict) else []
        found += [mask_values(n) for n in inner] or [name]
    return found


def _replaced(ctx: KBContext, table: str, row: dict[str, Any], numbers: list[int]) -> tuple[list[Change], str]:
    """The deletions that --instead-of asks for; a piece that may stand refuses all of them."""
    from kagkit.application.changed_evidence_uc import NO_LONGER_STANDS, compare

    rows = ctx.codec.read(str(ctx.dump_dir))
    key = row_key_for_row(table, normalize_row(table, row))
    stored = {int(e["seq"]): e for e in rows.table("evidence") if e["row_key"] == key}
    adapters = make_evidence_adapters(ctx.kb_dir)
    gone = []
    for seq in dict.fromkeys(numbers):
        if seq not in stored:
            has = ", ".join(str(n) for n in sorted(stored)) or "none"
            return [], f"--instead-of: {key} has no evidence with number {seq}; it has: {has}"
        found = compare(ctx.fs, rows, ctx.pack, adapters, stored[seq], kb_dir=str(ctx.kb_dir)).drift
        if found.status == DriftStatus.UNCHECKED:
            return [], f"--instead-of: piece {seq} cannot be compared with its source, so it stays ({found.detail})"
        if found.status not in NO_LONGER_STANDS:
            return [], f"--instead-of: piece {seq} still says what was cited, so it stays ({found.status.value})"
        gone.append(Change("delete", "evidence", stored[seq]))
    return gone, ""


def _show(key: str, kb: str) -> int:
    try:
        ctx = load_kb_context(kb, sources="skip")
        if (key := named_row(ctx, key, key=True)) is None:
            return 0
        table, pk = parse_row_key(key)
        row = ctx.codec.read(str(ctx.dump_dir)).get(table, pk)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record show {exc}", file=sys.stderr)
        return 1
    if row is None:
        print(f"FAIL record show row not found: {key}", file=sys.stderr)
        return 1
    if "confidence" in row:
        row = {**row, "confidence": "heuristic"}  # a row is written unconfirmed, and confirmed by a review
    if hidden := _masked_fields(row):
        # Given back, the mask would be stored in place of the value.
        print(f"FAIL record show nothing printed: {', '.join(hidden)} of this row would be masked, so what is printed could not be"
              " given back; write the whole row by hand with record.py --json, without that value", file=sys.stderr)
        return 1
    print(json.dumps(row, ensure_ascii=False))
    return 0


def _joining(ctx: KBContext, ends: list[tuple[str, str]]) -> list[str]:
    """The relations that fit these two, each a type and what to write in the row."""
    return fitting(ctx.pack, *ends) or [f"no relation joins {' and '.join(kind for kind, _ in ends)} in the packs of this KB"]


def _between(ctx: KBContext, ends: list[str]) -> list[str]:
    """The same for two items or types as they are asked for. Items are looked up by key. ValueError: one is neither."""
    ids = [end for end in ends if end not in ctx.pack.node_types]
    if ids and ctx.store.fingerprint() != compute_fingerprint(ctx.pack.raw_fingerprint, ctx.codec.fingerprint(str(ctx.dump_dir))):
        raise ValueError("the items are looked up in the built KB, which is older than what is recorded; "
                         f"run: uv run scripts/build.py --kb {quoted(str(ctx.kb_dir))}, or give the two types in place of the ids")
    kinds = {str(n["id"]): str(n["type"]) for n in ctx.store.neighbours(ids, depth=0)[0]}
    for end in ids:
        if end not in kinds:
            raise ValueError(f"{end!r} is no item of this KB and no type of its packs{packs_that_know('node_types', end)}")
    return _joining(ctx, [(kinds.get(end, end), end) for end in ends])


def _relations_for(ctx: KBContext, table: str, row: dict[str, Any]) -> str:
    """For a relation that is unknown or does not join these two: those that do."""
    if table != "edge":
        return ""
    ends = [str(row.get("src")), str(row.get("dst"))]
    # The write that was refused has read these rows already; the built KB may not hold them yet.
    kinds = {str(n["id"]): str(n["type"]) for n in ctx.codec.read_table(str(ctx.dump_dir), "node") if n["id"] in ends}
    rel = ctx.pack.rels.get(str(row.get("rel")))
    if not all(end in kinds for end in ends) or (rel and rel.allows(kinds[ends[0]], kinds[ends[1]])):
        return ""
    return "\nBetween these two:\n" + "\n".join(f"  {line}" for line in _joining(ctx, [(kinds[end], end) for end in ends]))


def _pack_for(ctx: KBContext, table: str, row: dict[str, Any]) -> str:
    """For a type or a relation that no pack of the KB has."""
    part, column = {"node": ("node_types", "type"), "edge": ("rels", "rel")}.get(table, ("", ""))
    key = str(row.get(column) or "")
    return packs_that_know(part, key) if key and key not in getattr(ctx.pack, part) else ""


def _deleted_ends(ctx: KBContext, table: str, row: dict[str, Any]) -> str:
    """For a row that names a node which is not there, because it was deleted."""
    named = {f"node:{row.get(c)}" for c in {"edge": ("src", "dst"), "node_concept": ("node_id",), "chunk_node": ("node_id",)}.get(table, ())}
    deletions = ctx.codec.load(str(ctx.dump_dir)).deletions
    return "".join(
        f"; {key} was deleted" + (" for good" if deletions.status(key) == PURGED else f"{in_powershell(key)}: uv run scripts/restore.py {quoted(key)} brings it back")
        for key in sorted(named & deletions.keys()))


def _none_fits(gap_id: str, kb: str, values: list[str], argv: list[str] | None) -> int:
    from kagkit.application.evidence_gate_uc import stale_evidence
    from kagkit.application.gap_uc import prepare_none
    from kagkit.application.gateway import record_none

    try:
        ctx = load_kb_context(kb, sources="read")
        if (gap_id := named_row(ctx, gap_id, ("record.py", argv))) is None:
            return 2
        evidence = _cited(ctx, values)
        if stale := stale_evidence(
            ctx.fs, ctx.codec, ctx.pack, make_evidence_adapters(ctx.kb_dir), evidence,
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir),
        ):
            raise ValueError("; ".join(stale))
        among, found, problem = prepare_none(
            ctx.fs, ctx.codec.read(str(ctx.dump_dir)), ctx.pack, make_vcs_by_kind()["code"],
            make_evidence_adapters(ctx.kb_dir)["code"], str(ctx.kb_dir), gap_id, evidence,
        )
        if not problem:
            done = record_none(ctx.codec, str(ctx.dump_dir), ctx.pack, gap_id, among, found)
            problem = "" if done.ok else done.error
    except Exception as exc:  # noqa: BLE001
        problem = str(exc)
    if problem:
        print(f"FAIL record {problem}", file=sys.stderr)
        return 1
    print(f"ok record none of {len(among)} candidate(s) for {gap_id}")
    return 0


def _brings_an_address(ctx, row: dict) -> bool:
    """Whether the row names a repository that the stored one does not: only a look at the folder and its server may."""
    stored = next((s for s in ctx.codec.read_table(str(ctx.dump_dir), "source") if s["name"] == row["name"]), {})
    given = repository_in(row)
    return bool(given) and given != repository_in(stored)


@closes_snapshots("record")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write a validated row through the gateway.",
        epilog=(__doc__ or "").partition("\n\n")[2], formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("table", help="Target table name; `none`: the call of --gap means none of its candidates; `show`: print --row; `relations`: those that join --between")
    parser.add_argument("--between", nargs=2, default=None, metavar=("A", "B"), help="With relations: two items or types")
    parser.add_argument("--row", default="", metavar="ROW_KEY", help="With show: the stored row to print, as `edge:<src>|calls|<dst>`")
    parser.add_argument("--json", dest="row_json", default=None, help="Row data as JSON object")
    parser.add_argument(
        "--evidence",
        dest="places",
        action="append",
        default=[],
        metavar="PLACE",
        help="What the row rests on; may be given more than once. Also takes evidence rows as JSON",
    )
    parser.add_argument(
        "--gap", default="", metavar="GAP_ID", help="The open gap this row fills (relations that tools write need one)"
    )
    parser.add_argument(
        "--instead-of", action="append", type=int, default=[], metavar="SEQ",
        help="With --evidence, for node and edge: the stored piece with this number goes; only one that is changed or gone",
    )
    parser.add_argument("--keywords", default="", help="With node: keywords of the row, separated by ','")
    parser.add_argument(
        "--new-keyword", default="", metavar="JSON",
        help='With node: {"key", "words", "from", "reason"} of a keyword that is not there yet')
    add_kb_option(parser)
    args = parser.parse_args(argv)
    if (args.keywords or args.new_keyword) and args.table != "node":
        parser.error("--keywords and --new-keyword go with node")

    from kagkit.application.base_uc import binding_evidence, binding_problem
    from kagkit.application.evidence_gate_uc import stale_evidence
    from kagkit.application.gap_uc import prepare_call_fill
    from kagkit.application.gateway import record_row
    from kagkit.application.proof_uc import CitedCode, host_problem, kept_call_problem
    from kagkit.application.keywords_uc import given_when_saved, words_leading_nowhere

    if args.instead_of and (args.table not in ("node", "edge") or not args.places):
        parser.error("--instead-of goes with --evidence, for node and edge")

    if args.table == "show":
        if not args.row or args.gap or args.row_json or args.places:
            parser.error("show takes --row and nothing else")
        return _show(args.row, args.kb)
    if args.row:
        parser.error("--row belongs to show")
    if (args.table == "relations") != (args.between is not None):
        parser.error("relations takes --between A B, and nothing else does")
    if args.table == "relations":
        try:
            print("\n".join(_between(load_kb_context(args.kb, sources="skip"), args.between)))
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL record relations {exc}", file=sys.stderr)
            return 1
        return 0
    if args.table == "none":
        if not args.gap or args.row_json:
            parser.error("none takes --gap, --evidence and no row")
        return _none_fits(args.gap, args.kb, args.places, argv)
    if args.row_json is None:
        parser.error("--json is required")
    if args.table == "review":
        print("FAIL record a verdict is not written here: uv run scripts/review.py add --row-key <row key> --verdict <pass|refuted|unresolved> --reason <why>",
              file=sys.stderr)
        return 2
    if args.table == "schema_migration":
        print("FAIL record which steps of the pack were applied is written only by scripts/migrate.py", file=sys.stderr)
        return 2
    if args.table not in TABLE_SPECS:
        print(f"FAIL record unknown table: {args.table}", file=sys.stderr)
        return 2

    try:
        row_data = json.loads(args.row_json)
        if not isinstance(row_data, dict):
            raise ValueError("--json must be a JSON object")
    except ValueError as exc:
        print(f"FAIL record invalid JSON: {exc}", file=sys.stderr)
        return 2

    try:
        normalize_row(args.table, row_data)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"FAIL record invalid row for {args.table}: {exc}", file=sys.stderr)
        return 2

    try:
        ctx = load_kb_context(args.kb, sources="read" if args.places or args.gap or args.table == "chunk" else "skip")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record {exc}", file=sys.stderr)
        return 1

    if args.table == "source" and _brings_an_address(ctx, normalize_row("source", row_data)):
        name = str(row_data["name"])
        print(f"FAIL record {REPOSITORY!r} may not stand in settings_json: it is read from the folder. When the source is registered{in_powershell(name)}: "
              f"uv run scripts/add_source.py {quoted(name)} --address", file=sys.stderr)
        return 2

    try:
        ev_list = _cited(ctx, args.places) or None
    except (ValueError, KeyError, TypeError) as exc:
        print(f"FAIL record invalid --evidence: {exc}", file=sys.stderr)
        return 2

    found: list[Change] = []
    unproven = ""
    if args.gap:
        if (gap := named_row(ctx, args.gap, ("record.py", argv))) is None:
            return 2
        args.gap = gap
        rows = ctx.codec.read(str(ctx.dump_dir))
        vcs, adapter = make_vcs_by_kind()["code"], make_evidence_adapters(ctx.kb_dir)["code"]
        try:
            found, problem = prepare_call_fill(
                ctx.fs, rows, ctx.pack, vcs, adapter, str(ctx.kb_dir), args.gap, row_data, ev_list or [],
            )
            if args.table == "node" and row_data.get("type") == "binding" and not problem:
                stated = binding_evidence(ctx.fs, rows, vcs, adapter, str(ctx.kb_dir), row_data)
                ev_list = [*(ev_list or []), *stated] or None
                cited = [*(ev_list or []), *(e for e in rows.table("evidence") if e["row_key"] == f"node:{row_data.get('id')}")]
                host = host_problem(row_data, cited, CitedCode(ctx.fs, rows, ctx.pack, adapter, str(ctx.kb_dir)))
                unproven = binding_problem(ctx.fs, rows, str(ctx.kb_dir), row_data, host=host)
        except (RuntimeError, OSError) as exc:
            problem = str(exc)
        if problem:
            print(f"FAIL record {problem}", file=sys.stderr)
            return 1

    elif args.table == "edge" and ev_list and row_data.get("rel") == "calls" and row_data.get("origin") == "agent":
        rows = ctx.codec.read(str(ctx.dump_dir))
        if fills_no_gap(rows, ctx.pack, normalize_row("edge", row_data)):
            code = CitedCode(ctx.fs, rows, ctx.pack, make_evidence_adapters(ctx.kb_dir)["code"], str(ctx.kb_dir))
            if problem := kept_call_problem(row_data, ev_list, evidence_by_key(rows), code):
                print(f"FAIL record {problem}", file=sys.stderr)
                return 1
            # What it cited before may have changed since: a review could never pass it.
            old = [e for e in rows.table("evidence") if e["row_key"] == row_key_for_row("edge", row_data)]
            found = [Change("delete", "evidence", e) for e in old if stale_evidence(
                ctx.fs, ctx.codec, ctx.pack, make_evidence_adapters(ctx.kb_dir), [e], kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir))]

    if args.instead_of:
        replaced, problem = _replaced(ctx, args.table, row_data, args.instead_of)
        if problem:
            print(f"FAIL record {mask_values(problem)}", file=sys.stderr)
            return 1
        found = [*found, *(c for c in replaced if c.row not in [known.row for known in found])]

    claims = list(ev_list or []) + ([row_data] if args.table == "chunk" else [])
    if claims:
        evidence = [
            dict(c, kind=c.get("kind") or _chunk_kind(ctx, str(c.get("source"))))
            for c in claims
        ]
        problems = stale_evidence(
            ctx.fs, ctx.codec, ctx.pack, make_evidence_adapters(ctx.kb_dir), evidence,
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir),
        )
        if problems:
            for problem in problems:
                print(f"FAIL record {problem}", file=sys.stderr)
            return 1

    also: list[Change] = []
    if args.keywords or args.new_keyword:
        try:
            new = json.loads(args.new_keyword) if args.new_keyword else None
            if args.new_keyword and not isinstance(new, dict):
                raise ValueError("--new-keyword must be an object")
            also, problem = given_when_saved(
                ctx.codec.read(str(ctx.dump_dir)), row_data, args.keywords, new, limits=Limits())
        except ValueError as exc:
            problem = str(exc)
        if problem:
            print(f"FAIL record {mask_values(problem)}", file=sys.stderr)
            return 1

    try:
        res = record_row(
            ctx.codec,
            str(ctx.dump_dir),
            ctx.pack,
            args.table,
            row_data,
            ev_list,
            gap_id=args.gap,
            found=found,
            also=also,
        )
    except ValueError as exc:  # such as a row that was deleted: the message names restore.py
        print(f"FAIL record {mask_values(str(exc))}", file=sys.stderr)
        return 1
    if not res.ok:
        print(f"FAIL record {mask_values(res.error)}{_deleted_ends(ctx, args.table, row_data)}{_pack_for(ctx, args.table, row_data)}{_relations_for(ctx, args.table, row_data)}", file=sys.stderr)
        return 1
    print(f"ok record {args.table} applied={res.applied}")
    if args.table == "node" and not also:
        lost = words_leading_nowhere(ctx.codec.read(str(ctx.dump_dir)), normalize_row("node", row_data), Limits())
        if lost:
            print(f"note record words of the name that lead to no keyword: {mask_values(', '.join(lost))}")
    if args.table == "node" and row_data.get("type") in decision_types(ctx.pack):
        for name in named_by_mail(attrs_of(normalize_row("node", row_data))):
            print(f"note record {name} looks like an e-mail address; write a role (for example \"product owner\") instead")
    if unproven:
        print(f"note record promote.py will refuse this binding: {unproven}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
