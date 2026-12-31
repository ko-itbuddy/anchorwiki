"""`migrate.py --merge`: finishes a merge of two branches that git has stopped, row by row."""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.git_merge import NoMerge, StoppedMerge, TornRow, apply_commit_takes, find_torn_rows, plan_commit_takes
from gungye_wiki.application.move_rest_uc import NEED_LOOK
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.row_merge import OURS, SIDES, THEIRS, Part, Row, differences, join, unknown_answers
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.told import one_line
from scripts import _wiring


def _parse_take(values: Sequence[str]) -> dict[str, str]:
    chosen: dict[str, str] = {}
    for value in values:
        key, _, target = value.rpartition("=")
        if not key or not target:
            raise ValueError(f"--take wants <row_key>=ours, <row_key>=theirs, or <row_key>=<commit>, got {value!r}")
        if chosen.setdefault(key, target) != target:
            raise ValueError(f"two answers for one row: {key}")
    return chosen


def _command(kb: str, chosen: Mapping[str, str], apply: bool = False) -> str:
    takes = [f"{key}={side}" for key, side in chosen.items()]
    words = [f"run this{in_powershell(kb, *takes)}: uv run scripts/migrate.py --merge", *(f"--take {quoted(take)}" for take in takes)]
    return " ".join([*words, *(["--apply"] if apply else []), f"--kb {quoted(kb)}"])


def _shown(row: Row | None, columns: Sequence[str]) -> str:
    if row is None:
        return "does not have it"
    return mask_values(one_line(", ".join(f"{column}: {row[column]}" for column in columns)))


def _say_open(kb: str, parts: Mapping[str, Sequence[Part]], chosen: Mapping[str, str]) -> None:
    for key, some in parts.items():
        print(mask_values(one_line(f"open: {key}")))
        for part in some:
            print(f"  {one_line(part.what)}")
            for side, row in ((OURS, part.ours), (THEIRS, part.theirs)):
                print(f"    {side + ':':8}{_shown(row, part.differing())}")
    print(f"nothing written: {len(parts)} open. Both sides changed these rows differently, or one deleted what the other changed or still names.")
    if len(parts) > 1:
        print(f"Every row is answered by itself: in the command below, write {OURS} or {THEIRS} behind its name.")
    print("A row is taken whole, with its evidence; the reviews of both sides stay.")
    for side in SIDES:
        print(f"to take {side}, {_command(kb, {**chosen, **dict.fromkeys(parts, side)})}")


def refuse_settings_in_conflict(kb: str) -> None:
    """Before the knowledge base is opened, which would say only that a line of kb.toml cannot be read."""
    if any(line.startswith("<<<<<<< ") for line in (Path(kb) / "kb.toml").read_text(encoding="utf-8").splitlines()):
        raise ValueError("kb.toml itself is in conflict: put it right by hand first, then run this again")


def _torn_diff_cols(states: Sequence[tuple[str, Mapping[str, Any]]]) -> list[str]:
    if len(states) >= 2:
        keys = list(dict.fromkeys(k for _, d in states for k in d))
        diff = [k for k in keys if len({str(d.get(k)) for _, d in states}) > 1]
        if diff:
            return diff
    return [k for k, v in states[0][1].items() if v not in (None, "", "{}")] if states else []


def _say_torn(kb: str, torn: Sequence[TornRow], chosen: Mapping[str, str] | None = None) -> None:
    for item in torn:
        print(mask_values(one_line(f"open: {item.key}")))
        print(f"  {mask_values(one_line(item.problem))}")
        cols = _torn_diff_cols(item.states)
        for sha, data in item.states:
            detail = _shown(dict(data), cols) if cols else ""
            print(f"    {sha[:12]}: {detail}" if detail else f"    whole in: {sha[:12]}")
    print(f"nothing written: {len(torn)} open torn row(s).")
    if all(len(item.commits) == 1 for item in torn):
        takes = {**dict(chosen or {}), **{item.key: item.commits[0][:12] for item in torn}}
        print(f"to restore each whole row from its commit, {_command(kb, takes)}")
    elif len(torn) == 1 and len(torn[0].commits) >= 2:
        item = torn[0]
        print("multiple whole states exist; choose one commit:")
        for sha in item.commits:
            print(f"to take {sha[:12]}, {_command(kb, {**dict(chosen or {}), item.key: sha[:12]})}")
    elif any(len(item.commits) >= 2 for item in torn):
        print("multiple whole states exist for at least one row; choose a commit for each with --take '<row_key>=<commit>'.")
    else:
        print("supply --take '<row_key>=<commit>' with a commit that holds each row whole.")


def _merge_from_commits(ctx: _wiring.KBContext, chosen: Mapping[str, str], apply: bool) -> int:
    folder = str(ctx.kb_dir)
    files, open_torn, summary, refused = plan_commit_takes(
        ctx.kb_dir,
        ctx.cfg.codec,
        lambda: _wiring.codec_apart(ctx),
        chosen,
        guard=ctx.peers.refuse if ctx.peers is not None else None,
        personal=ctx.cfg.personal,
    )
    if open_torn:
        _say_torn(folder, open_torn, chosen)
        return NEED_LOOK
    if refused:
        print(f"FAIL migrate --merge: nothing was written ({len(refused)} error(s)):", file=sys.stderr)
        for line in refused:
            print(mask_values(one_line(line)), file=sys.stderr)
        return 1
    for line in summary:
        print(line)
    if not apply:
        print(f"preview migrate --merge: nothing is open and nothing was written. To write it, {_command(folder, chosen, apply=True)}")
        return 0
    kept = apply_commit_takes(ctx.kb_dir, ctx.codec, files, ctx.clock.now())
    print("ok migrate --merge applied")
    print(f"the files of before: {one_line(kept)}")
    return _checked(folder)


def merge(ctx: _wiring.KBContext, take: Sequence[str], apply: bool) -> int:
    chosen = _parse_take(take)
    folder = str(ctx.kb_dir)
    if any(value not in SIDES for value in chosen.values()):
        if ctx.cfg.codec != "sqldump-6":
            bad = next(f"{k}={v}" for k, v in chosen.items() if v not in SIDES)
            raise ValueError(f"--take wants <row_key>=ours or <row_key>=theirs, got {bad!r}")
        if any(value in SIDES for value in chosen.values()):
            raise ValueError("--take cannot mix ours/theirs with commit hashes")
        return _merge_from_commits(ctx, chosen, apply)
    try:
        stopped = StoppedMerge(
            ctx.kb_dir, ctx.cfg.codec, lambda: _wiring.codec_apart(ctx))
    except NoMerge:
        if not chosen and (torn := find_torn_rows(ctx.kb_dir, ctx.cfg.codec)):
            _say_torn(folder, torn)
            return NEED_LOOK
        raise
    bases, ours, theirs = stopped.sides()
    joined = join(bases, ours, theirs, chosen)
    print(f"{OURS}: the branch you are on, {stopped.commits[OURS][:12]}. {THEIRS}: the branch that comes in, {stopped.commits[THEIRS][:12]}.")
    if unknown := unknown_answers(joined, chosen):
        raise ValueError(f"--take names what is not open: {', '.join(unknown)}")
    if joined.open:
        _say_open(folder, joined.open, chosen)
        return NEED_LOOK
    files, refused = stopped.made(joined)
    if refused:
        print(f"FAIL migrate --merge: nothing was written. The joined rows break {len(refused)} rules that neither side breaks alone:", file=sys.stderr)
        for line in refused:
            print(mask_values(one_line(line)), file=sys.stderr)
        return 1
    stopped.refuse_written(files)
    if joined.left:
        print(f"written on one side and not among the joined rows ({len(joined.left)}):")
        for line in joined.left:
            print(f"  {mask_values(one_line(line))}")
    for table, count, new, changed, gone in differences(ours, joined):
        print(f"{table}: {count} rows, {new} new, {changed} changed, {gone} gone against {OURS}")
    if stopped.stands(files):
        print("ok migrate --merge: the files hold the joined rows already")
    elif not apply:
        print(f"preview migrate --merge: nothing is open and nothing was written. To write it, {_command(folder, chosen, apply=True)}")
        return 0
    else:
        kept = stopped.put(ctx.codec, files, ctx.clock.now())
        print("ok migrate --merge applied")
        print(f"the files of before: {one_line(kept)}")
    code = _checked(folder)
    if stopped.committed:
        print(f"to save the resolved merge, run this{in_powershell(folder)}: git -C {quoted(folder)} add -A dumps")
        if others := stopped.unmerged():
            print(f"git still has a conflict in {one_line(', '.join(others))}: put that right too")
        print(f"then: git -C {quoted(folder)} commit -m \"resolve merge of dumps\"")
    else:
        print(f"to end the merge, run this{in_powershell(folder)}: git -C {quoted(folder)} add -A dumps")
        if others := stopped.unmerged():
            print(f"git still has a conflict in {one_line(', '.join(others))}: put that right too")
        print(f"then: git -C {quoted(folder)} commit --no-edit")
    return code


def _checked(folder: str) -> int:
    """As after every merge: the search database made anew, and the checks."""
    from scripts import build, check

    return build.main(["--kb", folder]) or check.main(["--kb", folder])
