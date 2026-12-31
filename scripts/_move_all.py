"""`migrate.py --format --all` and `migrate.py --back`: the wikis of the user's list one after the other, by the one move of migrate.py."""

from __future__ import annotations

import sys
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.format_moves import AroundTheMove, CanMove, Moves, OnlyLooked, StoppedMidway, in_git
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.peers import read_identity, read_list
from gungye_wiki.adapters.program import as_commands_for
from gungye_wiki.application.mask_uc import mask_stored, masked_said
from gungye_wiki.application.update_uc import not_begun
from gungye_wiki.domain.checks import C8
from gungye_wiki.domain.model import DEFAULT_FORMAT, SourceUnreachableError, UntrustedRepositoryError, local_columns
from gungye_wiki.domain.peers import ListedKB
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.told import one_line
from scripts._move_texts import OriginalsHere
from scripts._wiring import ROOT, KBContext, load_kb_context, make_codec, make_records, note_refusal
from scripts.check import check_results

Move = Callable[[KBContext, Moves, OriginalsHere], list[str]]
Build = Callable[[str], tuple[bool, str]]  # (whether the database was built, what to say)
_FAULTS = (Exception, SourceUnreachableError)  # one wiki does not take the others along
_READS_AGAIN = {C8}  # fails after a move until update.py has read the originals again
_LONGEST = 400  # letters of a reason; the command for the one wiki says all of it


class _AsksServers(Exception):
    """The texts would have to be read again from the originals, and a look asks no server."""


class _OriginalsNotRead(OriginalsHere):
    def read_again(self, files: object, named: object) -> tuple[dict[str, str | None], dict[str, str]]:
        raise _AsksServers


@dataclass(frozen=True)
class Seen:
    """What a look at one wiki of the list has found."""

    name: str
    folder: Path
    form: str = "format unknown"
    why: tuple[str, ...] = ()  # what stops it
    unnamed: bool = False  # it would move if the user named it
    goes_on: bool = False  # a move that was stopped is finished

    @property
    def is_done(self) -> bool:
        return self.form == DEFAULT_FORMAT and not self.goes_on and not self.why


def _said(exc: BaseException, kb: Path) -> str:
    if isinstance(exc, UntrustedRepositoryError):
        note_refusal(exc)
        return as_commands_for(ROOT, "a person's yes is missing for this folder or its git settings. Ask the user to run this themselves in a terminal "
                                     f"window{in_powershell(str(kb))}: uv run scripts/trust.py --kb {quoted(str(kb))}")
    said = mask_values(one_line(exc)).replace("<dir>", quoted(str(kb))) or type(exc).__name__
    return said if len(said) <= _LONGEST else f"{said[:_LONGEST]} ..."


def listed() -> list[ListedKB]:
    """Each folder once."""
    return list({Path(entry.path).resolve(): entry for entry in reversed(read_list())}.values())[::-1]


def _look(entry: ListedKB, named: Collection[str], move: Move, *, whole: bool) -> Seen:
    """`whole`: the move is tried up to the exchange. Nothing is written into the files of the wiki and no server is asked."""
    kb, form = Path(entry.path), Seen.form
    try:
        if read_identity(kb).id != entry.id:
            raise ValueError("another wiki lies in this folder now (its id differs)")
        form = LocalFS(ROOT).read_kb_config(str(kb)).codec
        if form == DEFAULT_FORMAT:
            return Seen(entry.name, kb, form, goes_on=bool(AroundTheMove(kb).going()))
        ctx = load_kb_context(str(kb), sources="skip", moving=True)
        kept, waits, remote = in_git(kb)
    except _FAULTS as exc:
        return Seen(entry.name, kb, form, (_said(exc, kb),))
    why, asks = list[str](), list[str]()
    if whole or waits:
        try:
            _try_out(ctx, move)
        except StoppedMidway:
            return Seen(entry.name, kb, form, goes_on=True)
        except (CanMove, _AsksServers):
            pass
        except _FAULTS as exc:
            why.append(_said(exc, kb))
    if waits:
        why.append("changes in dumps/ or kb.toml are not committed: commit them first")
    if entry.name not in named:
        if remote or ctx.cfg.team:
            asks.append("others may share it, as its repository has a remote or kb.toml says team: whoever has 0.8.3 or older cannot read it once "
                        "the moved one is pushed")
        if not kept:
            asks.append("git does not keep it, so its backup alone leads back")
    return Seen(entry.name, kb, form, (*why, *asks), unnamed=bool(asks) and not why)


def _try_out(ctx: KBContext, move: Move) -> None:
    home = ctx.kb_dir / ".state" / "move"
    was_there = home.exists()
    try:
        move(ctx, OnlyLooked(ctx.kb_dir, ctx.codec), _OriginalsNotRead(ctx))
    finally:
        if not was_there and home.is_dir() and not any(home.iterdir()):
            home.rmdir()


def _tell(seen: Seen, what: str) -> None:
    print(one_line(f"{what}  {seen.name}  {seen.form}  {seen.folder}"))
    for reason in seen.why:
        print(one_line(f"    {reason}"))


def _names_known(names: Collection[str], entries: Sequence[ListedKB], option: str) -> None:
    if unknown := sorted(set(names) - {entry.name for entry in entries}):
        raise ValueError(f"{option}: no wiki of this name is on your list: {', '.join(unknown)}")


def move_all(named: Collection[str], apply: bool, move: Move, build: Build) -> int:
    """0 when every listed wiki has the newest format, or nothing had to be done but the look."""
    entries = listed()
    _names_known(named, entries, "--also")
    if not entries:
        print("ok migrate --format --all: no wiki is on your list; peers.py add puts one there")
        return 0
    if not apply:
        return _preview([_look(entry, named, move, whole=True) for entry in entries])
    ends = list[tuple[str, str, bool]]()  # name, what became of it, whether it has the newest format
    for entry in entries:
        seen = _look(entry, named, move, whole=False)
        if seen.is_done:
            ends.append((entry.name, f"has the format {DEFAULT_FORMAT} already", True))
        elif seen.why:
            by_name = f". To move it all the same{in_powershell(entry.name)}: add --also {quoted(entry.name)}" if seen.unnamed else ""
            ends.append((entry.name, f"not moved: {'; '.join(seen.why)}{by_name}", False))
        else:
            print(one_line(f"moving {entry.name}: {seen.folder}"), flush=True)
            ends.append((entry.name, *_one(seen, move, build)))
    print("result:")
    for name, said, _ in ends:
        print(one_line(f"  {name}: {said}"))
    if any(said.startswith("moved") for _, said, _ in ends):
        print("nothing was committed: look at the changes, then commit dumps/ and kb.toml in the repository of each moved wiki. Whoever shares one needs "
              "this version of Gungye Wiki or a later one before they pull")
    left = sum(not fine for _, _, fine in ends)
    print(f"{'FAIL' if left else 'ok'} migrate --format --all: {len(ends) - left} of {len(ends)} have the format {DEFAULT_FORMAT}", file=sys.stderr if left else sys.stdout)
    return 1 if left else 0


def _preview(found: Sequence[Seen]) -> int:
    for seen in found:
        _tell(seen, "done      " if seen.is_done else "goes on   " if seen.goes_on else "can move  " if not seen.why else
              "say so    " if seen.unnamed else "cannot now")
    ready = [seen for seen in found if not seen.why and not seen.is_done]
    if asked := [seen.name for seen in found if seen.unnamed]:
        print(f"{len(asked)} would move only if you name them: add --also NAME for each, e.g.{in_powershell(asked[0])}: "
              f"uv run scripts/migrate.py --format --all --also {quoted(asked[0])} --apply")
    print(f"ok migrate --format --all preview: nothing was changed; {len(ready)} of {len(found)} would move now"
          f"{': uv run scripts/migrate.py --format --all --apply' if ready else ''}")
    return 0


def _failing(folder: Path) -> list[str]:
    """The checks that fail, without a server being asked. One that has nothing to look at yet is none, as in check.py."""
    ctx = load_kb_context(str(folder), sources="skip")
    results = check_results(ctx, offline=True)
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        waits = not_begun(unit.everything(), results, make_records(ctx.dump_dir), unit.times())
    return sorted(result.name for result in results if not result.ok and result.name not in waits)


def masked_older_rows(kb: str) -> list[str]:
    """Writes every stored row without the values in texts of originals, and gives the lines that tell it. A step of its own, before the state
    of a move is noted: whatever writes later is taken for somebody's own change, and a failed move is then not put back."""
    ctx = load_kb_context(kb, sources="skip")
    stored = mask_stored(ctx.codec, str(ctx.dump_dir))
    return [*(item.format() for item in stored.refused), *masked_said(ctx.codec.masked, stored)]


def _one(seen: Seen, move: Move, build: Build) -> tuple[str, bool]:
    """Backup, move, build, check; what fails leaves the wiki as it was. A run that was stopped goes on where it was."""
    kb, around = seen.folder, AroundTheMove(seen.folder)
    failed = None if seen.form == DEFAULT_FORMAT else _failing_before(around)
    backup, after, told = None, "", list[str]()
    try:
        with around.locked():  # one lock, so that no write of somebody else counts as a part of the move or is lost when it fails
            if failed is None:
                backup, untouched = around.moved_from()
                told = masked_older_rows(str(kb))
                if untouched and backup is not None:  # the way back stays open: nobody else has written since the move
                    around.is_moved(backup)
                after = around.state() if untouched else ""
            else:
                ctx = load_kb_context(str(kb), sources="skip", moving=True)
                wiki = Moves(ctx.kb_dir, ctx.codec)
                around.begin(failed)
                try:
                    move(ctx, wiki, OriginalsHere(ctx))
                    backup = wiki.backup or around.newest_backup()
                    told = masked_older_rows(str(kb))
                    if backup is not None:
                        around.is_moved(backup)
                    after = around.state()
                except _FAULTS as exc:
                    return f"not moved: {_said(exc, kb)}; {_as_before(around, wiki.backup, '')}", False
        built, said = build(str(kb))
        if not built:
            raise ValueError(said)
        new = sorted(set(_failing(kb)) - set(around.going().get("failed") or ()))
        reads = bool(new) and set(new) <= _READS_AGAIN and backup is not None and _held_texts(backup)
        if new and not reads:
            raise ValueError(f"the check fails now and did not before: {', '.join(new)}")
    except _FAULTS as exc:
        return f"not moved: {_said(exc, kb)}; {_as_before(around, backup, after)}", False
    with around.locked():
        around.end()
    for line in told:
        print(one_line(f"  {seen.name}: {line}"))
    if backup is None:
        return "moved, and no backup is there: an earlier run had exchanged the files", True
    then = f"; next{in_powershell(str(kb))}, which reads the originals again and ends the FAIL of {', '.join(new)}: uv run scripts/update.py --kb {quoted(str(kb))}"
    return (f"moved{then if reads else ''}; backup {backup}; the way back{in_powershell(str(kb))}: uv run scripts/migrate.py --back --kb {quoted(str(kb))} --apply", True)


def _held_texts(backup: Path) -> bool:
    """Whether the old files held the texts of passages, which the new ones leave to the originals."""
    return not local_columns(LocalFS(ROOT).read_kb_config(str(backup)).codec, "chunk")


def _failing_before(around: AroundTheMove) -> list[str]:
    try:
        return _failing(around.kb_dir)
    except _FAULTS:  # a format that is read only while it moves, or a run that was stopped midway and has noted them
        return list(around.going().get("failed") or ())


def _as_before(around: AroundTheMove, backup: Path | None, after: str) -> str:
    """`after`: the state that the move left, "" where it was not finished."""
    try:
        with around.locked():
            if backup is not None:
                if after and around.state() != after:
                    return f"somebody wrote into it meanwhile, so it was left as it is; the old files are in {backup}"
                around.put_back(backup)
            around.put_back_database()
            around.end()
    except _FAULTS as exc:
        return f"IT COULD NOT BE PUT BACK ({_said(exc, around.kb_dir)}); the old files are in {backup}, run the same command again"
    return "it is as it was"


def go_back(places: Sequence[tuple[str, Path]], without_later: Collection[str], apply: bool) -> int:
    """`places`: (name, folder). 0 when each one that was moved has its old files again, or would."""
    left = 0
    if unknown := sorted(set(without_later) - {name for name, _ in places}):
        raise ValueError(f"--without-later-rows: not among the wikis of this command: {', '.join(unknown)}")
    for name, kb in places:
        try:
            said, fine = _back(name, kb, name in without_later, apply)
        except _FAULTS as exc:
            said, fine = f"not changed: {_said(exc, kb)}", False
        left += not fine
        print(one_line(f"{name}: {said}"))
    if left:
        print(f"FAIL migrate --back: {left} of {len(places)} stay as they are", file=sys.stderr)
        return 1
    print("ok migrate --back" if apply else "ok migrate --back preview: nothing was changed; the same command with --apply does it")
    return 0


def _back(name: str, kb: Path, without_later: bool, apply: bool) -> tuple[str, bool]:
    form = LocalFS(ROOT).read_kb_config(str(kb)).codec
    around = AroundTheMove(kb)
    if form != DEFAULT_FORMAT and around.going():
        return "a move of it was stopped midway. Finish it first, then it can go back: uv run scripts/migrate.py --format --all --apply", False
    if form != DEFAULT_FORMAT:
        return f"has the format {form}, nothing to go back from", True
    with around.locked():
        backup, untouched = around.moved_from()
        if backup is None:
            return "no backup of an older format is there: it was made in this format, or the backup was deleted", False
        old = LocalFS(ROOT).read_kb_config(str(backup)).codec
        halfway = around.went_back_halfway(backup)
        if not (untouched or halfway or without_later):
            return (f"something was written into it since the move, or nobody can tell, and the backup {backup} does not hold that. To go back without it "
                    f"add --without-later-rows{in_powershell(name)} {quoted(name)}; its state of now is copied into a backup of its own first", False)
        if not apply:
            return f"would go back to {old} from {backup}", True
        kept = ""
        if not (untouched or halfway):
            clock = SystemClock()
            kept = f"; its state until now is in {Moves(kb, make_codec(DEFAULT_FORMAT, None, clock)).back_up(DEFAULT_FORMAT, clock.now())}"
        aside = around.set_database_aside()
        around.put_back(backup)
        around.end()
        if aside is not None:
            kept += f"; the database of the newer version is now {aside}: delete it when nothing is missing, as the text of the wiki can be read in it"
    return (f"has the format {old} again, as in {backup}{kept}. Next: run build.py (or update.py) with the version that you go back to, and if the move was committed, "
            "commit dumps/ and kb.toml", True)
