"""CLI: uv run scripts/record.py TABLE --json '{...}' [--evidence PLACE ...] [--gap ID] [--kb DIR]
     uv run scripts/record.py none --gap ID --evidence PLACE [--kb DIR]   (the call means none of the listed candidates)
     uv run scripts/record.py show --row ROW_KEY [--kb DIR]   (a stored row as one line, to change and give back as --json)
     uv run scripts/record.py many --file FILE [--kb DIR]   (many rows at once: all are written, or none)

FILE has one JSON object on each line: {"table": "node", "row": {...}, "evidence": ["PLACE", ...]}; where a single call
takes them also "gap", "instead_of" (a list of numbers), "keywords", "new_keyword", "say", "reason", "ask" and "alone".
A line sees the lines before it, so an item comes before the relation that names it. A source is registered on its own,
before the rows that cite it.

A new item written by hand is stored only linked: with a relation (--to, --from, or in --file a line of table edge) or a
reason why it has none (--alone), the words people use (--say), and a question that finds it first (--ask). Else nothing
is written, and what to add is said. Exit code 2: one of these is missing. Exit code 6: another row came first for the
question. Exit code 7: it is stored and comes first once a review has passed its words; hand them to kb-reviewer, not to
yourself. An item that is stored already is written again as before, with a note of what it lacks; after exit 6 it stays.
A row that fills a gap (--gap) needs none of this.
When its words are those of an older item, say which it is: --merge-into (the same), --replaces, or --reason (both).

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
import contextlib
import io
import json
import sys
from collections import Counter
from pathlib import Path
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("record", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.domain.redaction import mask_tree, mask_values  # noqa: E402
from gungye_wiki.domain.relation_values import VALUES_OF_RELATIONS  # noqa: E402
from gungye_wiki.domain.alignment import content_words, squeeze  # noqa: E402
from gungye_wiki.domain.decision import decision_types, named_by_mail, older_notes  # noqa: E402
from gungye_wiki.domain.derived import compute_fingerprint  # noqa: E402
from gungye_wiki.domain.fitting_relations import fitting  # noqa: E402
from gungye_wiki.domain.keyword_choice import Limits  # noqa: E402
from gungye_wiki.domain.faults import in_words  # noqa: E402
from gungye_wiki.application.mask_uc import masked_said  # noqa: E402
from gungye_wiki.adapters.evidence.media_adapter import media_evidence_adapter  # noqa: E402
from gungye_wiki.application.ops_branch_uc import measurement_problem  # noqa: E402
from gungye_wiki.domain.model import JSON_COLUMNS, TABLE_SPECS, Change, DriftStatus, Locator, Rows, normalize_row, row_pk_tuple  # noqa: E402
from gungye_wiki.domain.node_id import new_id, source_of  # noqa: E402
from gungye_wiki.domain.ops_facts import CONNECTION_SECRET_MESSAGE, find_connection_secret, idea_problem  # noqa: E402
from gungye_wiki.domain.removal import PURGED  # noqa: E402
from gungye_wiki.domain.repository import REPOSITORY, repository_in  # noqa: E402
from gungye_wiki.domain.row_hash import parse_row_key, row_key_for_row  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import has_control, one_line  # noqa: E402
from gungye_wiki.domain.writer_rules import attrs_of, fills_no_gap, model_definition  # noqa: E402
from scripts._copies import tell_cleared  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_code_analyzers, make_evidence_adapters, make_vcs_by_kind, named_row, packs_that_know, tell_personal  # noqa: E402

if TYPE_CHECKING:
    from gungye_wiki.application.gateway import Batch
    from gungye_wiki.application.proof_uc import CitedCode
    from gungye_wiki.ports.rows import Change as Unit
    from gungye_wiki.ports.rows import Look
    from scripts._wiring import KBContext


CITES_BY_ITSELF = ("chunk", "evidence")  # tables whose row is a cited place: it is compared with the original


class _Refused(Exception):
    """Why a row is not written: what to print, a line for each, and the exit code of a single call."""

    def __init__(self, *said: str, code: int = 1) -> None:
        super().__init__(*said)
        self.code = code


def _has_connection_secret(value: Any) -> bool:
    pending = [(value, False)]
    while pending:
        item, endpoint = pending.pop()
        if isinstance(item, str):
            if item.lstrip().startswith(("{", "[")):
                try:
                    decoded = json.loads(item)
                except (ValueError, RecursionError):
                    pass
                else:
                    pending.append((decoded, endpoint))
                    continue
            if find_connection_secret(item, allow_password_only=endpoint):
                return True
        elif isinstance(item, dict):
            pending.extend((key, False) for key in item)
            pending.extend((part, endpoint or key == "endpoint_env") for key, part in item.items())
        elif isinstance(item, (list, tuple)):
            pending.extend((part, endpoint) for part in item)
    return False


def _media_row(ctx: KBContext, rows: Rows, row: dict[str, Any]) -> dict[str, Any] | None:
    from gungye_wiki.application.sources import resolve_source

    raw = rows.get("source", (str(row.get("source")),))
    if raw is None or ctx.pack.adapter_of(str(raw["kind"])) != "media":
        if ctx.pack.adapter_of(str(row.get("kind"))) == "media":
            raise ValueError("미디어 근거에는 등록한 미디어 원본이 필요합니다.")
        return None
    if row.get("kind") not in (None, "", raw["kind"]):
        raise ValueError("미디어 근거 유형은 등록한 원본과 같아야 합니다.")
    adapter = media_evidence_adapter()
    raw_place = row["locator_json"]
    place = raw_place if isinstance(raw_place, dict) else json.loads(raw_place)
    if not isinstance(place, dict) or not isinstance(place.get("url"), str):
        raise ValueError("미디어 근거에 URL이 필요합니다.")
    loc = adapter.normalize(Locator("media", place))
    source = resolve_source(raw, str(ctx.kb_dir), ctx.fs)
    return {**row, "kind": raw["kind"], "locator_json": loc.to_json(), "anchor_json": adapter.anchor(source, loc).to_json()}


def _evidence_spelling(ctx: KBContext, rows: Rows, value: str) -> str:
    source, _, place = value.strip().partition(":")
    raw = rows.get("source", (source,))
    if raw is not None and ctx.pack.adapter_of(str(raw["kind"])) == "media":
        return json.dumps({"source": source, "locator_json": media_evidence_adapter().parse(place).data})
    return value


def _cited_in(ctx: KBContext, rows: Rows, values: list[str]) -> list[dict]:
    """The evidence rows of --evidence; ValueError when one cannot be cited or is not what the source says now."""
    from gungye_wiki.application.cite_uc import evidence_at
    from gungye_wiki.application.sources import local_only_citations, own_sources, resolve_source

    if not values:
        return []
    adapters = {**make_evidence_adapters(ctx.kb_dir), "media": media_evidence_adapter()}
    spelled = [_evidence_spelling(ctx, rows, value) for value in values]
    found = evidence_at(spelled, rows, ctx.pack, ctx.fs, str(ctx.kb_dir), adapters)
    found = [_media_row(ctx, rows, row) or row for row in found]
    for ev in found:
        normalize_row("evidence", {"row_key": "node:_check", "seq": int(ev.get("seq", 1)), **{
            k: ev[k] for k in ("kind", "source", "locator_json", "anchor_json")}})
    names = {ev["source"] for ev in found if ctx.pack.adapter_of(ev["kind"]) == "code"}
    if names:
        sources = {raw["name"]: resolve_source(raw, str(ctx.kb_dir), ctx.fs)
                   for raw in own_sources(rows.table("source")) if raw["name"] in names}
        for note in local_only_citations(found, sources, make_vcs_by_kind(offline=True)["code"], enforce=True):
            print(f"note record {mask_values(note, words=True)}", file=sys.stderr)
    return found


def _cited(ctx: KBContext, values: list[str]) -> list[dict]:
    """The same from what is stored. A source whose pieces are older than a place asked for is read again, once."""
    from gungye_wiki.application.cite_uc import NotInDocument

    read: set[str] = set()
    while values:
        try:
            with ctx.codec.look(str(ctx.dump_dir)) as seen:
                return _cited_in(ctx, seen.everything(), values)
        except NotInDocument as exc:
            if exc.source in read:
                raise
            read.add(exc.source)
            _read_again(ctx, exc.source)
    return []


def _read_again(ctx: KBContext, source: str) -> None:
    """What `update` does for this source, told in notes. ValueError: it cannot be read now."""
    from gungye_wiki.application.cite_uc import read_again

    done = read_again(
        source, ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir),
    )
    print(f"note record source {mask_values(source, words=True)!r} was read again, because a place asked for is not in the pieces read last")
    for entry in done.refused:
        print(f"note record {one_line(mask_values(entry.format(), words=True))}")
    tell_personal(done.personal)
    tell_cleared(ctx, "record", done.gone, done.held)


def _masked_fields(row: dict) -> list[str]:
    """Names of the fields that an output would mask, never their values."""
    found = []
    for name, value in mask_tree(row).items():
        if value == row[name]:
            continue
        attrs = json.loads(row[name]) if name in JSON_COLUMNS else None
        inner = [f"{name}.{k}" for k, v in mask_tree(attrs).items() if v != attrs[k]] if isinstance(attrs, dict) else []
        found += [mask_values(n, words=True) for n in inner] or [name]
    return found


def _replaced(ctx: KBContext, rows: Rows, table: str, row: dict[str, Any], numbers: list[int]) -> tuple[list[Change], str]:
    """The deletions that --instead-of asks for; a piece that may stand refuses all of them."""
    from gungye_wiki.application.changed_evidence_uc import NO_LONGER_STANDS, compare

    key = row_key_for_row(table, normalize_row(table, row))
    stored = {int(e["seq"]): e for e in rows.find("evidence", row_key=key)}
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
        if (found := named_row(ctx, key, key=True)) is None:
            return 0
        key = found
        table, pk = parse_row_key(key)
        with ctx.codec.look(str(ctx.dump_dir), table) as seen:
            row = seen.get(table, pk)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record show {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1
    if row is None:
        print(f"FAIL record show row not found: {mask_values(key, words=True)}", file=sys.stderr)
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
    return fitting(ctx.pack, *ends, values=ctx.cfg.codec in VALUES_OF_RELATIONS) or [f"no relation joins {' and '.join(kind for kind, _ in ends)} in the packs of this KB"]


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


def _relations_for(ctx: KBContext, seen: Look | Batch, table: str, row: dict[str, Any]) -> str:
    """For a relation that is unknown or does not join these two: those that do."""
    if table != "edge":
        return ""
    ends = [str(row.get("src")), str(row.get("dst"))]
    # From the rows the write was refused with; the built KB may not hold them yet.
    kinds = {str(n["id"]): str(n["type"]) for n in seen.find("node", id=ends)}
    rel = ctx.pack.rels.get(str(row.get("rel")))
    if not all(end in kinds for end in ends) or (rel and rel.allows(kinds[ends[0]], kinds[ends[1]])):
        return ""
    return "\nBetween these two:\n" + "\n".join(f"  {line}" for line in _joining(ctx, [(kinds[end], end) for end in ends]))


def _pack_for(ctx: KBContext, table: str, row: dict[str, Any]) -> str:
    """For a type or a relation that no pack of the KB has."""
    part, column = {"node": ("node_types", "type"), "edge": ("rels", "rel")}.get(table, ("", ""))
    key = str(row.get(column) or "")
    return packs_that_know(part, key) if key and key not in getattr(ctx.pack, part) else ""


def _deleted_ends(seen: Look | Batch, table: str, row: dict[str, Any]) -> str:
    """For a row that names a node which is not there, because it was deleted."""
    named = {f"node:{row.get(c)}" for c in {"edge": ("src", "dst"), "node_concept": ("node_id",), "chunk_node": ("node_id",)}.get(table, ())}
    deletions = seen.deletions()
    return "".join(
        f"; {key} was deleted" + (" for good" if deletions.status(key) == PURGED else f"{in_powershell(key)}: uv run scripts/restore.py {quoted(key)} brings it back")
        for key in sorted(named & deletions.keys()))


def _with_hints(ctx: KBContext, seen: Look | Batch, error: str, table: str, row: dict[str, Any]) -> str:
    """Why the row was refused, and what helps."""
    hints = _deleted_ends(seen, table, row) + _pack_for(ctx, table, row) + _relations_for(ctx, seen, table, row)
    return mask_values(error + hints, words=True)


def _none_fits(gap_id: str, kb: str, values: list[str], argv: list[str] | None) -> int:
    from gungye_wiki.application.evidence_gate_uc import stale_items
    from gungye_wiki.application.gap_uc import prepare_none
    from gungye_wiki.application.gateway import record_none
    from gungye_wiki.application.screen_gaps_uc import prepare_no_screen, screen_of

    try:
        ctx = load_kb_context(kb, sources="read")
        if (named := named_row(ctx, gap_id, ("record.py", argv))) is None:
            return 2
        gap_id = named
        evidence, adapters = _cited(ctx, values), make_evidence_adapters(ctx.kb_dir)
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            rows = seen.everything()
            if stale := stale_items(ctx.fs, rows, ctx.pack, adapters, evidence, kb_dir=str(ctx.kb_dir)):
                raise ValueError("; ".join(said for _, said in stale))
            among, found, problem = prepare_no_screen(rows, ctx.pack, gap_id, evidence) if screen_of(gap_id) else prepare_none(
                ctx.fs, rows, ctx.pack, make_vcs_by_kind()["code"], adapters["code"], str(ctx.kb_dir), gap_id, evidence)
        if not problem:
            done = record_none(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, gap_id, among, found)
            problem = "" if done.ok else done.error
        said = f"ok record none of {len(among)} candidate(s) for {gap_id}"
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record {mask_values(str(exc) or type(exc).__name__, words=True)}", file=sys.stderr)
        return 1
    if problem:
        print(f"FAIL record {mask_values(problem, words=True)}", file=sys.stderr)
        return 1
    print(said)
    return _told(ctx, 0)


def _unwritable(table: str, row: Any) -> str:
    """Why this table and row are refused whatever the knowledge base holds, or ''."""
    if table == "review":
        return "a verdict is not written here: uv run scripts/review.py next --row-key <row key> prints the row and the command for the verdict"
    if table == "schema_migration":
        return "which steps of the pack were applied is written only by scripts/migrate.py"
    if table not in TABLE_SPECS:
        return f"unknown table: {table}"
    if not isinstance(row, dict):
        return "invalid JSON: --json must be a JSON object"
    try:
        normalize_row(table, row)
        if table == "node" and row.get("type") == "idea":
            return idea_problem(attrs_of(row))
        if table == "node" and row.get("type") == "measurement":
            return measurement_problem(attrs_of(row))
    except (ValueError, KeyError, TypeError) as exc:
        return f"invalid row for {table}: {mask_values(str(exc), words=True)}"
    return ""


# What a line of --file may hold beside its table and row, with the option of a single call that it stands for.
_LINE_PARTS = {"evidence": list, "gap": str, "name": str, "instead_of": list, "keywords": str, "new_keyword": dict,
               "say": str, "reason": str, "ask": str, "alone": str}
_LINKING = ("say", "reason", "ask", "alone")


def _line(text: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Table, row and options of one line of --file. ValueError says what is wrong with it."""
    try:
        given = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"invalid JSON: {mask_values(str(exc), words=True)}") from None
    if _has_connection_secret(given):
        raise ValueError(CONNECTION_SECRET_MESSAGE)
    if not isinstance(given, dict):
        raise ValueError("a line must be a JSON object with table and row")
    if unknown := sorted(set(given) - {"table", "row", *_LINE_PARTS}):
        raise ValueError(f"unknown part: {mask_values(', '.join(unknown), words=True)}; there are table, row, {', '.join(_LINE_PARTS)}")
    for part, kind in _LINE_PARTS.items():
        if part in given and not isinstance(given[part], kind):
            raise ValueError(f"{part} must be {({list: 'a list', str: 'a text', dict: 'an object'})[kind]}")
    table, row = str(given.get("table") or ""), given.get("row")
    if (problem := _unwritable(table, row)) or not isinstance(row, dict):  # it names every row that is no object
        raise ValueError(problem)
    if table == "source":
        raise ValueError("a source is registered on its own (add_source.py, or one record), before the rows that cite it")
    places = [p if isinstance(p, str) else json.dumps(p) for p in given.get("evidence", ())]
    numbers = given.get("instead_of", [])
    if not all(type(n) is int for n in numbers):
        raise ValueError("instead_of must be a list of numbers")
    if numbers and (table not in ("node", "edge") or not places):
        raise ValueError("instead_of goes with evidence, for node and edge")
    new = given.get("new_keyword")
    said = {part: given.get(part, "") for part in _LINKING}
    if (given.get("keywords") or new is not None or any(said.values())) and table != "node":
        raise ValueError(f"keywords, new_keyword, {', '.join(_LINKING)} go with node")
    if problem := _unsayable(said, str(row.get("label") or "")):
        raise ValueError(problem)
    return table, row, {"places": places, "said": said, "options": {
        "gap": given.get("gap", ""), "name": given.get("name", ""), "instead_of": numbers,
        "keywords": given.get("keywords", ""), "new_keyword": "" if new is None else json.dumps(new)}}


def _unsayable(said: dict[str, str], label: str) -> str:
    """Why this question or reason cannot be kept, or ''. It goes into a file of the wiki as it is written."""
    from gungye_wiki.application.linked_uc import repeats_label

    if said["ask"] and repeats_label(said["ask"], label):
        return "the question only repeats the name of the row, so it proves nothing; ask it as one who does not know the name would"
    for part in ("ask", "alone"):
        if has_control(said[part]):
            return f"{part} holds a line end or another control character; write it on one line"
        if said[part] != mask_values(said[part], words=True):
            return f"{part} holds a value that is masked in every output; write it without that value"
    if said["alone"] and not said["ask"]:
        return "alone goes with ask"
    return ""


Line = tuple[int, str, dict[str, Any], dict[str, Any]]  # its number, table, row and options


@dataclass
class _Round:
    """What came of the lines of a file in one unit of work."""

    refused: dict[int, str] = field(default_factory=dict)  # line -> why
    behind: dict[str, int] = field(default_factory=dict)  # source whose pieces are older than a place asked for -> the first such line
    notes: list[str] = field(default_factory=list)
    applied: int = 0
    code: int = 0  # the exit code of a refusal of nodes that would not be linked; 0: refused for another reason, or not at all


def _add(
    ctx: KBContext, batch: Batch, table: str, row: dict[str, Any], places: list[str], options: dict[str, Any],
    said: dict[str, str] | None = None, *, stored_pieces: Any = None, adapters: Any = None,
) -> tuple[int, list[str]]:
    """One line, taken into the batch: how many rows it changes, and what is to be said of it."""
    from gungye_wiki.application.cite_uc import NotInDocument

    try:
        cited = _cited_in(ctx, batch.rows, _gap_places(batch.rows, table, row, places, options))
    except NotInDocument:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise _Refused(f"invalid --evidence: {mask_values(str(exc), words=True)}") from exc
    row = dict(row)
    ready = _ready(ctx, batch.rows, table, row, cited, stored_pieces=stored_pieces, adapters=adapters, **options)
    older = _older(ctx, batch.rows, table, row, ready)
    done = batch.add(ctx.pack, ctx.check_rows, table, row, ready.evidence, gap_id=ready.gap, found=ready.found, also=ready.also)
    if not done.ok:
        raise _Refused(_with_hints(ctx, batch, done.error, table, row))
    if said and said["say"]:
        _say(ctx, batch, normalize_row(table, row)["id"], said)
    return done.applied, older + _notes(ctx, batch.rows, table, row, ready)


def _say(ctx: KBContext, batch: Batch, node_id: str, said: dict[str, str]) -> None:
    """The everyday words of a row that is in the batch, or of one that is stored. Words that another item uses already
    need a choice: the two are shown."""
    from gungye_wiki.application.linked_uc import older_with_the_words
    from gungye_wiki.application.words_uc import word_changes

    words, replaced = said["say"].split(";"), said.get("replaces", "")
    older = older_with_the_words(batch.rows, node_id, words)
    if (unsaid := {other: shared for other, shared in older.items() if other != replaced}) and not said["reason"].strip():
        raise _Refused(*_both_shown(batch.rows, node_id, unsaid))
    beside = {squeeze(w) for shared in older.values() for w in shared}
    changes, _, errors = word_changes(batch.rows, ctx.pack, {node_id: words}, said["reason"], beside, replaced)
    if errors:
        raise _Refused("; ".join(errors))
    for change in changes:
        done = batch.add(ctx.pack, ctx.check_rows, change.table, dict(change.row))
        if not done.ok:
            raise _Refused(mask_values(done.error, words=True))


def _both_shown(rows: Rows, node_id: str, older: dict[str, list[str]]) -> list[str]:
    def shown(of: str) -> str:
        node = rows.get("node", (of,)) or {}
        return one_line(mask_values(f"{of}: {node.get('label')} | {node.get('summary')}", words=True))

    shared = "; ".join(f"{other} ({', '.join(words)})" for other, words in older.items())
    return [
        one_line(mask_values(f"{node_id} uses words that an older item has: {shared}. Nothing was written", words=True)),
        *(f"  older  {shown(other)}" for other in older),
        f"  this   {shown(node_id)}",
        f"Say which it is. The same thing: --merge-into {quoted(next(iter(older)))} (nothing new is stored; the older item gets "
        "the words, evidence and question). The new one replaces it: --replaces (decisions). Both are needed: --reason with one "
        "sentence on how they differ",
    ]


def _not_linked(ctx: KBContext, unit: Unit, rows: Rows, lines: list[Line], parts: bool) -> tuple[dict[int, str], int]:
    """`refusals` of the node lines that no gap of a tool asks for."""
    from scripts._linked import refusals

    written = [
        (number, node, options["said"], unit.get("node", (node,)) is None)
        for number, table, row, options in lines
        if table == "node" and not options["options"]["gap"] and (node := str(normalize_row(table, row)["id"]))]
    return refusals(ctx, rows, unit.uids(), written, parts) if written else ({}, 0)


def _round(ctx: KBContext, lines: list[Line], write: bool, form: str = "options") -> _Round:
    """All lines in one unit of work, which is kept when `write` and no line was refused. ValueError: nothing was written.

    `form`: how a node that would not be linked is told what to add, "options" of a call or "parts" of a line of a file;
    "" where nodes need not be linked, as what a reader took from documents."""
    from gungye_wiki.application.cite_uc import NotInDocument
    from gungye_wiki.application.cut_files import StoredPieces
    from gungye_wiki.application.gateway import Batch
    from gungye_wiki.application.texts_uc import personal_rules

    done = _Round()
    adapters = make_evidence_adapters(ctx.kb_dir)
    with ctx.codec.change(str(ctx.dump_dir)) as unit:
        batch = Batch(ctx.codec, unit)
        pieces = StoredPieces(batch.rows, personal_rules(ctx.fs, str(ctx.kb_dir)), ())
        for number, table, row, options in lines:
            told = io.StringIO()  # what an id that means several rows can stand for
            try:
                with contextlib.redirect_stderr(told):
                    applied, notes = _add(ctx, batch, table, row, stored_pieces=pieces, adapters=adapters, **options)
            except NotInDocument as exc:
                done.behind.setdefault(exc.source, number)
                done.refused[number] = f"invalid --evidence: {mask_values(str(exc), words=True)}"
            except _Refused as exc:
                done.refused[number] = "\n".join(exc.args) or told.getvalue().strip()
            except Exception as exc:  # noqa: BLE001  the line is named, and nothing is written
                done.refused[number] = mask_values(str(exc), words=True)
            else:
                done.applied += applied
                done.notes += [f"note record line {number}: {note}" for note in notes]
        if form and not done.refused:
            done.refused, done.code = _not_linked(ctx, unit, batch.rows, lines, form == "parts")
        if write and not done.refused and (problems := batch.keep()):
            raise ValueError("; ".join(p.format() for p in problems))
    return done


def _read_for_line(ctx: KBContext, source: str, number: int) -> list[str]:
    """`_read_again` before the lines are tried another time. Its notes, with the number of the line that asked for it."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        _read_again(ctx, source)
    return [line.replace("note record ", f"note record line {number}: ", 1) for line in said.getvalue().splitlines()]


def _written(ctx: KBContext, lines: list[Line], write: bool, form: str = "options") -> _Round:
    """The lines, tried again after each reading of a source that turned out to be older than a place they cite."""
    read: dict[str, list[str]] = {}
    failed: dict[int, str] = {}
    while True:
        done = _round(ctx, lines, write, form)
        if failed or not (behind := {source: number for source, number in done.behind.items() if source not in read}):
            done.refused |= failed
            done.notes = [note for notes in read.values() for note in notes] + done.notes
            return done
        for source, number in behind.items():
            read[source] = []
            try:
                read[source] = _read_for_line(ctx, source, number)
            except ValueError as exc:
                failed[number], write = f"invalid --evidence: {mask_values(str(exc), words=True)}", False


def _told(ctx: KBContext, code: int) -> int:
    """Report masking and refresh the search store once per successful write."""
    from gungye_wiki.application.build_uc import build_kb
    from scripts._wiring import with_texts_to_build

    for line in masked_said(ctx.codec.masked):
        print(one_line(f"note record {mask_values(line.strip(), words=True)}"))
    try:
        ctx = with_texts_to_build(ctx)
        built = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, personal=ctx.cfg.personal)
        if built.ok:
            return code
        problem = "; ".join(built.errors or ["build failed"])
    except Exception as exc:  # noqa: BLE001
        problem = str(exc) or type(exc).__name__
    print(one_line(f"FAIL record the rows are written, but the store was not built: {mask_values(problem, words=True)}; run build.py"), file=sys.stderr)
    return 1


def _many(kb: str, path: str) -> int:
    """Every line of the file as one call would take it, all in one unit of work: written at its end if none was refused."""
    try:
        texts = [(n, text) for n, text in enumerate(Path(path).read_text(encoding="utf-8-sig").split("\n"), 1) if text.strip()]
    except (OSError, UnicodeError) as exc:
        print(f"FAIL record many: the file cannot be read ({type(exc).__name__})", file=sys.stderr)
        return 2
    if not texts:
        print("FAIL record many: the file has no rows", file=sys.stderr)
        return 2
    refused: dict[int, str] = {}
    lines: list[Line] = []
    for number, text in texts:
        try:
            lines.append((number, *_line(text)))
        except ValueError as exc:
            refused[number] = str(exc)
    done = _Round()
    ctx = None
    if lines:
        try:
            reads = any(o["places"] or o["options"]["gap"] or table in CITES_BY_ITSELF for _, table, _, o in lines)
            ctx = load_kb_context(kb, sources="read" if reads else "skip")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL record {mask_values(str(exc), words=True)}", file=sys.stderr)
            return 1
        try:
            done = _written(ctx, lines, write=not refused, form="parts")
        except (ValueError, OSError, RuntimeError) as exc:
            print(f"FAIL record many: nothing was written; {mask_values(str(exc), words=True)}", file=sys.stderr)
            return 1
    if refused := refused | done.refused:
        for number, why in sorted(refused.items()):
            print(f"FAIL record line {number}: {mask_values(why, words=True)}", file=sys.stderr)
        print(f"FAIL record many: nothing was written; {len(refused)} of {len(texts)} rows were refused", file=sys.stderr)
        return done.code or 1
    print(f"ok record many rows={len(texts)} applied={done.applied}")
    for note in done.notes:
        print(mask_values(note, words=True))
    if ctx is None:
        return 0
    return _finish(ctx, [(normalize_row(table, row)["id"], o["said"]) for _, table, row, o in lines if table == "node"])


def _gap_lines(text: str) -> tuple[list[Line], dict[int, str]]:
    lines: list[Line] = []
    refused: dict[int, str] = {}
    if text.lstrip().startswith("["):
        texts = enumerate((json.dumps(item) for item in json.loads(text)), 1)
    else:
        texts = enumerate(text.splitlines(), 1)
    for number, item in texts:
        if not item.strip():
            continue
        try:
            table, row, options = _line(item)
            if not options["options"]["gap"] or table not in ("node", "edge"):
                raise ValueError("a gap answer needs gap and a node or edge row")
            lines.append((number, table, row, options))
        except ValueError as exc:
            refused[number] = str(exc)
    return lines, refused


def _gap_summary(total: int, refused: dict[int, str]) -> None:
    reasons = Counter((why.partition("\n")[0].partition(":")[0] or "invalid gap") for why in refused.values())
    print(f"record gaps accepted={total - len(refused)} rejected={len(refused)}")
    for reason, count in sorted(reasons.items()):
        print(f"  {mask_values(reason, words=True)}: {count}")


def _gaps_file(kb: str, path: str, dry_run: bool) -> int:
    try:
        lines, refused = _gap_lines(Path(path).read_text(encoding="utf-8-sig"))
        ctx = load_kb_context(kb, sources="read") if lines else None
        done = _round(ctx, lines, write=not dry_run and not refused, form="") if ctx else _Round()
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"FAIL record gaps: {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 2
    total = len(lines) + len(refused)
    refused.update(done.refused)
    _gap_summary(total, refused)
    if dry_run:
        return 0
    for number, why in sorted(refused.items()):
        print(f"FAIL record line {number}: {mask_values(why, words=True)}", file=sys.stderr)
    return 1 if refused else _told(ctx, 0) if ctx else 0


def _finish(ctx: KBContext, written: list[tuple[str, dict[str, str]]]) -> int:
    """A failed follow-up must not leave the search store behind the written rows."""
    try:
        code = _after(ctx, written)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record the rows are stored, but follow-up failed: {mask_values(str(exc), words=True)}", file=sys.stderr)
        code = 1
    return _told(ctx, code)


def _after(ctx: KBContext, written: list[tuple[str, dict[str, str]]]) -> int:
    """What follows a write of nodes: their questions are asked, and what is not linked is said. The exit code."""
    from scripts._linked import ask_and_keep, tell_not_linked

    asked = {node: (said["ask"], said["alone"]) for node, said in written if said["ask"]}
    words = " ".join(said["say"] for _, said in written)
    tell_not_linked(ctx, [node for node, _ in written if node not in asked])
    if not asked:
        return 0
    try:
        return ask_and_keep(ctx, asked, words)
    except Exception as exc:  # noqa: BLE001  the rows are written; what failed is the asking
        print(f"FAIL record the rows are stored, but their questions were not asked ({type(exc).__name__}): {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1


def _warn_stale_directives(ctx: KBContext, replacement: str) -> None:
    from gungye_wiki.application.sources import stale_directive_notes

    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        notes = stale_directive_notes(ctx.fs, str(ctx.kb_dir), unit.everything(), ctx.pack, replacement=replacement, skipped=ctx.unseen())
    for note in notes:
        print(f"warning C17_decisions {note}", file=sys.stderr)


def _write_linked(
    ctx: KBContext, row: dict[str, Any], places: list[str], options: dict[str, Any], said: dict[str, str],
    relations: list[tuple[str, str, str]],
) -> int:
    """A node with its relations and everyday words in one write, then its question. `relations`: (rel, src, dst), where
    "" stands for the node."""
    from scripts._linked import questions_of

    try:
        if problem := _unsayable(said, str(row.get("label") or "")):
            raise ValueError(problem)
        if said["ask"]:
            questions_of(ctx).read()  # a file that cannot be read stops the write, not only the asking
    except ValueError as exc:
        print(f"FAIL record {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 2
    node = normalize_row("node", row)
    plain = {"gap": "", "instead_of": [], "keywords": "", "new_keyword": ""}
    lines: list[Line] = [(1, "node", row, {"places": places, "said": said, "options": options})]
    for number, (rel, src, dst) in enumerate(relations, 2):
        edge = {"src": src or node["id"], "rel": rel, "dst": dst or node["id"], "origin": node["origin"], "confidence": "heuristic"}
        lines.append((number, "edge", edge, {"places": places, "options": plain}))
    try:
        done = _written(ctx, lines, write=True)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"FAIL record nothing was written; {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1
    if done.refused:
        # Without the row no relation of it stands, so only why the row was refused is said.
        for number, why in sorted({1: done.refused[1]}.items() if 1 in done.refused else done.refused.items()):
            of = f"the relation {one_line(mask_values(str(lines[number - 1][2].get('rel')), words=True))}: " if number > 1 else ""
            print(f"FAIL record {of}{mask_values(why, words=True)}", file=sys.stderr)
        return done.code or 1
    print(f"ok record node applied={done.applied}")
    for note in done.notes:
        head, _, rest = note.partition(": ")
        print(mask_values(f"note record {rest}" if head.startswith("note record line ") else note, words=True))
    if said["replaces"]:
        _warn_stale_directives(ctx, node["id"])
    return _finish(ctx, [(node["id"], said)])


def _write_merged(
    ctx: KBContext, row: dict[str, Any], old: str, places: list[str], said: dict[str, str], relations: list[tuple[str, str, str]],
) -> int:
    """The row is the same thing as the stored item `old`: that one gets the evidence, relations, words and question."""
    from gungye_wiki.application.gateway import Batch
    from scripts._linked import questions_of

    try:
        with ctx.codec.look(str(ctx.dump_dir), "node") as unit:
            there = unit.get("node", (old,))
        if there is None:
            raise ValueError(f"--merge-into: there is no item {mask_values(one_line(old), words=True)}")
        if problem := _unsayable(said, str(there["label"])):
            raise ValueError(problem)
        if said["ask"]:
            questions_of(ctx).read()
        cited = _cited(ctx, places)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"FAIL record {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 2
    try:
        with ctx.codec.change(str(ctx.dump_dir)) as unit:
            batch = Batch(ctx.codec, unit)
            added = _cite_also(ctx, batch, old, cited)
            for rel, src, dst in relations:
                edge = {"src": src or old, "rel": rel, "dst": dst or old, "origin": "agent", "confidence": "heuristic"}
                if not (done := batch.add(ctx.pack, ctx.check_rows, "edge", edge, cited or None)).ok:
                    raise _Refused(_with_hints(ctx, batch, done.error, "edge", edge))
            if said["say"]:
                _say(ctx, batch, old, said)
            if problems := batch.keep():
                raise _Refused("; ".join(p.format() for p in problems))
    except _Refused as exc:
        for why in exc.args:
            print(f"FAIL record {mask_values(why, words=True)}", file=sys.stderr)
        return 1
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"FAIL record nothing was written; {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1
    print(one_line(mask_values(f"ok record merged into {old}: {row.get('id')} is not stored; new pieces of evidence: {added}", words=True)))
    return _finish(ctx, [(old, said)])


def _cite_also(ctx: KBContext, batch: Batch, node_id: str, cited: list[dict]) -> int:
    """The places of `cited` that the stored item does not cite yet, added to it: how many."""
    key = f"node:{node_id}"
    stored = batch.find("evidence", row_key=key)
    seen = {(e["source"], e["locator_json"]) for e in stored}
    seq, added = max((int(e["seq"]) for e in stored), default=0), 0
    for ev in cited:
        piece = normalize_row("evidence", {"row_key": key, "seq": seq + 1, **{k: ev[k] for k in ("kind", "source", "locator_json", "anchor_json")}})
        if (piece["source"], piece["locator_json"]) in seen:
            continue
        if not (done := batch.add(ctx.pack, ctx.check_rows, "evidence", piece)).ok:
            raise _Refused(mask_values(done.error, words=True))
        seq, added = seq + 1, added + 1
    return added


def _brings_an_address(ctx, row: dict) -> bool:
    """Whether the row names a repository that the stored one does not: only a look at the folder and its server may."""
    with ctx.codec.look(str(ctx.dump_dir), "source") as seen:
        stored = seen.get("source", (row["name"],)) or {}
    given = repository_in(row)
    return bool(given) and given != repository_in(stored)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Write a validated row through the gateway.",
        epilog=(__doc__ or "").partition("\n\n")[2], formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("table", nargs="?", help="Target table name; `none`: the call of --gap means none of its candidates; `show`: print --row; `relations`: those that join --between; `many`: the rows of --file")
    parser.add_argument("--between", nargs=2, default=None, metavar=("A", "B"), help="With relations: two items or types")
    parser.add_argument("--row", default="", metavar="ROW_KEY", help="With show: the stored row to print, as `edge:<src>|calls|<dst>`")
    parser.add_argument("--json", dest="row_json", default=None, help="Row data as JSON object")
    parser.add_argument("--file", default="", metavar="FILE", help="With many: one row on each line, see below")
    parser.add_argument("--gaps-file", default="", metavar="FILE", help="Gap answers as a JSON array or one object per line, with table, row, gap and evidence")
    parser.add_argument("--dry-run", action="store_true", help="With --gaps-file: validate and count answers without writing")
    parser.add_argument("--name", default="", help="With --gap: new table name or HTTP method and route path, quoted on a cited code line")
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
    parser.add_argument("--to", nargs=2, action="append", default=[], metavar=("REL", "ID"), help="With node: a relation from this row to ID")
    parser.add_argument("--from", dest="from_", nargs=2, action="append", default=[], metavar=("REL", "ID"), help="With node: a relation from ID to this row")
    parser.add_argument("--alone", default="", metavar="BECAUSE", help="With node and --ask: why the row has no relation")
    parser.add_argument("--say", default="", help="With node: everyday words or short phrases that people use for it, separated by ';'")
    parser.add_argument("--reason", default="", help="With --say: why a word may also be a term or a word of another row; how the two items differ")
    parser.add_argument("--merge-into", default="", metavar="ID", help="With node: it is the same thing as ID; nothing new is stored, ID gets the words, evidence and question")
    parser.add_argument("--replaces", default="", metavar="ID", help="With node: the decision ID that this one replaces")
    parser.add_argument("--ask", default="", metavar="QUESTION", help="With node: a question that must find this row first; it is asked at once")
    add_kb_option(parser)
    return parser


@closes_snapshots("record")
def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if _has_connection_secret(vars(args)):
        print(f"FAIL record {CONNECTION_SECRET_MESSAGE}", file=sys.stderr)
        return 2
    if args.gaps_file:
        if args.table or args.file or args.gap or args.row_json or args.places or args.name:
            parser.error("--gaps-file takes --kb and optionally --dry-run; put answers in the file")
        return _gaps_file(args.kb, args.gaps_file, args.dry_run)
    if args.dry_run or not args.table:
        parser.error("--dry-run needs --gaps-file, otherwise specify a table")
    if args.name and (not args.gap or args.table not in ("node", "edge")):
        parser.error("--name needs --gap and a node or edge row")
    if (args.keywords or args.new_keyword) and args.table != "node":
        parser.error("--keywords and --new-keyword go with node")
    linked = bool(args.to or args.from_ or args.alone or args.say or args.ask or args.merge_into or args.replaces)
    if linked and args.table != "node":
        parser.error("--to, --from, --alone, --say, --ask, --merge-into and --replaces go with node")
    if args.merge_into and (args.replaces or args.gap or args.instead_of or args.keywords or args.new_keyword):
        parser.error("--merge-into goes without --replaces, --gap, --instead-of and keywords")
    if args.alone and (not args.ask or args.to or args.from_):
        parser.error("--alone goes with --ask, and without --to and --from")
    if args.reason and not args.say:
        parser.error("--reason goes with --say")

    if args.instead_of and (args.table not in ("node", "edge") or not args.places):
        parser.error("--instead-of goes with --evidence, for node and edge")

    if (args.table == "many") != bool(args.file):
        parser.error("many takes --file, and nothing else does")
    if args.table == "many":
        if args.row or args.between or args.row_json or args.places or args.gap or args.instead_of or args.keywords or args.new_keyword or linked:
            parser.error("many takes --file and --kb; everything else is said in the lines of the file")
        return _many(args.kb, args.file)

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
            print(f"FAIL record relations {mask_values(str(exc), words=True)}", file=sys.stderr)
            return 1
        return 0
    if args.table == "none":
        if not args.gap or args.row_json:
            parser.error("none takes --gap, --evidence and no row")
        return _none_fits(args.gap, args.kb, args.places, argv)
    if args.row_json is None:
        parser.error("--json is required")
    if args.table in ("review", "schema_migration") or args.table not in TABLE_SPECS:
        print(f"FAIL record {mask_values(_unwritable(args.table, {}), words=True)}", file=sys.stderr)
        return 2
    try:
        row_data = json.loads(args.row_json)
        if not isinstance(row_data, dict):
            raise ValueError("--json must be a JSON object")
    except ValueError as exc:
        print(f"FAIL record invalid JSON: {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 2
    if problem := _unwritable(args.table, row_data):
        print(f"FAIL record {mask_values(problem, words=True)}", file=sys.stderr)
        return 2

    try:
        ctx = load_kb_context(args.kb, sources="read" if args.places or args.gap or args.replaces or args.table in CITES_BY_ITSELF else "skip")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1

    options = {"gap": args.gap, "name": args.name, "instead_of": args.instead_of, "keywords": args.keywords, "new_keyword": args.new_keyword}
    if linked:
        said = {"say": args.say, "reason": args.reason, "ask": args.ask, "alone": args.alone, "replaces": args.replaces}
        relations = [(rel, "", other) for rel, other in args.to] + [(rel, other, "") for rel, other in args.from_]
        if args.merge_into:
            return _write_merged(ctx, row_data, args.merge_into, args.places, said, relations)
        relations += [("replaces", "", args.replaces)] if args.replaces else []
        return _write_linked(ctx, row_data, args.places, {**options, "argv": argv}, said, relations)
    return _write(ctx, args.table, row_data, places=args.places, argv=argv, **options)


@dataclass(frozen=True)
class _Ready:
    """What goes in with a row, worked out from the stored rows and the originals."""

    evidence: list[dict] | None
    gap: str  # the id that the gap has now
    found: list[Change]  # rows of a tool, and evidence that goes
    also: list[Change]  # links to keywords
    unproven: str  # why promote.py will refuse this binding
    before: str = ""  # what a stored row of this name said, as far as it is replaced


_TABLE_RELS = {"reads", "writes", "creates", "updates", "deletes"}


def _word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _table_name(name: str) -> bool:
    parts = name.split(".")
    return len(parts) <= 2 and all(part and all(_word_char(ch) or ch == "$" for ch in part) for part in parts)


def _file_line(place: str) -> bool:
    path, colon, line = place.partition(":")
    return bool(colon and path and path[0] not in "}/" and not any(ch in path for ch in "{\n") and line.isdecimal())


def _contains_name(text: str, name: str, extra: str) -> bool:
    def adjacent(index: int) -> bool:
        return 0 <= index < len(text) and (_word_char(text[index]) or text[index] in extra)

    start = 0
    while (at := text.find(name, start)) != -1:
        if not adjacent(at - 1) and not adjacent(at + len(name)):
            return True
        start = at + 1
    return False


def _new_gap_name(rows: Rows, table: str, row: dict[str, Any], name: str) -> str:
    if name:
        return name
    if table == "edge" and row.get("rel") in (*_TABLE_RELS, "requests"):
        dst = str(row.get("dst", ""))
        if dst and rows.get("node", (dst,)) is None and not dst.startswith(("table.", "route.")):
            return dst
    if table == "node" and row.get("type") == "route":
        node_id = str(row.get("id", ""))
        if not node_id.startswith("route.") and rows.get("node", (node_id,)) is None:
            return node_id or str(attrs_of(normalize_row("node", row)).get("path") or "")
    return ""


def _gap_places(rows: Rows, table: str, row: dict[str, Any], places: list[str], options: dict[str, Any]) -> list[str]:
    """A gap gives file:line shorthand its source."""
    source = source_of(options.get("gap", ""))
    if not source or not _new_gap_name(rows, table, row, options.get("name", "")):
        return places
    return [f"{source}:{place}" if _file_line(place) else place for place in places]


def _literal_gap_evidence(
    code: CitedCode, source: str, literal: str, cited: list[dict[str, Any]], *, table: bool,
) -> dict[str, Any]:
    extra = "$" if table else "./?=&%#-"
    for item in cited:
        if item["source"] != source:
            continue
        if any(lines.first == lines.last and _contains_name(text, literal, extra) for lines, text in code.read([item])):
            return item
    raise _Refused("name missing from cited line: cite one file:line in the gap source that literally contains the name")


def _gap_target(
    ctx: KBContext, rows: Rows, table: str, row: dict[str, Any], gap: str,
    name: str, cited: list[dict[str, Any]],
) -> list[Change]:
    """Resolve a new name within the gap source and stage it with its own proof."""
    from gungye_wiki.application.db_kb_uc import ddl_setting
    from gungye_wiki.application.proof_uc import CitedCode
    from gungye_wiki.application.sources import resolve_source
    from gungye_wiki.domain.db_schema import TableName, table_id
    from gungye_wiki.domain.table_access import UNKNOWN, code_table_key

    source = source_of(gap)
    raw = rows.get("source", (source,))
    if raw is None:
        raise _Refused("gap source is not registered")
    is_table = table == "edge" and row.get("rel") in _TABLE_RELS
    if is_table:
        if not _table_name(name):
            raise _Refused("invalid table name: use a table name or schema.table")
        schema, _, label = name.rpartition(".")
        setting = ddl_setting(resolve_source(raw, str(ctx.kb_dir), ctx.fs))
        group = setting.group if setting and setting.shared else ""
        default = setting.schema if setting else ""
        ref = code_table_key(source, TableName(schema, label), group, default)
        node_id = table_id(ref)
        if group and rows.get("node", (node_id,)) and not rows.find("evidence", row_key=f"node:{node_id}", source=source):
            ref = code_table_key(source, TableName(schema, label), schema=default)
            node_id = table_id(ref)
        kind, literal, attrs = "table", name, {"database": UNKNOWN, "schema": ref[1]}
    elif (table == "edge" and row.get("rel") == "requests") or (table == "node" and row.get("type") == "route"):
        gap_row = rows.get("node", (gap,))
        gap_attrs = attrs_of(gap_row) if gap_row else {}
        method, path = name.split(" ", 1) if " " in name else (
            str(gap_attrs.get("method") or (attrs_of(normalize_row("node", row)).get("method") if table == "node" else "") or ""), name)
        if not method.isalpha() or not path.startswith("/") or any(ch.isspace() for ch in path):
            raise _Refused("invalid route name: use HTTP_METHOD /path")
        method = method.upper()
        kind, label, literal = "route", f"{method} {path}", path
        attrs = {"method": method, "path": path}
        node_id = new_id(kind, source, label)
    else:
        raise _Refused("new names are for table access and route gaps")
    adapter = make_evidence_adapters(ctx.kb_dir)["code"]
    proof = _literal_gap_evidence(CitedCode(ctx.fs, rows, ctx.pack, adapter, str(ctx.kb_dir)), source, literal, cited, table=is_table)
    node = {"id": node_id, "type": kind, "label": label, "summary": "", "attrs_json": attrs,
            "origin": "agent", "confidence": "heuristic"}
    if table == "node":
        row.update(node)
        return []
    row["dst"] = node_id
    if rows.get("node", (node_id,)) is not None:
        return []
    item = {k: proof[k] for k in ("kind", "source", "locator_json", "anchor_json")}
    return [Change("upsert", "node", node), Change("upsert", "evidence", {**item, "row_key": f"node:{node_id}", "seq": 1})]


def _fills(ctx: KBContext, rows: Rows, table: str, row: dict[str, Any], cited: list[dict], gap: str) -> tuple[list[dict], list[Change], str]:
    """For the row that fills a gap: its evidence, the rows of the gap, and why the binding is not proven yet."""
    from gungye_wiki.application.base_uc import binding_evidence, binding_problem
    from gungye_wiki.application.gap_uc import prepare_call_fill
    from gungye_wiki.application.proof_uc import CitedCode, host_problem

    vcs, adapter, kb_dir, unproven = make_vcs_by_kind()["code"], make_evidence_adapters(ctx.kb_dir)["code"], str(ctx.kb_dir), ""
    try:
        found, problem = prepare_call_fill(ctx.fs, rows, ctx.pack, vcs, adapter, kb_dir, gap, row, cited)
        if table == "node" and row.get("type") == "binding" and not problem:
            cited = [*cited, *binding_evidence(ctx.fs, rows, vcs, adapter, kb_dir, row)]
            stored = rows.find("evidence", row_key=f"node:{row.get('id')}")
            host = host_problem(row, [*cited, *stored], CitedCode(ctx.fs, rows, ctx.pack, adapter, kb_dir))
            unproven = binding_problem(ctx.fs, rows, kb_dir, row, host=host)
    except (RuntimeError, OSError) as exc:
        raise _Refused(str(exc)) from exc
    if problem:
        raise _Refused(problem)
    return cited, found, unproven


def _of_a_call(ctx: KBContext, rows: Rows, row: dict[str, Any], cited: list[dict]) -> list[Change]:
    """For a call that fills no gap: the stored evidence of it that has changed since. A review could never pass it."""
    from gungye_wiki.application.evidence_gate_uc import stale_items
    from gungye_wiki.application.proof_uc import CitedCode, kept_call_problem

    if not fills_no_gap(rows, ctx.pack, normalize_row("edge", row)):
        return []
    adapters = make_evidence_adapters(ctx.kb_dir)
    of_ends = {key: rows.find("evidence", row_key=key) for key in (f"node:{row['src']}", f"node:{row['dst']}")}
    if problem := kept_call_problem(row, cited, of_ends, CitedCode(ctx.fs, rows, ctx.pack, adapters["code"], str(ctx.kb_dir))):
        raise _Refused(problem)
    old = rows.find("evidence", row_key=row_key_for_row("edge", row))
    return [Change("delete", "evidence", e) for e, _ in stale_items(ctx.fs, rows, ctx.pack, adapters, old, kb_dir=str(ctx.kb_dir))]


def _keywords(rows: Rows, row: dict[str, Any], keywords: str, new_keyword: str) -> list[Change]:
    from gungye_wiki.application.keywords_uc import given_when_saved

    if not (keywords or new_keyword):
        return []
    try:
        new = json.loads(new_keyword) if new_keyword else None
        if new_keyword and not isinstance(new, dict):
            raise ValueError("--new-keyword must be an object")
        also, problem = given_when_saved(rows, row, keywords, new, limits=Limits())
    except ValueError as exc:
        raise _Refused(mask_values(str(exc), words=True)) from exc
    if problem:
        raise _Refused(mask_values(problem, words=True))
    return also


def _read_first(ctx: KBContext, rows: Rows, row_data: dict[str, Any], cited: list[dict]) -> str:
    """Why a function or class of a model waits for a tool, and how to go on; "" when no tool is to run first."""
    from gungye_wiki.application.read_first_uc import tool_draws, tool_to_run_first
    from gungye_wiki.application.sources import resolve_source

    try:
        row = normalize_row("node", row_data)
        source, path, name = model_definition(rows, ctx.pack, row, cited)
    except (ValueError, KeyError, TypeError):  # the write itself says what is wrong with the row
        return ""
    if not source:
        return ""
    src = resolve_source(next(s for s in rows.table("source") if s["name"] == source), str(ctx.kb_dir), ctx.fs)
    vcs, analyzers = make_vcs_by_kind()["code"], make_code_analyzers(ctx.pack)
    if not (tool := tool_to_run_first(rows, ctx.pack, src, path, vcs, analyzers)):
        return ""
    command = f"uv run {'--extra map ' if tool == 'map' else ''}scripts/{tool}.py --source {quoted(source)} --kb {quoted(str(ctx.kb_dir))}"
    why = f"{path!r} of source {source!r} is read by {tool}.py, so that tool adds its functions and classes, not a model"
    after = (f"then send the same row with the id {new_id(row['type'], source, path, name)}, under which the tool draws it; "
             "if it draws none, the last commit has no such definition there, so commit the file and run it again")
    if tool == "map":
        after = "then send the same row again: what the map draws takes your words, and what it leaves out is yours to add"
    elif not tool_draws(ctx.pack, src, path, vcs, analyzers):
        why = f"no program has read source {source!r} yet, so a model adds no function or class of it"
        after = f"then send the same row again: no tool draws {path!r}, so it is yours to add"
    return mask_values(one_line(f"{why}. Nothing was written; keep your row, run {command}{in_powershell(source)}, {after}"), words=True)


def _ready(
    ctx: KBContext, rows: Rows, table: str, row_data: dict[str, Any], cited: list[dict], *, gap: str, instead_of: list[int],
    keywords: str, new_keyword: str, name: str = "", argv: list[str] | None = None, stored_pieces: Any = None, adapters: Any = None,
) -> _Ready:
    """The row checked against the originals and `rows`, the stored ones. Writes nothing; `_Refused` says why it may not be written."""
    from gungye_wiki.application.evidence_gate_uc import stale_items
    from gungye_wiki.application.screen_gaps_uc import prepare_screen_fill, screen_of

    found: list[Change] = []
    unproven = ""
    if name and not gap:
        raise _Refused("--name needs --gap")
    if gap:
        if (now := named_row(ctx, gap, ("record.py", argv), rows=rows)) is None:
            raise _Refused(code=2)
        gap = now
        if screen_of(gap):  # `draws` is no relation of tools alone, so the gateway is not told of a gap
            cited, found, problem = prepare_screen_fill(rows, ctx.pack, gap, row_data if table == "edge" else {}, cited)
            if problem:
                raise _Refused(problem)
            gap = ""
        else:
            target = _new_gap_name(rows, table, row_data, name)
            new_rows = _gap_target(ctx, rows, table, row_data, gap, target, cited) if target else []
            cited, found, unproven = _fills(ctx, rows, table, row_data, cited, gap)
            found = [*found, *new_rows]
    elif table == "edge" and cited and row_data.get("rel") == "calls" and row_data.get("origin") == "agent":
        found = _of_a_call(ctx, rows, row_data, cited)

    if instead_of:
        replaced, problem = _replaced(ctx, rows, table, row_data, instead_of)
        if problem:
            raise _Refused(mask_values(problem, words=True))
        found = [*found, *(c for c in replaced if c.row not in [known.row for known in found])]

    if claims := cited + ([row_data] if table in CITES_BY_ITSELF else []):
        if table in CITES_BY_ITSELF:
            try:
                if media := _media_row(ctx, rows, row_data):
                    if table == "chunk":
                        raise ValueError("미디어 원본은 본문 조각을 저장하지 않습니다.")
                    row_data.update(media)
            except (KeyError, ValueError, TypeError) as exc:
                raise _Refused(str(exc)) from exc
        kinds = {str(s["name"]): str(s["kind"]) for s in rows.table("source")}
        claims = [dict(c, kind=c.get("kind") or kinds.get(str(c.get("source")), "")) for c in claims]
        claims = [claim for claim in claims if ctx.pack.adapter_of(str(claim["kind"])) != "media"]
        if stale := stale_items(
            ctx.fs, rows, ctx.pack, adapters if adapters is not None else make_evidence_adapters(ctx.kb_dir), claims,
            kb_dir=str(ctx.kb_dir), stored_pieces=stored_pieces,
        ):
            raise _Refused(*(said for _, said in stale))
    if table == "node" and (waits := _read_first(ctx, rows, row_data, cited)):
        raise _Refused(waits)
    return _Ready(cited or None, gap, found, _keywords(rows, row_data, keywords, new_keyword), unproven, _said_before(rows, table, row_data))


def _said_before(rows: Rows, table: str, row_data: dict[str, Any]) -> str:
    if table == "evidence":
        return ""  # a number that is taken replaces nothing
    row = normalize_row(table, row_data)
    old = rows.get(table, row_pk_tuple(table, row)) or {}
    other = {column: value for column, value in old.items() if column not in ("origin", "confidence") and value != row[column]}
    return "; ".join(f"{column}: {one_line(value)}" for column, value in other.items())


def _notes(ctx: KBContext, rows: Rows, table: str, row_data: dict[str, Any], ready: _Ready) -> list[str]:
    """What to say of a row that was taken. `rows` hold it."""
    from gungye_wiki.application.keywords_uc import words_leading_nowhere

    notes = []
    if ready.before:
        notes.append(mask_values(f"{in_words(table, row_data)} was there already and is replaced. Before it said: {ready.before}", words=True))
    if table == "node" and not ready.also and (lost := words_leading_nowhere(rows, normalize_row("node", row_data), Limits())):
        notes.append(f"words of the name that lead to no keyword: {mask_values(', '.join(lost), words=True)}")
    if table == "node" and row_data.get("type") in decision_types(ctx.pack):
        notes += [f"{name} looks like an e-mail address; write a role (for example \"product owner\") instead"
                  for name in named_by_mail(attrs_of(normalize_row("node", row_data)))]
    if ready.unproven:
        notes.append(f"promote.py will refuse this binding: {ready.unproven}")
    return notes + _copied(ctx, rows, table, row_data)


def _older(ctx: KBContext, rows: Rows, table: str, row_data: dict[str, Any], ready: _Ready) -> list[str]:
    """Older decisions that a new one may concern, found by the search of the built KB."""
    types = decision_types(ctx.pack)
    if table != "node" or ready.before or row_data.get("type") not in types:
        return []
    words = content_words(f"{row_data.get('label') or ''} {row_data.get('summary') or ''}")
    found = [str(r["id"]) for r in ctx.store.search_nodes(words, types=sorted(types), limit=20)]
    said = older_notes(rows, ctx.pack, str(row_data.get("id")), found)
    ids = [str(n["id"]) for n in rows.find("node", type=types) if str(n["id"]) != str(row_data.get("id"))]
    if unsearched := len(ids) - len(ctx.store.neighbours(ids, depth=0)[0]) if ids else 0:
        said.append(f"{unsearched} decision(s) recorded since the last build were not searched; "
                    f"to have them searched next time: uv run scripts/build.py --kb {quoted(str(ctx.kb_dir))}")
    return said


def _copied(ctx: KBContext, rows: Rows, table: str, row_data: dict[str, Any]) -> list[str]:
    """What of the row repeats an original that it cites. It is warned of, not refused."""
    from gungye_wiki.adapters.vcs.inside import in_same_repository
    from gungye_wiki.application.check_uc import copied_originals

    if table not in ("node", "edge"):
        return []
    key = row_key_for_row(table, normalize_row(table, row_data))
    looked = copied_originals(ctx.fs, rows, ctx.pack, str(ctx.kb_dir), partial(in_same_repository, ctx.kb_dir), only=(key,))
    return [mask_values(line, words=True) for line in [*(copy.said() for copy in looked.copies), *looked.not_compared()]]


def _is_new(ctx: KBContext, row: dict[str, Any]) -> bool:
    node = str(normalize_row("node", row)["id"])
    with ctx.codec.look(str(ctx.dump_dir), "node") as unit:
        return unit.get("node", (node,)) is None


def _write(ctx: KBContext, table: str, row_data: dict[str, Any], places: list[str], **options: Any) -> int:
    """One row, checked and written. What it says is printed; the exit code is returned."""
    from gungye_wiki.application.gateway import record_row

    if table == "source" and _brings_an_address(ctx, normalize_row("source", row_data)):
        name = mask_values(str(row_data["name"]), words=True)
        print(f"FAIL record {REPOSITORY!r} may not stand in settings_json: it is read from the folder. When the source is registered{in_powershell(name)}: "
              f"uv run scripts/add_source.py {quoted(name)} --address", file=sys.stderr)
        return 2
    try:
        if options["gap"]:
            with ctx.codec.look(str(ctx.dump_dir)) as seen:
                places = _gap_places(seen.everything(), table, row_data, places, options)
        cited = _cited(ctx, places)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"FAIL record invalid --evidence: {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 2
    codec, dump_dir = ctx.codec, str(ctx.dump_dir)
    if table == "node" and not options["gap"] and _is_new(ctx, row_data):  # tried first: unlinked, it is not written
        line: Line = (1, table, row_data, {"places": places, "said": dict.fromkeys(_LINKING, ""), "options": options})
        try:
            tried = _written(ctx, [line], write=False)
        except (ValueError, OSError, RuntimeError) as exc:
            print(f"FAIL record nothing was written; {mask_values(str(exc), words=True)}", file=sys.stderr)
            return 1
        if tried.code:  # any other refusal is said below, by the write itself
            print(f"FAIL record {mask_values(tried.refused[1], words=True)}", file=sys.stderr)
            return tried.code
    try:
        with codec.look(dump_dir) as seen:
            ready = _ready(ctx, seen.everything(), table, row_data, cited, **options)
            older = _older(ctx, seen.everything(), table, row_data, ready)
    except _Refused as exc:
        for said in exc.args:
            print(f"FAIL record {mask_values(said, words=True)}", file=sys.stderr)
        return exc.code
    for note in older:
        print(f"note record {mask_values(note, words=True)}")
    try:
        res = record_row(
            codec, dump_dir, ctx.pack, ctx.check_rows, table, row_data, ready.evidence, gap_id=ready.gap, found=ready.found, also=ready.also)
    except ValueError as exc:  # such as a row that was deleted: the message names restore.py
        print(f"FAIL record {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1
    with codec.look(dump_dir) as seen:
        if not res.ok:
            print(f"FAIL record {_with_hints(ctx, seen, res.error, table, row_data)}", file=sys.stderr)
            return 1
        print(f"ok record {table} applied={res.applied}")
        for note in _notes(ctx, seen.everything(), table, row_data, ready):
            print(f"note record {mask_values(note, words=True)}")
    if table == "node":
        return _finish(ctx, [(normalize_row(table, row_data)["id"], dict.fromkeys(_LINKING, ""))])
    return _told(ctx, 0)


if __name__ == "__main__":
    raise SystemExit(main())
