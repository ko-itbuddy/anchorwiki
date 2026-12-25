"""`migrate.py --merge`: finishes a merge of two branches that git has stopped, row by row."""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from kagkit.adapters.git_merge import StoppedMerge
from kagkit.adapters.store.first import RowsFirst
from kagkit.application.move_rest_uc import NEED_LOOK
from kagkit.domain.redaction import mask_values
from kagkit.domain.row_merge import OURS, SIDES, THEIRS, Part, Row, differences, join, unknown_answers
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.told import one_line
from scripts import _wiring


def _parse_take(values: Sequence[str]) -> dict[str, str]:
    chosen: dict[str, str] = {}
    for value in values:
        key, _, side = value.rpartition("=")
        if not key or side not in SIDES:
            raise ValueError(f"--take wants <row_key>=ours or <row_key>=theirs, got {value!r}")
        if chosen.setdefault(key, side) != side:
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


def merge(ctx: _wiring.KBContext, take: Sequence[str], apply: bool) -> int:
    chosen = _parse_take(take)
    folder = str(ctx.kb_dir)
    stopped = StoppedMerge(
        ctx.kb_dir, ctx.cfg.codec, lambda: _wiring.make_codec(ctx.cfg.codec, None, ctx.clock, RowsFirst(lambda: None, ctx.pack)))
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
    print(f"to end the merge, run this{in_powershell(folder)}: git -C {quoted(folder)} add -A dumps")
    if others := stopped.unmerged():
        print(f"git still has a conflict in {one_line(', '.join(others))}: put that right too")
    print(f"then: git -C {quoted(folder)} commit --no-edit")
    return code


def _checked(folder: str) -> int:
    """As after every merge: the search database made anew, and the checks."""
    from scripts import build, check

    return build.main(["--kb", folder]) or check.main(["--kb", folder])
