"""A merge that git has stopped, for `migrate.py --merge`: the commits that it joins read as rows, and the joined rows put into the files.

The joined rows go through SQLite in a folder of their own first, as every write does. Only what it leaves there takes the place of the
files of the wiki, all of them or none.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryFile
from typing import IO, Any

from gungye_wiki.adapters.codec import deletions as deleted
from gungye_wiki.adapters.codec.compression import MAX_DUMP_BYTES, decode_stream
from gungye_wiki.adapters.codec.journal import _replace
from gungye_wiki.adapters.codec.lines import row_of_line
from gungye_wiki.adapters.codec.old_dumps import OldWiki
from gungye_wiki.adapters.codec.sqldump import _encoded, _files, _lines, state_in
from gungye_wiki.adapters.codec.with_git import _git_dir, refuse_while_git_writes
from gungye_wiki.adapters.store.dump_lines import columns_of, file_of
from gungye_wiki.adapters.store.made_anew import files_apart
from gungye_wiki.adapters.vcs.git_env import run_git, stream_git
from gungye_wiki.domain import tsid
from gungye_wiki.domain.faults import ChangedMeanwhile
from gungye_wiki.domain.model import DUMP_FORMATS, TABLE_ORDER, DumpState, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.personal_data import find_personal
from gungye_wiki.domain.redaction import mask_values, refuse_rows
from gungye_wiki.domain.removal import DELETABLE, DELETED, PURGED, Deletions, Move, _moved_key, follow, in_order, parent_nodes
from gungye_wiki.domain.row_hash import format_row_key, parse_row_key
from gungye_wiki.domain.row_merge import GONE, NOTE, OURS, THEIRS, TIME, Joined, Side, name_in, side_of, written
from gungye_wiki.domain.row_uids import COLUMN as UID
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.signs import is_commit
from gungye_wiki.domain.stale_note import note_number
from gungye_wiki.domain.table_files import by_table, digits_of, name_of, path_of, table_of
from gungye_wiki.domain.table_parts import laid_out
from gungye_wiki.domain.telling import texts_of
from gungye_wiki.domain.told import one_line

_UNMERGED = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})
_MARKS = ("<<<<<<<", "|||||||", "=======", ">>>>>>>")
_SHOWN = 20  # rows that a message names one by one
Files = dict[str, bytes]  # name (`domain/table_files.py`) -> content


def _lines_of(files: Files) -> dict[str, set[str]]:
    """Table -> its lines, in whichever of its files they stand and however these end them. The marks of a conflict are none."""
    return {table: {line for name in names for line in _lines(files[name].decode("utf-8", "replace")) if not line.startswith(_MARKS)}
            for table, names in by_table(files).items()}


def _named(table: str, line: str) -> str | None:
    """The row of this line; None: it holds none."""
    try:
        row = row_of_line(line, table)
    except ValueError:
        return None
    try:
        return name_in(table, row)
    except (ValueError, KeyError):
        return None


@dataclass(frozen=True)
class Commit:
    """The files of the wiki in one commit. `dump_format`: "" where it holds no wiki here."""

    files: Files
    dump_format: str


class NoMerge(ValueError):
    """There is no merge here that waits to be finished."""


def _git_in(kb_dir: Path, *args: str, given: bytes | None = None) -> bytes:
    done = run_git(kb_dir, list(args), input=given)
    if done.returncode:
        raise ValueError(f"git {args[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return bytes(done.stdout)


def _held_in_commit(kb_dir: Path, commit: str, wanted: Callable[[str], bool] | None = None) -> Files:
    """The files of the wiki in a commit or a tree, and its kb.toml under that name."""
    blobs: dict[str, bytes] = {}
    for entry in _git_in(kb_dir, "ls-tree", "-r", "-z", commit, "--", "dumps", "kb.toml").split(b"\0"):
        meta, tab, path = entry.partition(b"\t")
        place = path.decode("utf-8", "replace")
        if not tab:
            continue
        if place != "kb.toml":
            name = name_of(place.removeprefix("dumps/"))
            if name is None or (wanted is not None and not wanted(table_of(name))):
                continue
        elif wanted is not None:
            continue
        if not meta.startswith(b"100"):
            raise ValueError(f"{place} is no plain file in the commit {commit[:12]}")
        blobs[place] = meta.split()[2]
    if not blobs:
        return {}
    with TemporaryFile() as request:
        request.writelines(blob + b"\n" for blob in blobs.values())
        request.seek(0)
        with stream_git(kb_dir, ["cat-file", "--batch"], request) as answer:
            files = {name_of(place.removeprefix("dumps/")) or place: _read_commit_blob(answer.out, place, blob)
                     for place, blob in blobs.items()}
            if answer.failed:
                raise ValueError("git cat-file failed while reading dumps")
    return files


def _read_commit_blob(source: IO[bytes], place: str, blob: bytes) -> bytes:
    header = source.readline(128)
    fields = header.split()
    if len(fields) != 3 or fields[:2] != [blob, b"blob"] or not fields[2].isdigit() or not header.endswith(b"\n"):
        raise ValueError(f"{place}: cannot read the Git blob")
    remaining = int(fields[2])
    if remaining > MAX_DUMP_BYTES:
        raise ValueError(f"{place}: Git blob exceeds {MAX_DUMP_BYTES} bytes")
    block = 1024 * 1024
    with TemporaryFile(mode="w+b") as raw:
        while remaining:
            chunk = source.read(min(remaining, block))
            if not chunk:
                raise ValueError(f"{place}: incomplete Git blob")
            raw.write(chunk)
            remaining -= len(chunk)
        if source.read(1) != b"\n":
            raise ValueError(f"{place}: incomplete Git blob")
        raw.seek(0)
        return decode_stream(raw, place)


def _commit_in(kb_dir: Path, commit: str) -> Commit:
    files = _held_in_commit(kb_dir, commit)
    settings = files.pop("kb.toml", None)
    return Commit(files, "" if settings is None else str(tomllib.loads(settings.decode("utf-8")).get("codec", "sqldump")))


def parse_take_key(key: str) -> tuple[str, tuple[Any, ...]]:
    """Parses a `--take KEY=COMMIT` row key into `(table, pk_tuple)`."""
    if key.startswith("deleted_row:"):
        rk = key.removeprefix("deleted_row:")
        parse_row_key(rk)
        return "deleted_row", (rk,)
    if key.startswith("evidence:"):
        rest = key.removeprefix("evidence:")
        if "#" in rest:
            base, _, seq = rest.rpartition("#")
            if seq.isascii() and seq.isdigit() and int(seq) >= 1:
                parse_row_key(base)
                return "evidence", (base, int(seq))
    tbl, parts = parse_row_key(key)
    if tbl == "evidence":
        if len(parts) != 2 or not parts[1].isascii() or not parts[1].isdigit() or int(parts[1]) < 1:
            raise ValueError(f"invalid evidence key: {key!r}")
        return "evidence", (parts[0], int(parts[1]))
    if tbl not in ("source", *DELETABLE, "chunk"):
        raise ValueError(f"table {tbl!r} is not supported by --take KEY=COMMIT: {key!r}")
    return tbl, parts


def _detail_matcher(table: str) -> Callable[[str], bool]:
    from gungye_wiki.adapters.codec import sqldump6

    if table == "source":
        return lambda t: t in ("source", "source_setting")
    if table == "node":
        return lambda t: t in (
            "node", "node_attr_extra", "node_function_signature", "node_function_param",
            "node_gap_candidate", "node_table_key", "node_table_key_column", "node_source_index_entry",
        ) or sqldump6.is_node_subtype(t)
    if table == "edge":
        return lambda t: t in ("edge", "edge_attr_extra") or sqldump6.is_edge_subtype(t)
    if table == "evidence":
        return lambda t: t in ("evidence", "evidence_locator", "evidence_locator_extra", "evidence_anchor", "evidence_anchor_extra")
    if table == "chunk":
        return lambda t: t in ("chunk", "chunk_locator", "chunk_locator_extra", "chunk_anchor", "chunk_anchor_extra")
    if table == "deleted_row":
        return lambda t: t in sqldump6._DEL_TABLES
    return lambda t: t == table


def _candidate_commits(kb_dir: Path) -> list[str]:
    seen: list[str] = []
    have: set[str] = set()
    for args in (
        ("log", "--format=%H", "-n30", "--", "dumps"),
        ("log", "--all", "--format=%H", "-n30", "--", "dumps"),
    ):
        try:
            raw = _git_in(kb_dir, *args).decode("ascii", errors="replace").split()
        except ValueError:
            continue
        for sha in raw:
            if is_commit(sha) and sha not in have:
                have.add(sha)
                seen.append(sha)
    return seen


def _index_parsed_commit(
    parsed: Mapping[str, list[dict[str, Any]]],
    uid_map: Mapping[str, list[int]],
    errs: Sequence[str],
    tables: set[str],
) -> tuple[
    dict[str, tuple[dict[tuple[Any, ...], tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
]:
    by_tbl: dict[str, tuple[dict[tuple[Any, ...], tuple[str, dict[str, Any]]], dict[str, tuple[str, dict[str, Any]]]]] = {}
    for tbl in tables:
        if tbl == "deleted_row":
            continue
        rows_t = parsed.get(tbl, ())
        uids_t = uid_map.get(tbl, ())
        if len(rows_t) != len(uids_t):
            continue
        by_pk: dict[tuple[Any, ...], tuple[str, dict[str, Any]]] = {}
        by_uid: dict[str, tuple[str, dict[str, Any]]] = {}
        for row, uid_int in zip(rows_t, uids_t, strict=True):
            utext = tsid.to_text(uid_int)
            pk = row_pk_tuple(tbl, row)
            rkey = f"evidence:{pk[0]}#{pk[1]}" if tbl == "evidence" else format_row_key(tbl, pk)
            if any(utext in e or rkey in e for e in errs):
                continue
            by_pk[pk] = (rkey, row)
            by_uid[utext] = (rkey, row)
        by_tbl[tbl] = (by_pk, by_uid)
    del_by_rk: dict[str, list[dict[str, Any]]] = {}
    del_by_uid: dict[str, list[dict[str, Any]]] = {}
    if "deleted_row" in tables:
        for row in parsed.get("deleted_row", ()):
            rk = str(row.get("row_key", ""))
            duid = str(row.get(UID, ""))
            del_by_rk.setdefault(rk, []).append(row)
            if duid:
                del_by_uid.setdefault(duid, []).append(row)
    return by_tbl, del_by_rk, del_by_uid


def _find_whole_states_batch(
    kb_dir: Path,
    entries: Sequence[tuple[str, str | None, str | None]],
    *,
    limit: int = 2,
) -> list[tuple[str, list[tuple[str, dict[str, Any]]]]]:
    """One-pass git walk returning `[(resolved_key, [(sha, row_dict), ...]), ...]` for all `entries`."""
    if _git_dir(kb_dir) is None or not entries:
        return [(k or "", []) for _, k, _ in entries]
    from gungye_wiki.adapters.codec import sqldump6

    parsed_entries: list[tuple[str, tuple[str, tuple[Any, ...]] | None, str | None]] = []
    tables_needed: set[str] = set()
    for tbl, key, ruid in entries:
        pkey: tuple[str, tuple[Any, ...]] | None = None
        if key:
            try:
                pkey = parse_take_key(key)
                tbl = pkey[0]
            except ValueError:
                parsed_entries.append((tbl, None, None))
                continue
        tables_needed.add(tbl)
        parsed_entries.append((tbl, pkey, ruid))
    if not tables_needed:
        return [(k or "", []) for _, k, _ in entries]
    matchers = [_detail_matcher(t) for t in sorted(tables_needed)]
    union_match = lambda name: any(m(name) for m in matchers)  # noqa: E731
    dumps = kb_dir / "dumps"
    cur_subset = {n: d for n, d in _files(dumps).items() if union_match(table_of(n))} if dumps.is_dir() else {}
    found: list[list[tuple[str, dict[str, Any]]]] = [[] for _ in entries]
    seen_sigs: list[set[str]] = [set() for _ in entries]
    resolved_keys: list[str] = [k or "" for _, k, _ in entries]
    pending = {idx for idx, (_, pkey, ruid) in enumerate(parsed_entries) if pkey is not None or ruid is not None}
    for sha in _candidate_commits(kb_dir):
        if not pending:
            break
        try:
            subset = _held_in_commit(kb_dir, sha, wanted=union_match)
        except ValueError:
            continue
        if not subset or subset == cur_subset:
            continue
        uid_map: dict[str, list[int]] = {}
        parsed, errs = sqldump6.parse_files(subset, strict=False, uids=uid_map, kb_dir=None)
        by_tbl, del_by_rk, del_by_uid = _index_parsed_commit(parsed, uid_map, errs, tables_needed)
        for idx in sorted(pending):
            tbl, pkey, ruid = parsed_entries[idx]
            hit: tuple[str, str, dict[str, Any]] | None = None
            if tbl == "deleted_row":
                matches = del_by_rk.get(str(pkey[1][0]), []) if pkey is not None else del_by_uid.get(ruid or "", [])
                if matches:
                    rkey = f"deleted_row:{matches[0]['row_key']}"
                    duids = [str(r.get(UID, "")) for r in matches]
                    if not any(rkey in e or any(d and d in e for d in duids) for e in errs):
                        summary = {"lines": len(matches), "n": max(int(r.get("n", 0)) for r in matches), "reason": matches[-1].get("reason") or ""}
                        hit = (rkey, canonical_json(matches), summary)
            elif tbl in by_tbl:
                by_pk, by_uid = by_tbl[tbl]
                pair = by_pk.get(pkey[1]) if pkey is not None else by_uid.get(ruid or "")
                if pair is not None:
                    hit = (pair[0], canonical_json(pair[1]), dict(pair[1]))
            if hit is None:
                continue
            rkey, sig, row_dict = hit
            if not resolved_keys[idx]:
                resolved_keys[idx] = rkey
            if sig not in seen_sigs[idx]:
                seen_sigs[idx].add(sig)
                found[idx].append((sha, row_dict))
                if len(found[idx]) >= limit:
                    pending.discard(idx)
    return list(zip(resolved_keys, found, strict=True))


def find_whole_commits(
    kb_dir: Path,
    table: str,
    key: str | None,
    row_uid: str | None = None,
    *,
    limit: int = 2,
) -> list[tuple[str, str]]:
    """Returns `[(resolved_key, full_sha), ...]` of commits holding the row whole (up to `limit` distinct states)."""
    [(rkey, states)] = _find_whole_states_batch(kb_dir, [(table, key, row_uid)], limit=limit)
    return [(rkey, sha) for sha, _ in states]


@dataclass(frozen=True)
class TornRow:
    """One torn row found in `dumps/` with candidate commits and row states that hold it whole."""

    key: str
    table: str
    row_uid: str | None
    problem: str
    commits: tuple[str, ...]
    states: tuple[tuple[str, dict[str, Any]], ...] = ()


def _norm_torn_key(key: str) -> tuple[str, tuple[Any, ...]] | str:
    try:
        return parse_take_key(key)
    except ValueError:
        return key


def _layout_v6_merge_files(emitted: Mapping[str, bytes], existing_names: Iterable[str]) -> Files:
    from gungye_wiki.adapters.codec import sqldump6

    laid = sqldump6.laid_out_files(emitted, existing_names)
    emitted_tables = {table_of(n) for n in laid}
    for name in existing_names:
        if table_of(name) not in emitted_tables and "/" not in name:
            laid.setdefault(name, b"")
    return laid


def find_torn_rows(kb_dir: Path, dump_format: str) -> list[TornRow]:
    """Inspects current `dumps/` for torn `sqldump-6` rows without touching anything."""
    if dump_format != "sqldump-6":
        return []
    from gungye_wiki.adapters.codec import sqldump6

    there = _files(kb_dir / "dumps")
    raw_torn: list[dict[str, Any]] = []
    sqldump6.parse_files(there, strict=False, uids={}, kb_dir=kb_dir, torn=raw_torn)
    return _resolve_torn(kb_dir, raw_torn)


def _resolve_torn(kb_dir: Path, raw_torn: list[dict[str, Any]]) -> list[TornRow]:
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in raw_torn:
        tbl = str(entry["table"])
        ident = (tbl, str(entry["key"] or entry["row_uid"] or ""))
        if ident in seen:
            continue
        seen.add(ident)
        deduped.append(entry)
    batch = _find_whole_states_batch(
        kb_dir,
        [(str(e["table"]), e["key"], e["row_uid"]) for e in deduped],
        limit=2,
    )
    out: list[TornRow] = []
    for entry, (rkey, states) in zip(deduped, batch, strict=True):
        tbl = str(entry["table"])
        ruid = entry["row_uid"]
        resolved = entry["key"] or rkey or f"{tbl} {UID} {ruid or '?'}"
        out.append(TornRow(
            key=resolved,
            table=tbl,
            row_uid=ruid,
            problem=str(entry["problem"]),
            commits=tuple(sha for sha, _ in states),
            states=tuple(states),
        ))
    return out


def _refuse_if_purged(kb_dir: Path, key: str, tbl: str, pk: tuple[Any, ...], cur_del_lines: list[dict[str, Any]]) -> None:
    if not cur_del_lines:
        return
    if tbl not in (*DELETABLE, "evidence", "deleted_row"):
        return
    dels = Deletions(cur_del_lines, deleted._moves(kb_dir, cur_del_lines, include_seen=True))
    owner = key if tbl in DELETABLE else str(pk[0])
    # The taken commit can predate a move that all current deletion lines have seen.
    current = _moved_key(owner, follow(dels.moves, ()))
    check_keys = list(dict.fromkeys((owner, current)))
    for name in tuple(check_keys):
        check_keys.extend(f"node:{node}" for node in parent_nodes(*parse_row_key(name)))
    for ck in check_keys:
        if dels.status(ck) == PURGED:
            raise ValueError(f"{key} was purged ({ck}) and cannot be restored from an older commit")


def _line_moved_key(ln: Mapping[str, Any], ordered_moves: Sequence[Move]) -> str:
    seen = json.loads(str(ln.get("moves") or "[]"))
    return _moved_key(str(ln["row_key"]), follow(ordered_moves, seen))


def _screen_taken_rows(
    resolved_takes: Sequence[tuple[str, str, tuple[Any, ...], str, DumpState]],
    before_rows: Mapping[str, list[dict[str, Any]]],
    rows_by_table: Mapping[str, list[dict[str, Any]]],
    del_lines: Sequence[dict[str, Any]],
    guard: Callable[[Rows, Rows, Any], Any] | None,
    personal: Any,
    moves: Sequence[Move] = (),
) -> list[str]:
    taken_set = {(tbl, pk) for _, tbl, pk, _, _ in resolved_takes if tbl in TABLE_ORDER}
    taken_keys = list(taken_set)
    stored_without = Rows({
        tbl: [r for r in before_rows.get(tbl, ()) if (tbl, row_pk_tuple(tbl, r)) not in taken_set]
        for tbl in TABLE_ORDER
    })
    after_obj = Rows(dict(rows_by_table))
    others = guard(after_obj, stored_without, taken_keys) if guard is not None else None
    _, refused = refuse_rows(after_obj, stored_without, others)
    errs = [r.format() for r in refused]
    patterns = getattr(personal, "patterns", ()) if personal is not None else ()
    ordered = in_order(moves)
    to_current = follow(ordered, ())

    def check_personal(key: str, table: str, row: dict[str, Any]) -> None:
        if personal is not None:
            for txt in texts_of(table, row):
                if found := find_personal(txt, patterns):
                    errs.append(f"{key}: personal data found ({found[0].kind})")

    for key, tbl, pk, _, _ in resolved_takes:
        owner = str(pk[0]) if tbl == "deleted_row" else key
        owner_cur = _moved_key(owner, to_current) if tbl == "deleted_row" or tbl in DELETABLE else owner
        cur_pk = parse_row_key(owner_cur)[1] if tbl in DELETABLE else pk
        live = [row for row in rows_by_table.get(tbl, ()) if row_pk_tuple(tbl, row) in (pk, cur_pk)]
        if tbl != "deleted_row" and (live or tbl not in DELETABLE):
            for row in live:
                check_personal(key, tbl, row)
            continue
        for ln in del_lines:
            if _line_moved_key(ln, ordered) != owner_cur:
                continue
            for entries in Deletions([ln]).entries.values():
                for entry in entries:
                    held_rows = {t: list(items) for t, items in entry.content.rows.items()}
                    if entry.line.get("reason"):
                        # Like Deletions.held(), but check every line copied verbatim from the commit.
                        held_rows.setdefault("node", []).append({
                            "id": "", "type": "", "label": "", "summary": str(entry.line["reason"]),
                            "attrs_json": "{}", "origin": "owner", "confidence": "heuristic",
                        })
                    content = Rows(held_rows)
                    others = guard(content, Rows.empty(), ()) if guard is not None else None
                    errs.extend(r.format() for r in refuse_rows(content, Rows.empty(), others)[1])
                    for table, items in held_rows.items():
                        for item in items:
                            check_personal(key, table, item)
    return list(dict.fromkeys(errs))


def _companion_notes(
    kb_dir: Path,
    resolved_takes: Sequence[tuple[str, str, tuple[Any, ...], str, DumpState]],
    rows_by_table: Mapping[str, list[dict[str, Any]]],
    del_lines: Sequence[dict[str, Any]],
    moves: Sequence[Move] | None = None,
) -> list[str]:
    notes: list[str] = []
    resolved_moves = in_order(deleted._moves(kb_dir, del_lines, include_seen=True) if moves is None else moves)
    dels = Deletions(del_lines, resolved_moves) if del_lines else None
    for key, tbl, _, _, cstate in resolved_takes:
        if tbl not in DELETABLE:
            continue
        cur_key = _moved_key(key, follow(resolved_moves, ()))
        is_deleted = dels is not None and dels.status(cur_key) == DELETED
        cur_ev = {canonical_json({k: v for k, v in r.items() if k not in ("row_key", "seq")}) for r in rows_by_table.get("evidence", ()) if r.get("row_key") in (key, cur_key)}
        cur_rev = {canonical_json({k: v for k, v in r.items() if k not in ("row_key", "round")}) for r in rows_by_table.get("review", ()) if r.get("row_key") in (key, cur_key)}
        miss_ev = sum(
            1 for r in cstate.rows.table("evidence")
            if r.get("row_key") in (key, cur_key) and canonical_json({k: v for k, v in r.items() if k not in ("row_key", "seq")}) not in cur_ev
        )
        miss_rev = sum(
            1 for r in cstate.rows.table("review")
            if r.get("row_key") in (key, cur_key) and canonical_json({k: v for k, v in r.items() if k not in ("row_key", "round")}) not in cur_rev
        )
        if is_deleted:
            notes.append(
                f"note {key}: --take brings the row and its details; a deletion record still hides it "
                f"(missing here: {miss_ev} evidence, {miss_rev} review). "
                f"To restore the rest, run: uv run scripts/restore.py {quoted(cur_key)} --kb {quoted(str(kb_dir))}"
            )
        elif miss_ev or miss_rev:
            notes.append(
                f"note {key}: --take brings the row and its details only; "
                f"{miss_ev} evidence and {miss_rev} review row(s) from that commit are not brought back "
                f"(use --take {quoted(f'evidence:{key}#<seq>=<commit>')} for evidence, or uv run scripts/restore.py {quoted(cur_key)} --kb {quoted(str(kb_dir))} if deleted)"
            )
    return notes


def _replace_row_from_commit(
    key: str,
    tbl: str,
    pk: tuple[Any, ...],
    sha: str,
    cstate: DumpState,
    rows_by_table: dict[str, list[dict[str, Any]]],
    uids_by_table: dict[str, list[int]],
    del_lines: list[dict[str, Any]],
    moves: Sequence[Move] = (),
) -> None:
    src_rows = [] if tbl == "deleted_row" else [r for r in cstate.rows.table(tbl) if row_pk_tuple(tbl, r) == pk]
    if src_rows:
        src_row = src_rows[0]
        src_uid = cstate.uids[(tbl, pk)]
        keep_r: list[dict[str, Any]] = []
        keep_u: list[int] = []
        for r, u in zip(rows_by_table[tbl], uids_by_table[tbl], strict=True):
            if row_pk_tuple(tbl, r) != pk and u != src_uid:
                keep_r.append(r)
                keep_u.append(u)
        keep_r.append(src_row)
        keep_u.append(src_uid)
        rows_by_table[tbl] = keep_r
        uids_by_table[tbl] = keep_u
        return
    if (tbl == "deleted_row" or tbl in DELETABLE) and cstate.deletions is not None:
        ordered = in_order(moves)
        owner = str(pk[0]) if tbl == "deleted_row" else key
        current = _moved_key(owner, follow(ordered, ()))
        src_del = [ln for ln in cstate.deletions.lines() if _line_moved_key(ln, ordered) == current]
        if src_del:
            if tbl in DELETABLE:
                cur_pk = parse_row_key(current)[1]
                kept = [(r, u) for r, u in zip(rows_by_table[tbl], uids_by_table[tbl], strict=True)
                        if row_pk_tuple(tbl, r) not in (pk, cur_pk)]
                rows_by_table[tbl] = [r for r, _ in kept]
                uids_by_table[tbl] = [u for _, u in kept]
            del_lines[:] = [ln for ln in del_lines if _line_moved_key(ln, ordered) != current] + src_del
            return
    raise ValueError(f"commit {sha[:12]} does not hold {key}")


def _take_diff_lines(before_rows: Mapping[str, list[dict[str, Any]]], after_rows: Mapping[str, list[dict[str, Any]]]) -> list[str]:
    summary: list[str] = []
    for tbl in TABLE_ORDER:
        bmap = {row_pk_tuple(tbl, r): r for r in before_rows.get(tbl, ())}
        amap = {row_pk_tuple(tbl, r): r for r in after_rows.get(tbl, ())}
        new = len(amap.keys() - bmap.keys())
        changed = sum(1 for k in amap.keys() & bmap.keys() if amap[k] != bmap[k])
        gone = len(bmap.keys() - amap.keys())
        if new or changed or gone:
            summary.append(f"{tbl}: {len(amap)} rows, {new} new, {changed} changed, {gone} gone")
    return summary


def plan_commit_takes(
    kb_dir: Path,
    dump_format: str,
    codec_factory: Callable[[], Any],
    chosen: Mapping[str, str],
    *,
    guard: Callable[[Rows, Rows, Any], Any] | None = None,
    personal: Any = None,
) -> tuple[Files, list[TornRow], list[str], list[str]]:
    """Returns `(new_files, open_torn_rows, summary_lines, refused)` for `--take KEY=COMMIT`."""
    if dump_format != "sqldump-6":
        raise ValueError(f"--take KEY=COMMIT is only needed for sqldump-6, not {dump_format}")
    from gungye_wiki.adapters.codec import sqldump6

    dumps = kb_dir / "dumps"
    there = _files(dumps)
    for name, data in there.items():
        if any(line.startswith(_MARKS) for line in _lines(data.decode("utf-8", "replace"))):
            raise ValueError(f"conflict markers remain in {path_of(name)}; resolve them or abort the merge first")
    resolved_takes: list[tuple[str, str, tuple[Any, ...], str, DumpState]] = []
    for key, ref in chosen.items():
        tbl, pk = parse_take_key(key)
        sha = _git_in(kb_dir, "rev-parse", f"{ref}^{{commit}}").decode("ascii").strip()
        held = _commit_in(kb_dir, sha)
        if held.dump_format != dump_format:
            raise ValueError(f"commit {sha[:12]} has format {held.dump_format or 'none'}, expected {dump_format}")
        cstate = state_in(dumps, held.files, DUMP_FORMATS[dump_format], dump_format)
        resolved_takes.append((key, tbl, pk, sha, cstate))
    cur_uids: dict[str, list[int]] = {}
    raw_torn: list[dict[str, Any]] = []
    cur_parsed, cur_errs = sqldump6.parse_files(there, strict=False, uids=cur_uids, kb_dir=kb_dir, torn=raw_torn)
    chosen_keys = {parse_take_key(k) for k in chosen}
    open_torn = [tr for tr in _resolve_torn(kb_dir, raw_torn) if _norm_torn_key(tr.key) not in chosen_keys]
    if open_torn:
        return {}, open_torn, [], []
    torn_msgs = {str(e["problem"]) for e in raw_torn}
    fatal = [e for e in cur_errs if e not in torn_msgs and e != "empty input"]
    if fatal:
        return {}, [], [], fatal
    cur_del_lines = list(cur_parsed.get("deleted_row", ()))
    for key, tbl, pk, _, _ in resolved_takes:
        _refuse_if_purged(kb_dir, key, tbl, pk, cur_del_lines)
    rows_by_table = {tbl: list(cur_parsed.get(tbl, ())) for tbl in TABLE_ORDER}
    uids_by_table = {tbl: list(cur_uids.get(tbl, ())) for tbl in TABLE_ORDER}
    for tbl in TABLE_ORDER:
        if len(rows_by_table[tbl]) != len(uids_by_table[tbl]):
            return {}, [], [], [f"{path_of(tbl)}: row/uid count mismatch; cannot rewrite safely"]
    before_rows = {tbl: list(rows_by_table[tbl]) for tbl in TABLE_ORDER}
    del_lines = list(cur_del_lines)
    moves = in_order(deleted._moves(kb_dir, (), include_seen=True))
    for key, tbl, pk, sha, cstate in resolved_takes:
        _replace_row_from_commit(key, tbl, pk, sha, cstate, rows_by_table, uids_by_table, del_lines, moves=moves)
    screened = _screen_taken_rows(resolved_takes, before_rows, rows_by_table, del_lines, guard, personal, moves=moves)
    if screened:
        return {}, [], [], screened
    notes = _companion_notes(kb_dir, resolved_takes, rows_by_table, del_lines, moves=moves)
    emitted = _layout_v6_merge_files(
        sqldump6.encode_tables(
            rows_by_table,
            uids_by_table,
            times=cur_parsed.get(TIME, ()),
            notes=cur_parsed.get(NOTE, ()),
            deleted_lines=del_lines,
        ),
        there.keys(),
    )
    with files_apart(emitted, kb_dir) as tmp_dumps:
        codec = codec_factory()
        with codec.look(str(tmp_dumps)) as rows:
            if refused := [f"{rkey}: {why}" for _, rkey, why in rows.refused()]:
                return {}, [], [], refused
        with codec.change(str(tmp_dumps)) as unit:
            if said := unit.keep():
                return {}, [], [], [r.format() for r in said]
        result = _files(tmp_dumps)
        try:
            checked = state_in(tmp_dumps, result, DUMP_FORMATS[dump_format], dump_format)
        except ValueError as exc:
            return {}, [], [], [str(exc)]
        if checked.format_errors not in ([], ["empty input"]):
            return {}, [], [], checked.format_errors
    return result, [], [*_take_diff_lines(before_rows, rows_by_table), *notes], []


def apply_commit_takes(kb_dir: Path, codec: Any, files: Files, now: datetime) -> Path:
    """Replaces `dumps/` with `files` under the wiki lock after making a backup."""
    dumps = kb_dir / "dumps"
    with codec.locked(str(dumps)):
        refuse_while_git_writes(dumps)
        there = _files(dumps)
        kept = OldWiki(kb_dir, codec).back_up("merge", now)
        file_tables = {table_of(n) for n in files}
        changed: dict[str, bytes | None] = {path_of(name): data for name, data in files.items() if there.get(name) != data}
        for name in there:
            if name not in files:
                if "/" in name or table_of(name) in file_tables:
                    changed[path_of(name)] = None
                elif there[name] != b"":
                    changed[path_of(name)] = b""

        def look_again(_: Path) -> None:
            if _files(dumps) != there:
                raise ChangedMeanwhile(f"the files in {dumps} changed while this was written; nothing was written, run this again")

        if changed:
            _replace(dumps, codec.tables, changed, look_again)
        return kept


class StoppedMerge:
    """`codec`: makes one of this format whose database lies in memory alone."""

    def __init__(self, kb_dir: Path, dump_format: str, codec: Callable[[], Any]) -> None:
        self.kb_dir, self.dumps, self.dump_format, self._codec = kb_dir, kb_dir / "dumps", dump_format, codec
        self.committed = False
        git = _git_dir(kb_dir)
        mark = git / "MERGE_HEAD" if git else None
        heads = mark.read_text(encoding="ascii", errors="replace").split() if mark and mark.is_file() else []
        if len(heads) == 1 and is_commit(heads[0]):
            self.commits = {OURS: self._git("rev-parse", "HEAD").decode("ascii").strip(), THEIRS: heads[0]}
            return
        in_progress = bool(heads) or (
            git is not None
            and any((git / name).exists() for name in ("REBASE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD"))
        )
        if not in_progress:
            line: list[str] = []
            with suppress(ValueError):
                line = self._git("log", "-1", "--format=%x01%H %cI %P", "HEAD").decode("ascii").lstrip("\x01").split()
            if len(line) == 4 and is_commit(line[0]) and is_commit(line[2]) and is_commit(line[3]):
                self.committed = True
                self.commits = {OURS: line[2], THEIRS: line[3]}
                return
        raise NoMerge("git has stopped no merge of two branches in this repository. Start it with git merge; of a rebase or a cherry-pick "
                      "this command knows nothing, so end that first with git rebase --abort or git cherry-pick --abort")

    def _git(self, *args: str, given: bytes | None = None) -> bytes:
        return _git_in(self.kb_dir, *args, given=given)

    # What git holds

    def _bases(self) -> list[str]:
        """Every newest commit that both sides come from: more than one where the branches were joined crosswise before."""
        def before(commit: str) -> list[str]:
            return self._git("log", "--topo-order", "--format=%H", commit).decode("ascii").split()

        ours, theirs = before(self.commits[OURS]), set(before(self.commits[THEIRS]))
        common, found = [commit for commit in ours if commit in theirs], []
        while common:
            found.append(common[0])
            older = set(before(common[0]))
            common = [commit for commit in common if commit not in older]
        return found

    def _held(self, commit: str) -> Files:
        """The files of the wiki in a commit or a tree, and its kb.toml under that name."""
        return _held_in_commit(self.kb_dir, commit)

    def _commit(self, commit: str) -> Commit:
        return _commit_in(self.kb_dir, commit)

    @cached_property
    def read(self) -> dict[str, Commit]:
        found = {side: self._commit(commit) for side, commit in self.commits.items()}
        for side, held in found.items():
            if held.dump_format != self.dump_format:
                other = held.dump_format or "none, for it holds no knowledge base here"
                raise ValueError(f"{side} has the format {other} and kb.toml names {self.dump_format}: two formats are not joined. Take the merge back with "
                                 "git merge --abort, move the older branch with uv run scripts/migrate.py --format --kb <dir>, then merge again")
        return found

    @cached_property
    def before(self) -> list[Commit]:
        return [self._commit(commit) for commit in self._bases()]

    def _side(self, files: Files, dump_format: str) -> Side:
        return side_of(state_in(self.dumps, files, DUMP_FORMATS[self.dump_format], dump_format), self.dump_format)

    def sides(self) -> tuple[list[Side], Side, Side]:
        """(the commits that both come from, ours, theirs)."""
        def side(held: Commit) -> Side:
            if held.dump_format and held.dump_format not in DUMP_FORMATS:
                raise ValueError(f"the commit that both branches come from has the format {held.dump_format}, whose rows have no numbers: "
                                 "they cannot be compared one by one")
            return self._side(held.files, held.dump_format or self.dump_format)

        return [side(held) for held in self.before], side(self.read[OURS]), side(self.read[THEIRS])

    def unmerged(self) -> list[str]:
        """The places outside `dumps/` where git still has a conflict, from the top of the repository on."""
        ours = {path for path, _ in self._status("dumps")}
        return [path for path, state in self._status() if state in _UNMERGED and path not in ours]

    def _status(self, *places: str) -> list[tuple[str, str]]:
        """(path, the two letters of git)."""
        said = iter(self._git("status", "--porcelain", "-z", "--untracked-files=all", *(["--", *places] if places else [])).decode("utf-8", "replace").split("\0"))
        found = []
        for entry in said:
            if entry:
                found.append((entry[3:], entry[:2]))
                if entry[0] in "RC":  # the older name follows
                    next(said, None)
        return found

    # What was written since git stopped

    def _left_by_git(self) -> Files | None:
        """The files as git left them, with its marks where it found a conflict; None: that is not known. Git writes over its note of it
        when it joins something else meanwhile, as `git stash apply` does: then a line is there that neither side has, or one is not that
        both have."""
        if self.committed:
            try:
                files = self._held("HEAD")
            except ValueError:
                return None
        else:
            git = _git_dir(self.kb_dir)
            note = git / "AUTO_MERGE" if git else None
            said = note.read_text(encoding="ascii", errors="replace").strip() if note and note.is_file() else ""
            if not is_commit(said):
                return None
            try:
                files = self._held(said)
            except ValueError:  # git has cleaned it away
                return None
        files.pop("kb.toml", None)
        left, ours, theirs, *before = (_lines_of(some) for some in (files, *(held.files for held in (*self.read.values(), *self.before))))
        for table in {*left, *ours, *theirs}:
            one, two = ours.get(table, set()), theirs.get(table, set())  # the older lines stand between the marks too, if the user wants that
            if not one & two <= left.get(table, set()) <= one.union(two, *(lines.get(table, ()) for lines in before)):
                return None
        return files

    def _written(self, there: Files, joined: Files, left: Files | None) -> tuple[list[str], list[str]]:
        """(the tables, the rows) that a person or a command wrote since: they are neither as git `left` them nor as they are joined.

        A table with the lines of one of the two was not touched. Of the others the rows are compared, with what they are nearer to: a
        command that writes puts all lines in order."""
        here, *known = [_lines_of(files) for files in (there, joined, left) if files is not None]
        if self.dump_format == "sqldump-6":
            candidate_tables: list[str] = sorted({*here, *(t for lines in known for t in lines)})
        else:
            candidate_tables = list(DUMP_FORMATS[self.dump_format])
        touched = [table for table in candidate_tables if all(here.get(table, set()) != lines.get(table, set()) for lines in known)]
        if not touched:
            return [], []
        try:
            now = self._side(there, self.dump_format)
        except ValueError:  # marks of git are in it still, or a hand wrote what is no row
            lines = [(table, line) for table in touched for line in sorted(here.get(table, set()) ^ known[-1].get(table, set()))]
            return touched, list(dict.fromkeys(name for table, line in lines if (name := _named(table, line))))
        found = [written(self._side(joined, self.dump_format), now, touched)]
        if left is not None:
            with suppress(ValueError):  # git left a conflict
                found.append(written(self._side(left, self.dump_format), now, touched))
        rows = min(found, key=len)
        return touched if rows else [], rows

    def refuse_written(self, joined: Files) -> None:
        """What was written into the files beside the merge is in no commit, and would be lost. Whether it is in the index says nothing."""
        there = _files(self.dumps)
        if there == joined:
            return
        left = self._left_by_git()
        tables, rows = self._written(there, joined, left)
        files = [path_of(table) for table in tables] or [
            path for path, state in self._status("dumps") if state not in _UNMERGED and state[1] != " " and path.endswith(".sql")]
        if not files:
            return
        named = "".join(f"\n  {mask_values(one_line(row))}" for row in rows[:_SHOWN]) + (f"\n  and {len(rows) - _SHOWN} more" if len(rows) > _SHOWN else "")
        folder = str(self.kb_dir)
        why = "changed since git merged it, and that is in no commit" if left is not None else (
            "may have changed since the merge stopped: git 2.34 or newer notes how it left the files, and here is no such note of this merge")
        raise ValueError(
            f"{', '.join(files[:3])} {why}: nothing was written.{' It would be lost:' if named else ''}{named}\n"
            f"Where the files have no marks of a conflict they are whole, and to keep all that is in them and end the merge, run this{in_powershell(folder)}: "
            f"git -C {quoted(folder)} add -A dumps, then git -C {quoted(folder)} commit --no-edit\n"
            "Else copy what you need to another place, take the merge back with git merge --abort, and merge again")

    # The joined rows

    def _laid(self, tables: Mapping[str, list[dict[str, Any]]]) -> Files:
        """The files with these rows, each with its number. A table that one side has in parts stays in parts."""
        if self.dump_format == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6
            from gungye_wiki.domain.model import TABLE_ORDER

            rows_by_table = {
                table: [{k: v for k, v in row.items() if k != UID} for row in tables.get(table, ())]
                for table in TABLE_ORDER
            }
            uids_by_table = {
                table: [row[UID] for row in tables.get(table, ())]
                for table in TABLE_ORDER
            }
            return _layout_v6_merge_files(
                sqldump6.encode_tables(
                    rows_by_table,
                    uids_by_table,
                    times=tables.get(TIME, ()),
                    notes=tables.get(NOTE, ()),
                    deleted_lines=tables.get(GONE, ()),
                ),
                [name for held in self.read.values() for name in held.files],
            )
        digits = {table: max(digits_of(name) for name in names) for held in self.read.values() for table, names in by_table(held.files).items()}
        files: Files = {}
        for table in DUMP_FORMATS[self.dump_format]:
            rows = tables.get(table, [])
            if not rows and table not in digits:
                continue
            lines = zip(rows, _encoded(table, columns_of(table, self.dump_format), rows), strict=True)
            files |= {name: file_of(some) for name, some in laid_out(table, lines, digits.get(table, 0), self.dump_format).items()}
        return files

    def _refused(self, files: Files) -> set[tuple[str, str]]:
        with files_apart(files, self.kb_dir) as dumps, self._codec().look(str(dumps)) as rows:
            return {(key, why) for _, key, why in rows.refused()}

    def made(self, joined: Joined) -> tuple[Files, list[str]]:
        """(the files as a write leaves them, what SQLite refuses of the joined rows and of neither side)."""
        tables = {table: [{**row, UID: tsid.to_text(uid)} for row, uid in rows] for table, rows in joined.rows.items()}
        tables |= {GONE: joined.lines[GONE], TIME: joined.lines[TIME]}
        tables[NOTE] = [{**line, UID: tsid.to_text(note_number(line))} for line in joined.lines[NOTE]]
        with files_apart(self._laid(tables), self.kb_dir) as dumps:
            codec = self._codec()
            with codec.look(str(dumps)) as rows:
                refused = {(key, why) for _, key, why in rows.refused()}
            if refused:
                refused -= self._refused(self.read[OURS].files) | self._refused(self.read[THEIRS].files)
            if refused:
                return {}, [f"{key}: {why}" for key, why in sorted(refused)]
            with codec.change(str(dumps)) as unit:
                if said := unit.keep():
                    return {}, [refusal.format() for refusal in said]
            result = _files(dumps)
            try:
                checked = state_in(dumps, result, DUMP_FORMATS[self.dump_format], self.dump_format)
            except ValueError as exc:
                return {}, [str(exc)]
            if checked.format_errors not in ([], ["empty input"]):
                return {}, checked.format_errors
            return result, []

    def stands(self, files: Files) -> bool:
        """Whether the wiki has these files already."""
        return _files(self.dumps) == files

    def put(self, codec: Any, files: Files, now: datetime) -> Path:
        """Exchanges the files, all or none. Returns where those of before are kept. `codec`: the one of the wiki, which has its lock."""
        with codec.locked(str(self.dumps)):
            refuse_while_git_writes(self.dumps)
            there = _files(self.dumps)
            self.refuse_written(files)
            kept = OldWiki(self.kb_dir, codec).back_up("merge", now)
            changed: dict[str, bytes | None] = {path_of(name): data for name, data in files.items() if there.get(name) != data}
            if self.dump_format == "sqldump-6":
                file_tables = {table_of(n) for n in files}
                for name in there:
                    if name not in files:
                        if "/" in name or table_of(name) in file_tables:
                            changed[path_of(name)] = None
                        elif there[name] != b"":
                            changed[path_of(name)] = b""
            else:
                changed |= {path_of(name): None for name in there if name not in files}

            def look_again(_: Path) -> None:
                if _files(self.dumps) != there:
                    raise ChangedMeanwhile(f"the files in {self.dumps} changed while this was written; nothing was written, run this again")

            if changed:
                _replace(self.dumps, codec.tables, changed, look_again)
            return kept
