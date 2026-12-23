"""CLI: uv run scripts/log.py init [--kb FOLDER] [--name NAME]        make your private work log; asks in a terminal
     uv run scripts/log.py add TYPE LINE ... [--day YYYY-MM-DD]     write lines into the file of a day
     uv run scripts/log.py index                                    turn the lines into rows
     uv run scripts/log.py confirm ID ...                           you confirm lines that an AI wrote; asks in a terminal

The work log: one file per day in the folder `log` of a knowledge base with the pack work-log. See docs/work-log.md.
Without --kb the log is the one that `init` made.

Exit codes: 0 done, 1 nothing was written into the knowledge base, 2 wrong use, 4 a person has to do or allow it first,
5 some lines were left out and named, the others are in.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import random
import sys
from collections.abc import Iterator
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.own_log import OwnLog, read_own_log, remotes_around, write_own_log  # noqa: E402
from kagkit.adapters.peers import read_identity, read_list  # noqa: E402
from kagkit.adapters.vcs.trust import in_powershell, quoted, shown, spelled  # noqa: E402
from kagkit.application.log_add_uc import add_lines, confirm_line, to_confirm  # noqa: E402
from kagkit.application.log_index_uc import CannotIndex, Indexed, index_log, source_of  # noqa: E402
from kagkit.domain.log_lines import AGENT, GIT, HEADINGS, PERSON, WrongLine, given_line, is_day, type_named  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.peers import PRIVATE, problem_with  # noqa: E402
from scripts import init as init_script  # noqa: E402
from scripts import peers as peers_script  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    closes_snapshots,
    kb_or_exit,
    load_kb_context,
    make_evidence_adapters,
    make_vcs_by_kind,
)
from scripts.push_check import agrees  # noqa: E402

ONLY_A_PERSON, PARTLY = 4, 5
PACK, NAME = "packs/work-log", "work"
_LETTERS = "abcdefghijkmnpqrstuvwxyz23456789"  # without those that look alike


class AskAPerson(Exception):
    """Only a person in a terminal can go on from here."""


def new_line_id() -> str:
    return "".join(random.choices(_LETTERS, k=4))


def today() -> str:
    return date.today().isoformat()


@contextlib.contextmanager
def _for_me_alone() -> Iterator[None]:
    """Whatever is made meanwhile can be read by this user only."""
    before = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(before)


def _command(*words: str) -> str:
    return " ".join(["uv run scripts/log.py", *map(quoted, words)])


# ---- init ---------------------------------------------------------------------------------------


def _there(folder: Path, name: str | None) -> str:
    """The name of the log that lies in this folder already. Raises when something else does."""
    who = read_identity(folder)
    ctx = load_kb_context(str(folder), sources="skip")
    source_of(Rows.empty(), ctx.pack)
    if who.visibility != PRIVATE or not (who.id and who.name):
        raise CannotIndex(
            f"{folder} does not say that it is private, or has no name: uv run scripts/peers.py name --name <name> --visibility private --kb "
            f"{quoted(str(folder))}")
    if name not in (None, who.name):
        raise CannotIndex(f"the knowledge base in {folder} is called {who.name}; leave --name out")
    return who.name


def _init(kb: str | None, name: str | None) -> int:
    folder = (Path(kb).expanduser() if kb else Path.home() / "anchorwiki" / "work").resolve()
    if not str(folder).isprintable():
        raise CannotIndex("the path of this folder has characters that cannot be shown; choose another one")
    there = (folder / "kb.toml").exists()
    if there:
        name = _there(folder, name)
    elif folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise CannotIndex(f"{folder} is not empty and holds no knowledge base; name another folder with --kb")
    name = name or NAME
    if problem := problem_with("name", name):
        raise CannotIndex(problem)
    if other := next((e.path for e in read_list() if e.name == name and Path(e.path).resolve() != folder), ""):
        raise CannotIndex(f"another knowledge base is on your list as {name}: {other}; choose another name with --name")

    again = _command("init", *(["--kb", str(folder)] if kb else []), *(["--name", name] if name != NAME and not there else []))
    nobody = f"only a person can say yes to this. Ask the user to run it themselves in a terminal window{in_powershell(str(folder))}: {again}"
    before = read_own_log().kb
    moves = f"\n지금 일지 {before}은(는) 그대로 두고, 앞으로는 여기에 적습니다.\nYour present log {before} stays as it is; from now on lines go here." if before not in ("", name) else ""
    yes = agrees(
        f"{folder}\n"
        f"이 폴더{'에 있는 일지를 다시 쓸까요' if there else '에 나만 읽을 수 있는 작업 일지를 만들까요'}? 내가 한 일, 결정, 미룬 일, 교훈이 이 컴퓨터에만 저장됩니다.\n"
        f"{'Use the work log in this folder' if there else 'Make a work log in this folder that only you can read'}? "
        f"What you did, decided, put off and learned is stored on this computer only.{moves}")
    if not yes:
        raise AskAPerson(nobody if yes is None else "nothing was made")
    remotes = remotes_around(folder)
    if remotes.names and not agrees(
        f"\n이 폴더는 원격 저장소가 있는 git 저장소 안에 있습니다: {spelled(', '.join(remotes.names))}\n"
        "push하면 그 저장소를 읽을 수 있는 사람은 누구나 일지를 읽습니다. 그래도 여기에 둘까요?\n"
        "This folder lies in a git repository with a remote. After a push, whoever can read that repository can read your log. Keep it here?"
    ):
        raise AskAPerson("nothing was made: name a folder outside of that repository with --kb")

    if not there and (code := init_script.main(["--pack", PACK, "--kb", str(folder), "--name", name, "--visibility", PRIVATE])):
        return code
    (folder / "log").mkdir(exist_ok=True)
    if os.name != "nt":
        for place in (folder, folder / "log"):
            place.chmod(place.stat().st_mode & 0o700)
    if code := peers_script.main(["add", str(folder)]):
        return code
    write_own_log(OwnLog(name, remotes.mark))
    print(f'ok log init {folder} as {name}; next: {_command("add", "done", "[project] what you did")}')
    return 0


# ---- the KB of the other verbs ------------------------------------------------------------------


def _open(kb: str | None) -> KBContext:
    own = read_own_log()
    if kb is None:
        if not own.kb:
            raise AskAPerson(f"there is no work log yet. Ask the user to run this themselves in a terminal window: {_command('init')}")
        kb = kb_or_exit("log", f"@{own.kb}")
    ctx = load_kb_context(kb, sources="skip")
    if ctx.cfg.identity.visibility != PRIVATE:
        raise CannotIndex(
            "a work log goes only into a knowledge base that says it is private: uv run scripts/peers.py name --visibility private --kb <dir>")
    remotes = remotes_around(Path(ctx.kb_dir))
    if remotes.names and remotes.mark != own.remotes:
        raise AskAPerson(
            f"{ctx.kb_dir} lies in a git repository with a remote ({spelled(', '.join(remotes.names))}), and whoever reads that reads the log. "
            f"Ask the user to say yes to it themselves in a terminal window{in_powershell(str(ctx.kb_dir))}: {_command('init', *['--kb', str(ctx.kb_dir)])}")
    return ctx


def _index(ctx: KBContext) -> Indexed:
    return index_log(
        ctx.fs, ctx.codec, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), new_id=new_line_id)


def _tell(done: Indexed) -> int:
    for doc, number, line_id in done.new_ids:
        print(f"{doc}:{number}: ^{line_id} was written at its end")
    for wrong in done.wrong:
        more = "; the line was left out, and the value still stands in the file" if wrong.hidden else ""
        print(f"{wrong.doc}:{wrong.line}: {wrong.why}{more}", file=sys.stderr)
    for doc in done.unread:
        print(f"{doc}: cannot be read as UTF-8 text; left out", file=sys.stderr)
    for said in done.refused:
        print(said, file=sys.stderr)
    for name in done.skipped:
        print(f"note {name} is no day like 2026-12-14.md; skipped")
    for node in done.gone:
        print(
            f"note {node}: its line is not in the log any more. The row stays and is not shown as current; "
            f"to take it out: delete.py 'node:{node}' --reason TEXT --apply")
    for key in done.kept:
        print(f"note {key}: its line does not say this any more; the row stays, because it was reviewed")
    left = len(done.wrong) + len(done.unread) + len(done.refused)
    changed = f"{done.rows} row(s) written, {done.removed} removed" if done.rows or done.removed else "nothing to change"
    print(f"{'ok' if done.whole else 'PARTLY'} log index: {done.lines} line(s) in, {left} left out; {changed}")
    if done.rows or done.removed:
        print("next: uv run scripts/build.py --kb <dir>")
    return 0 if done.whole else PARTLY


# ---- add and confirm ----------------------------------------------------------------------------


def _add(ctx: KBContext, kind: str, texts: list[str], day: str) -> int:
    """A line that does not say who wrote it is by an AI, unless a person in a terminal says it is their own."""
    given = []
    for number, text in enumerate(texts, start=1):
        try:
            given.append(given_line(kind, text))
        except WrongLine as exc:
            raise CannotIndex(f"line {number}: {exc}; nothing was written") from None
    if any(line.by == GIT for line in given):
        raise CannotIndex("nobody writes by: git by hand; leave it out")
    by = AGENT
    if own := [line for line in given if line.by == PERSON or not line.by and sys.stdin.isatty()]:
        yes = agrees("\n".join([
            *(line.text for line in own), "이 줄을 직접 적으셨습니까? AI가 적은 줄이면 N을 누르고 by: agent 를 붙이세요.",
            "Did you write this yourself? If an AI did, answer N and add by: agent."]))
        if not yes:
            raise AskAPerson("nothing was written: only a person in a terminal can say that a person wrote a line; an AI leaves by: person out")
        by = PERSON
    rows = add_lines(
        ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), doc=f"{day}.md", kind=kind, given=given, by=by,
        new_id=new_line_id)
    for row in rows:
        print(row)
    print(f"ok log add: {len(rows)} line(s) in {day}.md below {HEADINGS[kind]}; next: {_command('index')}")
    return 0


def _confirm(ctx: KBContext, ids: list[str]) -> int:
    if not sys.stdin.isatty():
        raise AskAPerson(f"only a person confirms a line. Ask the user to run this themselves in a terminal window: {_command('confirm', *ids)}")
    _index(ctx)  # so that the rows say what the lines say now
    kb = {"kb_dir": str(ctx.kb_dir), "dump_dir": str(ctx.dump_dir)}
    asked = to_confirm(ctx.fs, ctx.codec, ctx.pack, ids=[i.removeprefix("^") for i in ids], **kb)
    left = 0
    for one in asked:
        if one.needs_nobody:
            print(f"^{one.line_id}: nothing to confirm, it is {one.grade}")
            continue
        for line in one.lines:
            print(f"{line.doc}:{line.number}: {shown(line.text, 2000)}")
        print(f"이 줄이 맞으면 {one.line_id} 를 그대로 입력하세요. Type {one.line_id} if this is right: ", end="", flush=True)
        if sys.stdin.readline().strip().removeprefix("^") != one.line_id:
            print(f"\n^{one.line_id} was not confirmed")
            left += 1
        elif why := confirm_line(ctx.codec, ctx.clock, kb["dump_dir"], ctx.pack, one):
            raise CannotIndex(why)
        else:
            print(f"ok ^{one.line_id} is confirmed")
    if left < len(asked):
        _tell(_index(ctx))  # what a confirmed line ties, and what it ended
    return ONLY_A_PERSON if left else 0


@closes_snapshots("log")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The work log: what you did, decided, put off, wait for and learned (docs/work-log.md).")
    verbs = parser.add_subparsers(dest="verb", required=True)
    which = "folder or listed name of the log; without it the one that `init` made"
    init = verbs.add_parser("init", help="make a private knowledge base for the log; asks a person in a terminal")
    add_kb_option(init, preview=True, new=True, what="folder of the log (default ~/anchorwiki/work)")
    init.add_argument("--name", default=None, help=f"its name on your list: a-z, 0-9 and - (default {NAME})")
    add = verbs.add_parser("add", help="write lines into the file of a day; index turns them into rows")
    add.add_argument("type", metavar="TYPE", type=type_named, help=f"{', '.join(HEADINGS)}, or the Korean heading")
    add.add_argument("lines", nargs="+", metavar="LINE", help='"[project] text (key: value, ...)"')
    add.add_argument("--day", default=None, metavar="YYYY-MM-DD", help="another day than today")
    add_kb_option(add, preview=True, what=which)
    index = verbs.add_parser("index", help="turn the lines of log/YYYY-MM-DD.md into rows; needs neither git nor the network")
    add_kb_option(index, preview=True, what=which)
    confirm = verbs.add_parser("confirm", help="you say that lines of an AI are right; asks a person in a terminal")
    confirm.add_argument("ids", nargs="+", metavar="ID", help="the id at the end of a line, like k3f9")
    add_kb_option(confirm, preview=True, what=which)
    args = parser.parse_args(argv)
    if args.verb == "add":
        day = args.day or today()
        if not args.type:
            parser.error(f"TYPE is one of: {', '.join(HEADINGS)}")
        if not is_day(f"{day}.md") or day > today():
            parser.error("--day is a day like 2026-12-14, and not one to come")

    try:
        with _for_me_alone():
            if args.verb == "init":
                return _init(args.kb, args.name)
            ctx = _open(args.kb)
            if args.verb == "add":
                return _add(ctx, args.type, args.lines, day)
            return _confirm(ctx, args.ids) if args.verb == "confirm" else _tell(_index(ctx))
    except AskAPerson as exc:
        print(f"FAIL log {args.verb}: {exc}", file=sys.stderr)
        return ONLY_A_PERSON
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"FAIL log {args.verb}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
