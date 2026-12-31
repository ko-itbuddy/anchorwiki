"""`answer.py` for several KBs: which are asked, one after the other, and how their answers are printed together.

Each is asked in full on its own, with its own checked view, its own settings and its own rules about other KBs.
Nothing of one KB is written into another.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from gungye_wiki.adapters.peers import read_identity, read_list
from gungye_wiki.adapters.vcs.waiting import note_refusal
from gungye_wiki.adapters.program import as_commands_for
from gungye_wiki.adapters.which_kb import ChosenKB, WhichKBError
from gungye_wiki.domain.answer_schema import AnswerPacket, render_answer_markdown
from gungye_wiki.domain.answer_set import Asked, as_json, in_brief, overview, section
from gungye_wiki.domain.filters import FilterError
from gungye_wiki.domain.model import SourceUnreachableError, UntrustedRepositoryError
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.short_answer import LEAST
from gungye_wiki.domain.told import one_line
from scripts._filters import wants_deleted, wants_groups
from scripts._wiring import NOT_TRUSTED, SOURCE_NOT_READ, KBContext, close_snapshots, exit_4, resolve_kb

ROOT = Path(__file__).resolve().parents[1]
ONE_ONLY = ("validate_file", "plan", "place", "in_parts", "as_files", "part", "of", "read", "every_passage", "after", "group")


@dataclass
class Kept:
    """What the answer for one KB leaves here instead of printing it."""

    packet: AnswerPacket | None = None
    ctx: KBContext | None = field(default=None, repr=False)


Ask = Callable[[argparse.Namespace, ChosenKB, Kept], int]
Fit = Callable[[str, int, KBContext], str]


def names_of(args: argparse.Namespace) -> list[str] | None:
    """The KBs as they were written, or None when one KB is asked as ever."""
    named = list(getattr(args, "kbs", ()))
    if not args.every_kb:
        return named if len(named) > 1 else None
    if named:
        raise FilterError("--every-kb asks every KB of your list, so --kb does not go with it")
    if not (listed := [f"@{entry.name}" for entry in read_list()]):
        raise FilterError(as_commands_for(ROOT, "no KB is on your list; put one on it: uv run scripts/peers.py add <its folder>"))
    return listed


def _check(args: argparse.Namespace) -> None:
    given = [f"--{name.replace('_', '-')}" for name in ONE_ONLY if getattr(args, name, None)]
    if wants_deleted(args):
        given.append("--deleted")
    if wants_groups(args):
        given.append("--group-of")
    if given:
        raise FilterError(f"{', '.join(given)} is for one KB: name it alone with --kb")
    if args.max_bytes is not None and args.max_bytes < LEAST:
        raise FilterError(f"the byte limit has to be {LEAST} bytes or more")
    if args.max_bytes is not None and args.fmt == "json":
        raise FilterError("--max-bytes cannot be used with --format json: JSON is never shortened")


def _chosen(names: list[str]) -> list[tuple[ChosenKB | None, Asked]]:
    """Each folder once. A name that leads nowhere stays, with the reason."""
    trusted = {str(Path(entry.path).resolve()) for entry in read_list() if entry.trust}
    found: list[tuple[ChosenKB | None, Asked]] = []
    places: set[str] = set()
    labels: set[str] = set()
    for name in names:
        label = name.removeprefix("@")
        asked: tuple[ChosenKB | None, Asked]
        try:
            kb = resolve_kb(name)
            place = str(Path(kb).resolve())
            if place in places:
                continue
            places.add(place)
            label = place if kb.label in labels else kb.label
            asked = (kb, Asked(label, read_identity(Path(kb)).visibility, place in trusted))
        except (WhichKBError, OSError, ValueError) as exc:
            asked = (None, Asked(label, reason=str(exc).removeprefix(f"{label}: ")))
        labels.add(label)
        found.append(asked)
    return found


def _ask(args: argparse.Namespace, kb: ChosenKB, one: Asked, ask: Ask) -> tuple[Asked, KBContext | None, int, str]:
    """What it prints is held back: of a KB that fails it is the reason, of the others a warning with its name."""
    kept, printed, code, why = Kept(), io.StringIO(), 1, ""
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        try:
            code = ask(argparse.Namespace(**vars(args)), kb, kept)
        except SourceUnreachableError as exc:
            note_refusal(exc)
            code, why = 4, NOT_TRUSTED if isinstance(exc, UntrustedRepositoryError) else SOURCE_NOT_READ
            print(exc)
        except Exception as exc:  # noqa: BLE001 - one damaged KB does not take the answers of the others away
            print(f"{type(exc).__name__}: {exc}")
        finally:
            close_snapshots()
    said = [line.strip() for line in printed.getvalue().splitlines() if line.strip()]
    if code == 0 and kept.packet is not None:
        for line in said:
            print(f"{one.name}: {line}", file=sys.stderr)
        return Asked(one.name, one.visibility, one.trusted, kept.packet), kept.ctx, 0, ""
    if why == NOT_TRUSTED:
        reason = as_commands_for(ROOT, f"not yet approved on this machine; run: uv run scripts/trust.py --kb {quoted(str(kb))}")
    else:
        reason = " ".join(line.removeprefix("FAIL answer ") for line in said) or f"exit code {code}"
    return Asked(one.name, one.visibility, one.trusted, reason=reason), None, code or 1, why


def answer_several(args: argparse.Namespace, names: list[str], ask: Ask, fit: Fit) -> int:
    """0 when at least one KB answered; those that did not are named in the answer and in a warning."""
    _check(args)
    asked: list[Asked] = []
    contexts: dict[str, KBContext] = {}
    codes, reasons = [], []
    for kb, one in _chosen(names):
        code, why = 2, ""
        if kb is not None:
            one, ctx, code, why = _ask(args, kb, one, ask)
            if ctx is not None:
                contexts[one.name] = ctx
        if one.packet is None:
            if args.fmt == "json" or why != NOT_TRUSTED:
                print(f"WARN answer {one_line(one.name)} did not answer: {one_line(one.reason)}", file=sys.stderr)
            codes.append(code)
            reasons.append(why)
        asked.append(one)

    question = args.question or ""
    if args.fmt == "json":
        print(json.dumps(as_json(question, asked), ensure_ascii=False, indent=2))
    else:
        print(_text(question, asked, contexts, args, fit), end="")
    if any(one.packet for one in asked):
        return 0
    code = max(codes)
    return exit_4(NOT_TRUSTED if NOT_TRUSTED in reasons else SOURCE_NOT_READ) if code == 4 else code


def _text(question: str, asked: list[Asked], contexts: dict[str, KBContext], args: argparse.Namespace, fit: Fit) -> str:
    head = overview(question, asked)
    full = [one for one in asked if one.has_rows]
    if not full:
        return head
    whole = {one.name: as_commands_for(ROOT, render_answer_markdown(one.packet, args.all_rows)) for one in full if one.packet}
    said = head + "".join(section(one, whole[one.name]) for one in full)
    size = lambda text: len(text.encode("utf-8", "surrogateescape"))  # noqa: E731
    if args.max_bytes is None or size(said) <= args.max_bytes:
        return said
    room = args.max_bytes - size(head)
    # The names at the rows come after the fitting, so that much is kept free: at most one for every 60 bytes of a row.
    share = min(room // len(full) - size(section(one, "")) - (room // len(full) // 60) * (size(one.shown) + 1) for one in full)
    if share < LEAST:
        return head + in_brief(asked, room)
    said = head + "".join(section(one, fit(whole[one.name], share, contexts[one.name])) for one in full)
    return said if size(said) <= args.max_bytes else head + in_brief(asked, room)
