"""CLI: uv run scripts/log.py init [--kb FOLDER] [--name NAME]        make your private work log; asks in a terminal
     uv run scripts/log.py add TYPE LINE ... [--day YYYY-MM-DD]     write lines into the file of a day
     uv run scripts/log.py learn HAPPENED NEXT --project P --when W [--files F,F] [--corrects ID [--said WORDS]]   an AI stores one lesson that is found at once
     uv run scripts/log.py index                                    turn the lines into rows
     uv run scripts/log.py confirm ID ...                           you confirm lines that an AI wrote; asks in a terminal
     uv run scripts/log.py ask [WORDS] [--type T] [--project P] [--when last-week] [--open] [--due-within N]
     uv run scripts/log.py lessons [WORDS] [--files F,F] [--project P]   what was learned about the work at hand; --all, --id ID, --never-shown
     uv run scripts/log.py share ID --to KB                         one lesson goes into the log of another KB; asks unless that one is private and yours
     uv run scripts/log.py collect [--day D | --since D] [--write]  your own commits as lines, from the clones of `repos`
     uv run scripts/log.py repos add FOLDER | list | remove NAME     the clones it may look into; add asks unless a KB on your list reads the clone already
     uv run scripts/log.py files add PLACE --project P | list | remove NAME   files of lessons that are read where they lie; add asks
     uv run scripts/log.py apart add FOLDER --kb DIR --name N | list | remove FOLDER   a log of its own for a folder; no other log takes anything from there
     uv run scripts/log.py report [--day D | --week W] [--check FILE]   the lines of a day or a week, or the check of a text about them

The work log: one file per day in the folder `log` of a knowledge base with the pack work-log. See docs/work-log.md.
Without --kb the log is the one that `apart` made for the folder where you start it, else the one that `init` made.

Exit codes: 0 done, 1 nothing was written into the knowledge base, or a text did not pass --check, 2 wrong use, 4 a person has to do or allow it first,
5 some lines were left out and named, the others are in.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import random
import re
import sys
import tempfile
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("log", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.ai_session import NAMES, session_here  # noqa: E402
from gungye_wiki.adapters.lasting_places import not_lasting  # noqa: E402
from gungye_wiki.adapters.lesson_folder import LessonFolder  # noqa: E402
from gungye_wiki.adapters.lesson_move_store import LocalLessonMoveStore  # noqa: E402
from gungye_wiki.adapters.log_rows import LogRows, keep_seen, lessons_read, not_seen, states  # noqa: E402
from gungye_wiki.adapters.own_log import ApartLog, OwnRepo, Remotes, is_below, read_own_log, remotes_around, write_own_log  # noqa: E402
from gungye_wiki.adapters.peers import read_identity, read_list  # noqa: E402
from gungye_wiki.adapters.program import as_commands_for, starter  # noqa: E402
from gungye_wiki.adapters.system.home_place import expanded_path, user_home  # noqa: E402
from gungye_wiki.adapters.system.kind import windows_paths  # noqa: E402
from gungye_wiki.adapters.system.owner import files_have_owners  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import forget  # noqa: E402
from gungye_wiki.adapters.vcs.own_clone import OwnClone, address_in, top_of  # noqa: E402
from gungye_wiki.adapters.vcs.push_hook import GitPushHook  # noqa: E402
from gungye_wiki.adapters.vcs.questions import open_questions  # noqa: E402
from gungye_wiki.adapters.vcs.trust import (  # noqa: E402
    in_powershell,
    is_trusted,
    lesson_fact,
    quoted,
    remember,
    shown,
    spelled,
    take_back_one,
    written_by_others,
)
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.gateway import record_row  # noqa: E402
from gungye_wiki.application.lesson_doubles_uc import ALL, OF_A_FILE  # noqa: E402
from gungye_wiki.application.lesson_move_uc import LessonMoves  # noqa: E402
from gungye_wiki.application.log_commits_uc import collect, look_up  # noqa: E402
from gungye_wiki.application.log_index_uc import CannotIndex, Indexed, NeedsIdWrite, index_log, log_folder, not_indexed, source_of  # noqa: E402
from gungye_wiki.application.sources import own_sources, resolve_source, source_place  # noqa: E402
from gungye_wiki.domain.workflow_steps import Check, Step  # noqa: E402
from gungye_wiki.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from gungye_wiki.domain.asked_dates import is_lookback  # noqa: E402
from gungye_wiki.domain.derived import compute_fingerprint  # noqa: E402
from gungye_wiki.domain.lesson_files import LESSONS, Lesson, is_lesson_file, read_lessons  # noqa: E402
from gungye_wiki.domain.lesson_move import MOVE_AT_ONCE, move_page  # noqa: E402
from gungye_wiki.domain.lesson_page import MOST_LETTERS, MOST_SHOWN, many, open_doubles_line  # noqa: E402
from gungye_wiki.domain.lessons_shown import KEPT_DAYS  # noqa: E402
from gungye_wiki.domain.log_lessons import names_a_place  # noqa: E402
from gungye_wiki.domain.log_lines import AGENT, DECISION, DONE, GIT, HEADINGS, LESSON, PERSON, TODO, Line, WrongLine, completed, given_line, is_day, shared, type_named  # noqa: E402
from gungye_wiki.domain.model import Rows, SourceUnreachableError, StoreDivergedError, StoreUnreadableError  # noqa: E402
from gungye_wiki.domain.peers import PRIVATE, PUBLIC, problem_with  # noqa: E402
from gungye_wiki.domain.personal_data import find_personal, looks_like  # noqa: E402
from gungye_wiki.domain.row_hash import passed_by_person  # noqa: E402
from gungye_wiki.domain.signs import is_hex, is_word  # noqa: E402
from gungye_wiki.domain.source_state import REMOVED, is_read  # noqa: E402
from gungye_wiki.domain.who_wrote import sealed  # noqa: E402
from scripts._filters import calendar_of  # noqa: E402
from scripts._log_apart import belongs_elsewhere, cannot_be_apart, folders_of, lessons_for_every_project, not_from_here, only_for_this_one  # noqa: E402
from scripts._log_lessons import Asked, print_clusters, print_lessons, print_one, project_for_question  # noqa: E402
from gungye_wiki.adapters.lessons_shown import reset_shown  # noqa: E402
from scripts._log_shared import checked_view, command as _command, rows_of, settings_of, sources_of_lessons  # noqa: E402
from scripts._terminal import answered, somebody_there  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    closes_snapshots,
    kb_or_exit,
    load_kb_context,
    make_evidence_adapters,
    make_vcs_by_kind,
    resolve_kb,
)

if TYPE_CHECKING:  # `lessons` is asked at each piece of work, so what only the other verbs need is imported in their functions
    from gungye_wiki.adapters.own_log import OwnLog
    from gungye_wiki.application.lesson_index_uc import FromFiles, LessonsIndexed
    from gungye_wiki.application.log_add_uc import SaidAlready
    from gungye_wiki.domain.lesson_list import LessonList
    from scripts._log_doubles import Plan

ONLY_A_PERSON, PARTLY = 4, 5
ROWS_AT_ONCE = 900
FOUND = ", found from now on"
LONG = 300  # letters of what was done or decided; the log is searched for it, and whoever wants more opens the commit or the document
SHOWN = 3  # lessons for the files of a line that was just added: nobody asked for them
MANY_BYTES = 1_000_000  # a file of lessons is read whole at each question, so it is told when it grows beyond this
PACK, NAME = "packs/work-log", "work"
_FACTS = tuple(kind for kind in HEADINGS if kind != LESSON)  # a lesson says how to work; it comes when lessons are asked for
_ANSWER_LEFT_OUT = "- 맞지만 자리가 없어 뺀 것:"  # how the answer begins its own count
_LETTERS = "abcdefghijkmnpqrstuvwxyz23456789"  # without those that look alike


class AskAPerson(Exception):
    """Only a person in a terminal can go on from here, unless `needs_terminal` is False."""

    def __init__(self, message: str, *, needs_terminal: bool = True) -> None:
        super().__init__(message)
        self.needs_terminal = needs_terminal


def new_line_id() -> str:
    return "".join(random.choices(_LETTERS, k=4))


@contextlib.contextmanager
def _for_me_alone() -> Iterator[None]:
    """Whatever is made meanwhile can be read by this user only."""
    before = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(before)


# ---- init ---------------------------------------------------------------------------------------


def _there(folder: Path, name: str | None) -> str:
    """The name of the log that lies in this folder already. Raises when something else does."""
    who = read_identity(folder)
    ctx = load_kb_context(str(folder), sources="skip")
    source_of(Rows.empty(), ctx.pack)
    if who.visibility != PRIVATE or not (who.id and who.name):
        raise CannotIndex(as_commands_for(ROOT, (
            f"{folder} does not say that it is private, or has no name: uv run scripts/peers.py name --name <name> --visibility private --kb "
            f"{quoted(str(folder))}")))
    if name not in (None, who.name):
        raise CannotIndex(f"the knowledge base in {folder} is called {who.name}; leave --name out")
    return who.name


def _init(kb: str | None, name: str | None, as_default: bool) -> int:
    """Makes a log or takes one up, with a person's yes to its place. The first one is the default; another one becomes it only when that is asked for."""
    folder = (expanded_path(kb) if kb else user_home() / "gungye-wiki" / "work").resolve()
    if not str(folder).isprintable():
        raise CannotIndex("the path of this folder has characters that cannot be shown; choose another one")
    if other := read_own_log().apart_at(folder):
        raise CannotIndex(f"{folder} belongs to the log {other.name}; name another folder with --kb")
    there, name = _named(folder, name)
    name = name or NAME
    if problem := problem_with("name", name):
        raise CannotIndex(problem)
    if taken := next((e.path for e in read_list() if e.name == name and Path(e.path).resolve() != folder), ""):
        raise CannotIndex(f"another knowledge base is on your list as {name}: {taken}; choose another name with --name")

    again = _command(str(folder) if kb else None, "init", *(["--name", name] if name != NAME and not there else []), *(["--as-default"] if as_default else []))
    nobody = f"only a person can say yes to this. Ask the user to run it themselves in a terminal window{in_powershell(str(folder))}: {again}"
    own, remotes = read_own_log(), remotes_around(folder)
    before = own.kb if own.kb != name else ""  # the default log, where that is another one
    moves, stays = _about_the_default(before, name, remotes) if as_default and before else "", ""
    if before and not as_default:
        stays = (f"\n기본 일지는 {before} 그대로입니다. 이 일지에는 --kb를 붙일 때만 적습니다.\n"
                 f"Your default log stays {before}; lines go into this one only with --kb.")
    only_here = ("", "") if remotes.names else (" 이 컴퓨터에만", " on this computer only")
    yes = _agrees(
        f"{moves}{folder}\n"
        f"이 폴더{'에 있는 일지를 다시 쓸까요' if there else '에 나만 읽을 수 있는 작업 일지를 만들까요'}? 내가 한 일, 결정, 미룬 일, 교훈이{only_here[0]} 저장됩니다.\n"
        f"{'Use the work log in this folder' if there else 'Make a work log in this folder that only you can read'}? "
        f"What you did, decided, put off and learned is stored{only_here[1]}.{stays}")
    if not yes:
        raise AskAPerson(nobody if yes is None else "nothing was made")
    if remotes.names and not (before and own.agreed_to(folder, remotes.mark)) and not _agrees_to(remotes, of_all=not stays):
        raise AskAPerson("nothing was made: name a folder outside of that repository with --kb")
    return _make(folder, name, there, remotes, stays_with=before if stays else "")


def _about_the_default(before: str, name: str, remotes: Remotes) -> str:
    """The first lines of the question that moves the default log."""
    said = f"기본 일지를 {before}에서 {name}(으)로 바꿉니다. The default log changes from {before} to {name}.\n"
    if remotes.names:
        names = spelled(', '.join(remotes.names))
        said += (f"새 기본 일지는 원격 저장소({names})가 있는 git 저장소 안에 있습니다. 모든 프로젝트의 줄이 그리로 가고, push하면 그 저장소를 읽을 수 있는 사람이 읽습니다.\n"
                 f"The new one lies in a git repository with a remote ({names}). The lines of all projects go there, and after a push whoever can read it reads them.\n")
    return said


def _named(folder: Path, name: str | None) -> tuple[bool, str | None]:
    """Whether a log lies in this folder already, and its name. Raises when something else does."""
    if (folder / "kb.toml").exists():
        return True, _there(folder, name)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise CannotIndex(f"{folder} is not empty and holds no knowledge base; name another folder with --kb")
    return False, name


def _agrees_to(remotes: Remotes, of_all: bool = False) -> bool | None:
    """`of_all`: it is the default log, which takes the lines of every project."""
    return _agrees(
        f"\n이 폴더는 원격 저장소가 있는 git 저장소 안에 있습니다: {spelled(', '.join(remotes.names))}\n"
        f"push하면 그 저장소를 읽을 수 있는 사람은 누구나 일지를 읽습니다.{' 기본 일지라서 모든 프로젝트의 줄이 여기로 옵니다.' if of_all else ''} 그래도 여기에 둘까요?\n"
        "This folder lies in a git repository with a remote. After a push, whoever can read that repository can read your log"
        f"{', and as the default log it takes the lines of all projects' if of_all else ''}. Keep it here?")


def _old_logs(home: Path) -> list[Path]:
    """The wikis in the folder where the work log lay before, at its top or anywhere below it."""
    legacy = home / "anchorwiki" / "work"
    found = [legacy] if (legacy / "kb.toml").is_file() else []
    for at, folders, _ in os.walk(legacy):
        folders[:] = sorted(one for one in folders if not one.startswith("."))
        found += [Path(at, one) for one in folders if Path(at, one, "kb.toml").is_file()]
    return found


def _make_by_itself() -> None:
    """The first line makes the log: private, on this computer, in the usual folder, and nowhere a push could reach."""
    home = user_home()
    if old := _old_logs(home):
        commands = "".join(f"\n  {_command(str(one), 'init', '--as-default')}" for one in old)
        raise AskAPerson(
            f"there is an old work log that is not registered, so no new one was made. Run the command of the one to go on with, in a terminal:{commands}\n"
            f"To start a new log instead: {_command(None, 'init')}")
    folder = (home / "gungye-wiki" / "work").resolve()
    own = read_own_log()
    if folder.exists() or remotes_around(folder).names or any(e.name == NAME for e in read_list()) or own.apart_at(folder) or any(one.name == NAME for one in own.apart):
        raise AskAPerson(f"there is no work log yet, and {folder} or its name is taken or lies in a repository with a remote. "
                         f"Ask the user to run this themselves in a terminal window: {_command(None, 'init')}")
    if _make(folder, NAME, False, remotes_around(folder)):
        raise CannotIndex(f"the work log could not be made in {folder}")


def _make(folder: Path, name: str, there: bool, remotes: Remotes, stays_with: str = "") -> int:
    """`stays_with`: the default log, where this one does not become it."""
    from scripts import peers as peers_script

    if code := _make_folder(folder, name, there, remotes) or peers_script.main(["add", str(folder)]):
        return code
    own = read_own_log()
    write_own_log(own.agreeing(folder, remotes.mark) if stays_with else own.with_default(name, folder, remotes.mark))
    kept = f"; your default log stays {stays_with}" if stays_with else f"; it is the default log now, before it was {own.kb}" if own.kb not in ("", name) else ""
    print(f'ok log init {folder} as {name}{kept}; next: {_command(str(folder) if stays_with else None, "add", "done", "[project] what you did")}')
    return 0


def _make_folder(folder: Path, name: str, there: bool, remotes: Remotes) -> int:
    from scripts import init as init_script

    if not there and (code := init_script.main(["--pack", PACK, "--kb", str(folder), "--name", name, "--visibility", PRIVATE])):
        return code
    (folder / "log").mkdir(exist_ok=True)
    if files_have_owners():
        for place in (folder, folder / "log"):
            place.chmod(place.stat().st_mode & 0o700)
    if there and remotes.repository:
        _look_at_pushes(folder, asks=False)
    return 0


# ---- the KB of the other verbs ------------------------------------------------------------------


def _open(kb: str | None, asks: bool = False, makes: bool = False) -> KBContext:
    """The log that is meant: the one named, else the one for the folder where the command was started, else the main one."""
    own, named = read_own_log(), kb
    if kb is None and (here := own.apart_at(Path.cwd())):
        kb = here.kb
    if kb is None and makes and not own.kb:
        _make_by_itself()
        own = read_own_log()
    if kb is None:
        if not own.kb:
            raise AskAPerson(
                f"there is no work log yet; the first line makes it: {_command(None, 'add', 'done', '[project] what you did')}",
                needs_terminal=False,
            )
        kb = kb_or_exit("log", f"@{own.kb}", reads=asks)
    ctx = replace(load_kb_context(kb, sources="skip"), named=named)
    if why := not_from_here(ctx, reads=asks):
        raise AskAPerson(why, needs_terminal=False)
    if ctx.cfg.identity.visibility != PRIVATE:
        raise CannotIndex(as_commands_for(ROOT, (
            "a work log goes only into a knowledge base that says it is private: uv run scripts/peers.py name --visibility private --kb <dir>")))
    remotes = remotes_around(Path(ctx.kb_dir))
    if remotes.repository:  # which may have been made after the log, and before anybody is asked about its remote
        _look_at_pushes(Path(ctx.kb_dir), asks)
    mine = settings_of(ctx)
    if remotes.names and not read_own_log().agreed_to(Path(ctx.kb_dir), remotes.mark):
        again = _command(None, "apart", "add", mine.folders[0], "--name", mine.name) if isinstance(mine, ApartLog) else _command(str(ctx.kb_dir), "init")
        alone = (
            ""
            if isinstance(mine, ApartLog) or own.of(Path(ctx.kb_dir))
            else (
                f"The yes is for this log alone, and your default log stays {own.kb}. "
                if own.kb
                else (
                    f"There is no default log yet, so this makes it the default for every folder; "
                    f"to keep it only for one project folder, use {_command(str(ctx.kb_dir), 'apart', 'add', '<folder>', '--name', ctx.cfg.identity.name or NAME)}. "
                )
            )
        )
        raise AskAPerson(
            f"{ctx.kb_dir} lies in a git repository with a remote ({spelled(', '.join(remotes.names))}), and whoever reads that reads the log. "
            f"{alone}Ask the user to say yes to it themselves in a terminal window{in_powershell(str(ctx.kb_dir))}: {again}")
    return ctx


def _refuse_from_elsewhere(ctx: KBContext, texts: Iterable[str], places: Iterable[str | Path]) -> None:
    if why := belongs_elsewhere(ctx, texts, places):
        raise AskAPerson(f"nothing was written: {why}", needs_terminal=False)


def _kb_of(ctx: KBContext) -> str:
    """How another script is told which log this is: it does not know the user's own ones."""
    mine = settings_of(ctx)
    return ctx.named or (mine.kb if isinstance(mine, ApartLog) else f"@{mine.kb}")


def _look_at_pushes(folder: Path, asks: bool) -> None:
    """Asking writes nothing, so it only says that the push check is missing; every other verb puts it in."""
    from scripts.push_check import keep_push_check, missing_push_check

    if not asks:
        keep_push_check(folder)
    elif (said := missing_push_check(folder)).startswith("WARN"):
        print(said, file=sys.stderr)


def _clones(ctx: KBContext) -> list[OwnClone]:
    return [OwnClone(r.name, r.folder, r.emails, r.tickets) for r in settings_of(ctx).repos]


def _a_person_there() -> bool:
    """A terminal that no AI tool started: such a tool can open one of its own and answer in it."""
    return somebody_there() and not session_here()


def _agrees(question: str) -> bool | None:
    """The answer of a person; None when nobody is there to ask."""
    from scripts.push_check import agrees

    return agrees(question) if _a_person_there() else None


def _session(ctx: KBContext) -> str:
    """The AI session that writes now, as this knowledge base keeps it; "" where no tool says it."""
    return sealed(ctx.cfg.identity.id, session_here())


def _folder(ctx: KBContext) -> Path:
    return Path(log_folder(ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir)))


def _sync_store(ctx: KBContext) -> str:
    """Keep persistent kb.db aligned with dumps after indexing so C4_store_fresh passes; returns error text on failure."""
    try:
        stored = ctx.store.fingerprint()
    except StoreUnreadableError:
        stored = None
    with ctx.codec.look(str(ctx.dump_dir)) as seen:
        expected = compute_fingerprint(ctx.pack.raw_fingerprint, seen.mark())
    if stored == expected:
        return ""
    try:
        res = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, personal=ctx.cfg.personal)
        return "" if res.ok else "; ".join(res.errors or ["rebuild failed"])
    except StoreDivergedError as exc:
        return str(exc)


@dataclass(frozen=True)
class _Done:
    """What one run of the index did with the days, and then with the files of lessons."""

    days: Indexed
    lessons: LessonsIndexed
    sync_error: str  # why the store of this computer is behind, "" when it is not
    seen: Mapping[str, list[int]]  # the days as they were read


def _index(ctx: KBContext, *, assign_missing_ids: bool = True, write_ids: bool = False, may_be_empty: bool = False) -> _Done:
    before = states(_folder(ctx))
    days = index_log(
        ctx.fs, ctx.codec, ctx.pack, ctx.check_rows, make_vcs_by_kind(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), new_id=new_line_id,
        look_up=lambda lines, known: look_up(lines, _clones(ctx), known), today=_today(ctx).isoformat(),
        assign_missing_ids=assign_missing_ids, write_ids=write_ids, may_be_empty=may_be_empty)
    return _index_lessons(ctx, days, {} if days.refused else before)


def _index_lessons(ctx: KBContext, days: Indexed, seen: Mapping[str, list[int]]) -> _Done:
    """The days are in already, so whatever is wrong with the files of lessons is told beside them."""
    from gungye_wiki.application.lesson_index_uc import LessonsIndexed, index_lessons

    folder = _folder(ctx)
    try:
        lessons = index_lessons(
            ctx.fs, ctx.codec, ctx.pack, ctx.check_rows, make_vcs_by_kind(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir),
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), gone=days.gone)
        _list_for_hook(ctx, replace(lessons.for_hook, kb=str(Path(ctx.kb_dir).resolve()), log=str(folder)))
    except CannotIndex as exc:
        lessons = LessonsIndexed(refused=(str(exc),))
    left_out: dict[str, list[int]] = {day: [0] for day in days.unread}
    for wrong in days.wrong:
        left_out.setdefault(wrong.doc, []).append(wrong.line)
    keep_seen(ctx.kb_dir, folder, seen, ctx.dump_dir, left_out, {one.name: one.state for one in lessons.sources if one.state})  # both have written rows by now
    return _Done(days, lessons, _sync_store(ctx), seen)


def _list_for_hook(ctx: KBContext, listed: LessonList) -> None:
    """The hook knows of the user's own logs alone, and each log apart has a list of its own."""
    from gungye_wiki.adapters.lesson_places import keep_lesson_places

    if (mine := read_own_log().of(Path(ctx.kb_dir))) is None:
        return
    try:
        keep_lesson_places(listed, mine.repos, mine.name if isinstance(mine, ApartLog) else "")
    except OSError as exc:  # the rows are in, and they do not depend on it
        print(f"WARN log: the hook goes on with the lessons that it knew before: {exc}", file=sys.stderr)


@contextlib.contextmanager
def _rows(ctx: KBContext) -> Iterator[LogRows]:
    with checked_view(ctx) as view:
        yield rows_of(view.full)


def _collect(ctx: KBContext, args: argparse.Namespace) -> int:
    """Own commits of some days as lines; nobody has to trust them, each one names its commit."""
    from gungye_wiki.application.log_add_uc import add_lines, known_lines

    clones = _clones(ctx)
    _refuse_from_elsewhere(ctx, (), [one.folder for one in clones])
    if not clones:
        raise AskAPerson(f"no folder is named yet. Ask the user to run this themselves in a terminal window: {_command(None, 'repos', 'add', '<folder>')}")
    now = _today(ctx)
    first, last = args.since or args.day or now, now if args.since else args.day or now
    if first > now:
        raise CannotIndex(f"{first} is still to come")
    ids, shas = known_lines(ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir))
    found = collect(clones, first.isoformat(), last.isoformat(), ids=ids, shas=shas)
    for said in found.left_out:
        print(f"left out: {shown(said, 400)}", file=sys.stderr)
    for day, lines in sorted(found.lines.items()):
        rows = [completed(line, GIT, line_id) for line, line_id in lines]
        if args.write:
            add_lines(
                ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), doc=f"{day}.md", kind=DONE,
                given=[replace(line, line_id=line_id) for line, line_id in lines], by=GIT, new_id=new_line_id)
        else:
            print("\n".join([f"{day}:", *rows]))
    count = sum(map(len, found.lines.values()))
    print(f"{'ok' if not found.left_out else 'PARTLY'} log collect: {count} new commit(s) {'written' if args.write else 'found; nothing was written, --write does it'}, "
          f"{found.there} known, {len(found.left_out)} left out")
    code = _tell(ctx, _index(ctx)) if args.write and count else 0
    return code or (PARTLY if found.left_out else 0)


def _tell(ctx: KBContext, all_of_it: _Done, beside: bool = False) -> int:
    """`beside`: show the open doubles side by side, and do not only count them."""
    from scripts._log_doubles import tell_beside

    done, sync_error = all_of_it.days, all_of_it.sync_error
    for doc, number, line_id in done.new_ids:
        print(f"{doc}:{number}: ^{line_id} was written at its end")
    for wrong in done.wrong:
        more = "; the line was left out, and the value still stands in the file" if wrong.hidden else ""
        print(f"{wrong.doc}:{wrong.line}: {wrong.why}{more}", file=sys.stderr)
    for doc, number, sha in done.moved:
        print(f"note {doc}:{number}: its commit is {sha} now; the line may keep the old one")
    for doc in done.unread:
        print(f"{doc}: cannot be read as UTF-8 text; left out", file=sys.stderr)
    for said in done.refused:
        print(said, file=sys.stderr)
    for names in done.alike:
        print(f"note projects {names}: they differ only in letter case, so --project finds one of them")
    for name in done.skipped:
        print(f"note {name} is no day like 2026-12-14.md; skipped")
    for node in done.gone:
        key = f"node:{node}"
        print(as_commands_for(ROOT, (
            f"note {node}: its line is not in the log any more. The row stays and is not shown as current; "
            f"to take it out{in_powershell(key)}: uv run scripts/delete.py {quoted(key)} --reason TEXT --apply --kb {quoted(_kb_of(ctx))}")))
    for key in done.kept:
        print(f"note {key}: its line does not say this any more; the row stays, because it was reviewed")
    left = len(done.wrong) + len(done.unread) + len(done.refused)
    changed = f"{done.rows} row(s) written, {done.removed} removed" if done.rows or done.removed else "nothing to change"
    print(f"{'ok' if done.whole and not sync_error else 'PARTLY'} log index: {done.lines} line(s) in, {left} left out; {changed}")
    code = _tell_lessons(ctx, all_of_it.lessons)
    if beside:
        tell_beside(ctx, all_of_it.lessons.doubles, all_of_it.lessons.counted, _kb_of(ctx))
    elif all_of_it.lessons.doubles:
        print(open_doubles_line(all_of_it.lessons.counted.count, _command(ctx.named, "index")))
    if sync_error:
        print(as_commands_for(ROOT, f"FAIL log: derived store (kb.db) could not be rebuilt ({shown(sync_error, 200)}); run uv run scripts/build.py --kb <dir>"), file=sys.stderr)
        return 1
    return code or (0 if done.whole else PARTLY)


def _tell_lessons(ctx: KBContext, found: LessonsIndexed, only: str = "") -> int:
    """All that begins like a lesson in these files is counted, or named with its line. `only`: the source that was just named."""
    for said in found.refused:
        print(said, file=sys.stderr)
    chosen = [one for one in found.sources if only in ("", one.name)]
    for one in chosen:
        _tell_source(ctx, one)
    for key in found.kept:
        print(f"note {key}: no file says this any more; the row stays, because it was reviewed")
    return PARTLY if found.refused or any(one.left_out or one.not_read for one in chosen) else 0


def _tell_source(ctx: KBContext, one: FromFiles) -> None:
    for file, why in one.not_read:
        print(f"NOT read: {shown(one.name)}{f' {shown(file, 1000)}' if file else ''}: {why}; what was known of its lessons stays", file=sys.stderr)
    for file, line, why in one.left_out:
        print(f"{shown(one.name)} {shown(file, 1000)}:{line}: {why}; the lesson was left out", file=sys.stderr)
    for file, line, place in one.twice:
        print(f"note {shown(one.name)} {shown(file, 1000)}:{line}: the same lesson as {shown(place, 1000)}; it counts once")
    for node in one.gone:
        key = f"node:{node}"
        print(as_commands_for(ROOT, (
            f"note {node}: its lesson is in no file any more. The row stays and is not shown as current; "
            f"to take it out{in_powershell(key)}: uv run scripts/delete.py {quoted(key)} --reason TEXT --apply --kb {quoted(_kb_of(ctx))}")))
    new = f"{one.new} new{f', {one.changed} changed' if one.changed else ''}"
    print(f"{'PARTLY' if one.left_out or one.not_read else 'ok'} log files: {shown(one.name)}: {many(one.lessons, 'lesson')} in {many(one.files, 'file')} "
          f"({one.in_force} in force, {one.overruled} overruled), {new}; {len(one.left_out)} left out")


# ---- add and confirm ----------------------------------------------------------------------------


def _instead_waits(ctx: KBContext, target_id: str, kind: str) -> bool:
    from gungye_wiki.application.log_add_uc import all_lines
    from gungye_wiki.domain.row_hash import checked_by_person

    target = next((line for line in all_lines(ctx.fs, ctx.codec, ctx.pack, str(ctx.kb_dir), str(ctx.dump_dir))
                   if line.line_id == target_id and line.type == kind), None)
    if target is None:
        raise CannotIndex(f"^{target_id} is no readable {kind} line of this log; nothing was written")
    if kind == LESSON or target.by == PERSON:
        return True
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        return f"node:{target.node}" in checked_by_person(unit.everything())


def _lower_id(text: str, also: str = "") -> bool:
    return text.isascii() and text == text.lower() and is_word(text, also)


def _add(ctx: KBContext, kb: str, kind: str, texts: list[str], on: date | None, instead: str = "") -> int:
    """A line that does not say who wrote it is by an AI, unless a person in a terminal says it is their own."""
    from gungye_wiki.application.log_add_uc import add_lines
    from scripts._log_learn import New, Places, as_lesson, in_one_place

    from scripts._log_lessons import warn_different

    now = _today(ctx)
    if on and on > now:
        raise CannotIndex(f"{on} is still to come; nothing was written")
    day = (on or now).isoformat()
    given = []
    target_id = instead.removeprefix("^")
    if instead and (kind not in (LESSON, DECISION) or len(texts) != 1 or not _lower_id(target_id)):
        raise CannotIndex("--instead requires one lesson or decision and an earlier line id")
    for number, text in enumerate(texts, start=1):
        try:
            line = given_line(kind, text)
            if instead:
                key = "corrects" if kind == LESSON else "replaces"
                if key in line.keys or line.line_id:
                    raise WrongLine(f"remove the existing {key} or line id before giving a replacement")
                ref = f"{key}: ^{target_id}"
                with_ref = f"{line.text[:-1]}, {ref})" if line.keys else f"{line.text} ({ref})"
                line = given_line(kind, with_ref)
            given.append(line)
        except WrongLine as exc:
            reason = str(exc).replace("; it can have: ", "; allowed keys: ")
            raise CannotIndex(f"line {number}: {reason}; nothing was written") from None
    _refuse_from_elsewhere(ctx, [line.text for line in given], [name for line in given for value in line.keys.get("files", ()) for name in _comma(value)])
    _refuse_personal(ctx, f"{day}.md", [line.text for line in given])
    if any(line.by == GIT for line in given):
        raise CannotIndex("nobody writes by: git by hand; leave it out")
    by = AGENT
    if own := [line for line in given if line.by == PERSON or not line.by and _a_person_there()]:
        yes = _agrees("\n".join([
            *(line.text for line in own), "이 줄을 직접 적으셨습니까? AI가 적은 줄이면 N을 누르고 by: agent 를 붙이세요.",
            "Did you write this yourself? If an AI did, answer N and add by: agent."]))
        if not yes:
            raise AskAPerson("nothing was written: only a person in a terminal can say that a person wrote a line; an AI leaves by: person out")
        by = PERSON
    if kind == LESSON:
        for line in given:
            if not line.refs("corrects"):
                warn_different(ctx, _folder(ctx), line.project, line.said.split(" -> ", 1)[-1])
    places = Places(ctx) if kind == LESSON else None
    at, corrects = in_one_place(places, given) if places else (None, [])
    waits = False
    lessons: list[Lesson] = []
    if places and at:
        _refuse_personal(ctx, at.source.name, [line.text for line in given])  # what a person allowed for a day is not allowed for this file
        lessons = places.write(at, [New(as_lesson(line, day, by), wrong, proposal=bool(instead))
                                   for line, wrong in zip(given, corrects, strict=True)])
        where, ids, texts = at.at(lessons[0].place, *(one.line for one in lessons)), [one.id for one in lessons], [one.raw for one in lessons]
        new = [at.node(one) for one in ids]
        waits = bool(instead and lessons[0].proposes)
    else:
        if instead:
            waits = _instead_waits(ctx, target_id, kind) and (given[0].by or by) != PERSON
        added = add_lines(
            ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), doc=f"{day}.md", kind=kind, given=given, by=by,
            new_id=new_line_id, session=_session(ctx))
        new, where, texts = [f"log.{day}.{one.line_id}" for one in added], f"{day}.md:{', '.join(str(one.number) for one in added)}", [one.text for one in added]
        ids = [one.line_id for one in added]
    for text in texts:
        print(text)
    more = _find_from_now_on(ctx, new, where)
    print(f"ok log add: {many(len(new), 'line')} in {where} ({', '.join(ids)}){more}")
    if waits:
        suffix = " (미확인 · 고치자는 제안)" if kind == LESSON else ""
        print(f"note ^{target_id} remains active until confirmed by a person: ^{ids[0]} is a proposal{suffix}")
    if kind in (DONE, DECISION) and (long := [f"^{one} has {len(line.said)}" for one, line in zip(ids, given, strict=True) if len(line.said) > LONG]):
        print(f"note {', '.join(long)} letters, more than {LONG}. The log says in a sentence what was done or decided: put the details into the commit or "
              "a document, and name that here with commit: or link:")
    _say_what_waits(ctx, at.project if at else "", lessons)
    if files := list(dict.fromkeys(name for line in given for value in line.keys.get("files", ()) for name in _comma(value))):
        asked = Asked(files=tuple(files), limit=SHOWN, without=tuple(ids if at else new))
        print_lessons(ctx, _folder(ctx), asked, now, more=_command(ctx.named, "lessons", "--files", ",".join(files)), silent=True)
    return 0


def _refuse_personal(ctx: KBContext, doc: str, texts: list[str]) -> None:
    """An index would leave such a line out, with the value in the file already. Where a person allowed it for this day, it is no fault."""
    if of := {source for source, document in ctx.cfg.personal.allowed if document == doc}:
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            if source_of(unit.everything(), ctx.pack)["name"] in of:
                return
    for number, text in enumerate(texts, start=1):
        if found := find_personal(text, ctx.cfg.personal.patterns):
            raise CannotIndex(f"line {number}: it holds what {looks_like(found[0].kind)}; nothing was written. Say it without that")


def _find_from_now_on(ctx: KBContext, nodes: list[str], where: str) -> str:
    """Indexes what was just written, so that the next question finds it. Returns what is told of that, and of other lines."""
    indexed = _index(ctx, may_be_empty=True, assign_missing_ids=False)
    if indexed.sync_error:
        raise CannotIndex(_sync_fail(ctx, indexed.sync_error))
    done = indexed.days
    if not _stored(ctx, nodes):
        raise CannotIndex(f"it stands in {where} and is not found yet: {'; '.join((*done.refused, *indexed.lessons.refused)) or 'see'} {_command(ctx.named, 'index')}")
    left = len(done.wrong) + len(done.unread)
    more = FOUND + (f"; {left} other line(s) of the log are left out, see {_command(ctx.named, 'index')}" if left else "")
    if done.unnumbered:
        more += f"; {done.unnumbered} unnumbered line(s) left untouched, see {_command(ctx.named, 'index', '--write-ids')}"
    return more


def _sync_fail(ctx: KBContext, sync_error: str) -> str:
    return as_commands_for(
        ROOT,
        f"derived store (kb.db) could not be rebuilt ({shown(sync_error, 200)}); run uv run scripts/build.py --kb {quoted(str(ctx.kb_dir))}",
    )


def _learn(ctx: KBContext, kb: str, args: argparse.Namespace) -> int:
    """One lesson of an AI, written and indexed. Nobody is asked, so it is never more than unconfirmed, and nothing in it passes for another key."""
    from gungye_wiki.application.log_add_uc import SaidAlready
    from scripts._log_learn import New, Places, alike, as_lesson, said_in_the_log, words_of_user

    from scripts._log_lessons import warn_different

    line, day = _line_to_learn(ctx, args), _today(ctx).isoformat()
    if not line.refs("corrects"):
        warn_different(ctx, _folder(ctx), line.project, args.next)
    _refuse_from_elsewhere(ctx, [line.text, args.said or ""], args.files)
    places = Places(ctx)
    at, corrects = places.place_for(line.project, line.refs("corrects"))
    lesson, words = as_lesson(line, day) if at else None, words_of_user(args.said, alike(line))
    if words and not at:
        raise CannotIndex("--said counts only for a lesson that stands in a registered file. A line of the log is overruled when a person confirms "
                          "the new one with `confirm`: leave --said out. Nothing was written")
    if said := places.said_already(line.project, lesson or alike(line), corrects):
        print(f"ok log learn: nothing stored, {said}")
        return 0
    if not (at and lesson):
        return _learn_in_a_day(ctx, kb, line, f"{day}.md")
    stood = places.of(at, [lesson.id])
    if not stood and (there := said_in_the_log(ctx, line, places.of(at, corrects))):
        return _say_nothing_stored(ctx, SaidAlready(there))
    lesson = places.write(at, [New(lesson, corrects, words)])[0]
    where, over = at.at(lesson.place, lesson.line), [one for one in corrects if one not in lesson.proposes]
    more = _find_from_now_on(ctx, [at.node(lesson.id)], where)
    if stood:
        print(f"ok log learn: {lesson.id} stands in {where}{f' and holds in place of {chr(44).join(over)}' if over else ''}{more}")
    else:
        print(f"ok log learn: {lesson.id} written to {where}{more}, 미확인. To take it out, delete these two lines.")
        if over:
            print(f"note {', '.join(over)} is marked there as [overruled by {lesson.id}]; whoever takes the lesson out takes the mark out too")
        if not lesson.files:
            print("note no --files, so `lessons --files` will not find it")
    _say_what_waits(ctx, at.project, [lesson])
    return 0


def _say_what_waits(ctx: KBContext, project: str, lessons: Iterable[Lesson]) -> None:
    from scripts._log_learn import when_the_user_says_so

    for lesson in lessons:
        for wrong in lesson.proposes:
            print(f"note {wrong} is the user's and stays in force; {lesson.id} stands beside it as a proposal. {when_the_user_says_so(ctx, lesson, project, wrong)}")


def _line_to_learn(ctx: KBContext, args: argparse.Namespace) -> Line:
    if args.said is not None and not args.corrects:
        raise CannotIndex("--said belongs to --corrects: it is what the user said when they gave up a lesson of theirs; nothing was written")
    said = " -> ".join(" ".join(part.split()) for part in (args.happened, args.next))
    keys = {"when": " ".join(args.when.split()), "files": ", ".join(args.files), "corrects": f"^{args.corrects.removeprefix('^')}" if args.corrects else ""}
    keys = {key: value for key, value in keys.items() if value}
    text = f"[{args.project}] {said} ({', '.join(f'{key}: {value}' for key, value in keys.items())})"
    if found := find_personal(text, ctx.cfg.personal.patterns) or find_personal(args.said or "", ctx.cfg.personal.patterns):
        raise CannotIndex(f"it holds what {looks_like(found[0].kind)}; nothing was written. Say it without that")
    try:
        line = given_line(LESSON, text)
    except WrongLine as exc:
        raise CannotIndex(f"{exc}; nothing was written") from None
    if (line.said, line.keys) != (unicodedata.normalize("NFC", said), {key: (unicodedata.normalize("NFC", value),) for key, value in keys.items()}):
        raise CannotIndex("a text holds a key like `by:` in parentheses or behind a comma; nothing was written. Say it in plain words")
    return line


def _learn_in_a_day(ctx: KBContext, kb: str, line: Line, doc: str) -> int:
    from gungye_wiki.application.log_add_uc import SaidAlready, add_lines

    try:
        added = add_lines(
            ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), doc=doc, kind=LESSON, given=[line], by=AGENT,
            new_id=new_line_id, once=True, session=_session(ctx))[0]
    except SaidAlready as exc:
        return _say_nothing_stored(ctx, exc)
    node = f"log.{doc[:10]}.{added.line_id}"
    more = _find_from_now_on(ctx, [node], f"{doc}:{added.number}")
    if not more.startswith(FOUND):
        print(f"ok log learn: ^{added.line_id} stored in {doc}{more}")
        return 0
    key = f"node:{node}"
    print(as_commands_for(ROOT, (
        f"ok log learn: ^{added.line_id} stored in {doc}{more}, 미확인; to take it out{in_powershell(key)}: "
        f"uv run scripts/delete.py {quoted(key)} --reason TEXT --apply --kb {quoted(kb)}")))
    return 0


def _say_nothing_stored(ctx: KBContext, there: SaidAlready) -> int:
    if sync_error := _index(ctx, may_be_empty=True, assign_missing_ids=False).sync_error:  # it may have been written by hand and be in no row yet
        raise CannotIndex(_sync_fail(ctx, sync_error))
    out = "" if _stored(ctx, [there.line.node]) else ", and it was taken out or cannot be read"
    print(f"ok log learn: nothing stored, {there}{out}: {shown(there.line.said, 300)}")
    return 0


def _stored(ctx: KBContext, nodes: Collection[str]) -> bool:
    """Whether all of them have their row."""
    ids = sorted(set(nodes))
    with ctx.codec.look(str(ctx.dump_dir), "node") as unit:
        there = {row["id"] for at in range(0, len(ids), ROWS_AT_ONCE) for row in unit.find("node", id=ids[at:at + ROWS_AT_ONCE])}
    return there.issuperset(ids)


def _confirm(ctx: KBContext, ids: list[str]) -> int:
    from gungye_wiki.application.log_add_uc import confirm_line, to_confirm

    if not _a_person_there():
        raise AskAPerson(f"only a person confirms a line. Ask the user to run this themselves in a terminal window: {_command(ctx.named, 'confirm', *ids)}")
    sync_error = _index(ctx).sync_error  # so that the rows say what the lines say now
    if sync_error:
        raise CannotIndex(_sync_fail(ctx, sync_error))
    kb = {"kb_dir": str(ctx.kb_dir), "dump_dir": str(ctx.dump_dir)}
    asked = to_confirm(ctx.fs, ctx.codec, ctx.pack, ids=[i.removeprefix("^") for i in ids], **kb)
    left = 0
    for one in asked:
        if one.needs_nobody:
            print(f"^{one.line_id}: nothing to confirm, it is {one.grade}")
            continue
        if one.by_an_ai:
            print(f"^{one.line_id}: 지금은 다른 AI가 확인한 줄입니다. So far another AI confirmed this line, no person.")
        for line in one.lines:
            print(f"{line.doc}:{line.number}: " + "\n  ".join(map(spelled, line.text.splitlines())))
        asked_for = f"이 줄이 맞으면 {one.line_id} 를 그대로 입력하세요. Type {one.line_id} if this is right: "
        if answered(asked_for, wanted=one.line_id).removeprefix("^") != one.line_id:
            print(f"\n^{one.line_id} was not confirmed")
            left += 1
        elif why := confirm_line(ctx.codec, ctx.clock, kb["dump_dir"], ctx.pack, ctx.check_rows, one):
            raise CannotIndex(why)
        else:
            print(f"ok ^{one.line_id} is confirmed")
    if left < len(asked):
        sync_code = _tell(ctx, _index(ctx))  # what a confirmed line ties, and what it ended
        return ONLY_A_PERSON if left else sync_code
    return ONLY_A_PERSON if left else 0


# ---- ask and report -----------------------------------------------------------------------------


def _types(text: str) -> tuple[str, ...]:
    kinds = tuple(type_named(part) for part in text.split(","))
    if not all(kinds):
        raise argparse.ArgumentTypeError(f"one or more of: {', '.join(HEADINGS)}")
    return kinds


def _day(text: str) -> date:
    if not is_day(f"{text}.md"):
        raise argparse.ArgumentTypeError("a day like 2026-12-14")
    return date.fromisoformat(text)


def _today(ctx: KBContext) -> date:
    return calendar_of(None, ctx.cfg.timezone, ctx.clock.now()).now.date()


def _say_not_indexed(ctx: KBContext) -> None:
    """Asking writes nothing, so what the rows do not hold yet is only told."""
    try:
        folder = _folder(ctx)
        days, left = not_seen(ctx.kb_dir, folder, ctx.dump_dir)

        def there(ids: list[str]) -> set[str]:
            with _rows(ctx) as rows, ctx.codec.look(str(ctx.dump_dir)) as unit:
                deleted = unit.deletions().keys()
                return {*rows.nodes(ids), *(one for one in ids if f"node:{one}" in deleted)}  # nobody misses what was taken out

        left = sorted([*left, *not_indexed(ctx.fs, str(folder), days, there)])
    except CannotIndex as exc:
        print(f"WARN log: {exc}", file=sys.stderr)
        return
    if left:
        print(f"WARN log: {len(left)} line(s) are not in this answer yet ({', '.join(left[:5])}{', ...' if len(left) > 5 else ''}): {_command(ctx.named, 'index')}", file=sys.stderr)


def _conditions(args: argparse.Namespace, today_is: date, status: str = "open") -> list[str]:
    """The options of `ask` as those of answer.py."""
    kinds, wheres = args.type or (), []
    if args.project:
        wheres.append(f"project = {unicodedata.normalize('NFC', args.project)}")
    if args.when:
        if is_lookback(args.when):
            wheres.append(f"day >= {args.when}")
            wheres.append(f"day <= {today_is.isoformat()}")
        else:
            wheres.append(f"day = {args.when}")
    if args.since:
        wheres.append(f"day >= {args.since}")
    if args.until:
        wheres.append(f"day <= {args.until}")
    out: list[str] = []
    if args.due_within is not None:  # `3d` of a filter lies in the past
        kinds = kinds or (TODO,)
        wheres.append(f"due <= {(today_is + timedelta(days=args.due_within)).isoformat()}")
    if args.open and kinds == (DECISION,):
        out += ["--state", "open"]
    elif args.open or args.due_within is not None:
        wheres.append(f"status = {status}")
    if kinds:
        out += ["--type", ",".join(kinds)]
    for where in wheres:
        out += ["--where", where]
    if not args.words and (kinds or wheres):
        out += ["--sort", "due"] if args.due_within is not None else ["--sort", "day", "--desc"]
    return out


@contextlib.contextmanager
def _only_with(words: str, limit: int) -> Iterator[list[str]]:
    """Options for answer.py that find what holds the words. Every line is tied to its project, so with the ties all of it would come."""
    plan = {"question": words, "steps": [
        {"op": "Seed", "args": {"text": words, "limit": limit}, "out": "s1"}, {"op": "Output", "args": {"vars": ["s1"]}, "out": "out"}]}
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "plan.json"
        file.write_text(json.dumps(plan), encoding="utf-8")
        yield ["--plan", str(file)]


def _say_what_open_leaves_out(ctx: KBContext, kb: str, args: argparse.Namespace) -> None:
    """A decision has no status, and a line may have been ended by one that nobody confirmed."""
    asked = argparse.Namespace(**{**vars(args), "words": ""})
    now = _today(ctx)

    def lines(given: list[str]) -> dict[str, dict]:
        ids = [str(f["id"]) for f in _packet(ctx, kb, given)["facts"]]
        with _rows(ctx) as rows:
            found = rows.nodes(ids)
        return {i: found[i] for i in ids if i in found and found[i]["type"] in HEADINGS}

    def say(what: str, left: list[dict], command: str) -> None:
        if left:
            names = [f"^{line['attrs']['line_id']}" for line in left]
            print(f"WARN log: {len(left)} {what} ({', '.join(names[:5])}{', ...' if len(left) > 5 else ''}): {command}", file=sys.stderr)

    if args.open and args.due_within is None and args.type != (DECISION,) and (not args.type or DECISION in args.type):
        asked.type = (DECISION,)
        say("open decision(s) are not in this answer", [x for x in lines(_conditions(asked, now)).values() if x["type"] == DECISION], _command(ctx.named, "ask", "--type", DECISION, "--open"))
        asked.type = args.type
    ended = [x for x in lines(_conditions(asked, now, "ended")).values() if x["attrs"].get("status") == "ended" and x["confidence"] == "heuristic"]
    if not ended:
        return
    with _rows(ctx) as rows:
        passed = passed_by_person(rows.reviews(f"node:{x['id']}" for x in ended))
    left = [x for x in ended if x["attrs"].get("by") == PERSON or f"node:{x['id']}" in passed]
    say("line(s) of a person were ended by a line that nobody confirmed and are not in this answer", left, _command(ctx.named, "confirm", *(str(x["attrs"]["line_id"]) for x in left[:5])))


def _empty_ask_notes(ctx: KBContext, kb: str, args: argparse.Namespace) -> None:
    if args.project:
        with _rows(ctx) as rows:
            projects = sorted({p for p in rows.holding("project").values() if p})
        wanted = unicodedata.normalize("NFC", args.project)
        if projects and wanted not in projects:
            print(f"note log ask: no entry for project {shown(wanted)}; recorded projects: {', '.join(map(shown, projects))}")
    if not args.type:
        lesson_args = argparse.Namespace(**{**vars(args), "type": (LESSON,)})
        lesson_given = _conditions(lesson_args, _today(ctx))
        if args.words:
            with _only_with(args.words, ctx.pack.max_rows) as plan:
                lesson_facts = _page(kb, [*lesson_given, *plan])["facts"]
        else:
            lesson_facts = _page(kb, lesson_given)["facts"]
        if lesson_facts:
            print(f"note log ask: {len(lesson_facts)} lesson(s) match these filters; add --type lesson to include them")


def _ask(ctx: KBContext, kb: str, args: argparse.Namespace) -> int:
    from scripts import answer as answer_script

    given = _conditions(args, _today(ctx))
    if not args.words and not given:
        raise CannotIndex("ask for something: words, or one of --type, --project, --when, --since, --until, --open, --due-within")
    if args.words and args.after:
        raise CannotIndex("--after goes through a list without words; with words, --limit gives more")
    _say_not_indexed(ctx)
    if (args.open or args.due_within is not None) and args.type != (DECISION,):
        _say_what_open_leaves_out(ctx, kb, args)
    more = [*(["--after", args.after] if args.after else []), *(["--format", "json"] if args.json else []), "--kb", kb]
    if args.words:
        limit = args.limit or 10
        if "--type" not in given:  # not the projects, whose name may be one of the words
            given += ["--type", ",".join([*_FACTS, "option"])]
        with _only_with(args.words, ctx.pack.max_rows) as plan:
            fits = _page(kb, [*given, *plan])["facts"]
        left = max(len(fits) - limit, 0)
        out = io.StringIO()
        with _only_with(args.words, limit) as plan, contextlib.redirect_stdout(out):
            code = answer_script.main([*given, *plan, *more, "--", args.words], asked=True, show_program=False)
        said = out.getvalue()
        if args.json and not code:
            packet = json.loads(said)
            packet["left_out"] = max(packet["left_out"], left)  # the answer counts some of the same lines
            said = json.dumps(packet, ensure_ascii=False, indent=2) + "\n"
        elif left:  # the answer counts only some of these lines, so its own number would contradict the one below
            said = "".join(line for line in said.splitlines(keepends=True) if not line.startswith(_ANSWER_LEFT_OUT))
        print(said, end="")
        if left:
            print(f"{left} more: --limit {len(fits)}", file=sys.stderr if args.json else sys.stdout)
        if not args.json and code == 0 and not fits:
            _empty_ask_notes(ctx, kb, args)
        return code
    if "--type" not in given:
        given += ["--type", ",".join(_FACTS)]
    if args.json:
        return answer_script.main([*given, *(["--limit", str(args.limit)] if args.limit else []), *more], asked=True, show_program=False)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = answer_script.main([*given, *(["--limit", str(args.limit)] if args.limit else []), *more], asked=True, show_program=False)
    said = out.getvalue()
    print(said, end="")
    if code == 0 and "근거 사실 **0건**" in said:
        _empty_ask_notes(ctx, kb, args)
    return code


def _page(kb: str, given: list[str]) -> dict:
    from scripts import answer as answer_script

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = answer_script.main([*given, "--format", "json", "--kb", kb])
    if code:
        raise CannotIndex("the rows could not be asked for; see above")
    return json.loads(out.getvalue())


def _packet(ctx: KBContext, kb: str, given: list[str]) -> dict:
    """The answer to these conditions, all of its pages in one."""
    whole: dict = {}
    after: list[str] = []
    while True:
        page = _page(kb, ["--limit", str(ctx.pack.max_rows), *given, *after])
        if not whole:
            whole = page
        else:
            for part in ("facts", "edges", "stale"):
                whole[part] += [x for x in page[part] if x not in whole[part]]
        following = next((f["next"] for f in page.get("filter") or [] if f.get("next")), "")
        if not following or following in after:
            return whole
        after = ["--after", following]


def _report(ctx: KBContext, kb: str, args: argparse.Namespace) -> int:
    from gungye_wiki.domain.log_report import Reported, problems_of, render, week_of

    now = _today(ctx)
    if args.week is not None:
        first, last = week_of(now - timedelta(days=7) if args.week == "last" else now if args.week == "this" else args.week)
    else:
        first = last = args.day or now
    if first > now:
        raise CannotIndex(f"{first} is still to come")
    last = min(last, now)
    _say_not_indexed(ctx)
    packet = _packet(ctx, kb, [
        "--where", f"day >= {first.isoformat()}", "--where", f"day <= {last.isoformat()}", "--type", ",".join(HEADINGS), "--sort", "day"])
    changed = dict.fromkeys(str(s["id"]).removeprefix("node:") for s in packet["stale"])
    with _rows(ctx) as rows:
        attrs = {i: n["attrs"] for i, n in rows.nodes([*(str(f["id"]) for f in packet["facts"]), *changed]).items() if n["type"] in HEADINGS}
    report = Reported(
        first, last, tuple(f for f in packet["facts"] if f["id"] in attrs),
        tuple(i for i in changed if first.isoformat() <= str(attrs.get(i, {}).get("day", "")) <= last.isoformat()), attrs, packet["unverified_badge"])
    if args.check is None:
        print(json.dumps(packet, ensure_ascii=False, indent=2) if args.json else render(report), end="\n" if args.json else "")
        return 0
    text = unicodedata.normalize("NFC", Path(args.check).read_text(encoding="utf-8"))
    problems = problems_of(text, report)
    if not text.strip():
        problems.append("the file is empty")
    if report.facts:
        problems += validate_ai_response_against_packet(text, packet)[1]
    for problem in problems:
        print(f"FAIL log report: {problem}", file=sys.stderr)
    if not problems:
        print("ok log report: each line of the text names lines of the log")
    return 1 if problems else 0


# ---- the clones of the person ---------------------------------------------------------------------


def _read_already(top: str) -> str:
    """The wiki on the user's list that has this clone among its sources, with nothing left to accept; "" for none."""
    for entry in read_list():
        try:
            ctx = load_kb_context(entry.path, sources="skip")
            if ctx.cfg.identity.id != entry.id:
                continue  # another wiki lies in that folder now
            with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
                raws = own_sources(unit.find("source"))
            places = [Path(resolve_source(raw, str(ctx.kb_dir), ctx.fs).location) for raw in raws if "://" not in str(raw["location"]) and raw["kind"] != LESSONS]
            if any(place.resolve() == Path(top) and not open_questions(Path(ctx.kb_dir), [place]) for place in places):
                return entry.name
        except (OSError, ValueError, RuntimeError, SourceUnreachableError):
            continue  # a wiki that cannot be read, or that waits for a yes itself, accepts nothing
    return ""


def _is_project(name: str) -> bool:
    """Whether it can stand in the brackets of a line."""
    return name.isprintable() and name == name.strip() and 0 < len(name) <= 60 and not set(name) & set("|()[],:^")


def _wiki_of_the_log(own: OwnLog | ApartLog) -> Path:
    """The folder of the log whose settings these are, which need not be the one that was named; the home folder while there is none, which is nowhere
    that goes away with a source."""
    from gungye_wiki.adapters.which_kb import WhichKBError

    if isinstance(own, ApartLog):
        return Path(own.kb)
    with contextlib.suppress(WhichKBError):
        if own.kb:
            return Path(resolve_kb(f"@{own.kb}"))
    return user_home()


def _repos(ctx: KBContext, args: argparse.Namespace) -> int:
    own = settings_of(ctx)
    if args.what in (None, "list"):
        for repo in own.repos:
            tickets = f"; tickets {', '.join(repo.tickets)}" if repo.tickets else ""
            print(f"{shown(repo.name)}: {shown(repo.folder, 1000)}; commits by {shown(', '.join(repo.emails), 1000)}{tickets}")
        print(f"ok log repos: {len(own.repos)}")
        return 0
    if args.what == "remove":
        if own.repo(args.name) is None:
            raise CannotIndex(f"no folder is named {shown(args.name)}; see {_command(ctx.named, 'repos', 'list')}")
        write_own_log(read_own_log().having(replace(own, repos=tuple(r for r in own.repos if r.name != args.name))))
        print(f"ok log repos: {args.name} is not looked into any more; its lines stay")
        return 0
    folder = expanded_path(args.folder).resolve()
    top = top_of(str(folder)) if folder.is_dir() else ""
    if not top:
        raise CannotIndex(f"{shown(str(folder), 1000)} is no clone of a git repository")
    top = str(Path(top).resolve())
    _refuse_from_elsewhere(ctx, (), [top])
    if all(repo.folder != top for repo in own.repos) and (refused := not_lasting(Path(top), _wiki_of_the_log(own))):
        raise CannotIndex(refused.why)
    name = unicodedata.normalize("NFC", args.name or Path(top).name)
    if not _is_project(name):
        raise CannotIndex("a name has at most 60 characters and none of | ( ) [ ] , : ^; choose one with --name")
    if (there := own.repo(name)) and there.folder != top:
        raise CannotIndex(f"{name} is the name of {shown(there.folder, 1000)} already; choose another one with --name")
    emails = tuple(dict.fromkeys(e for e in (address_in(top), *args.email) if e))
    if not emails:
        raise CannotIndex("this clone does not say who you are; name the address of your commits with --email")
    if bad := next((t for t in args.ticket if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,30}", t)), ""):
        raise CannotIndex(f"{shown(bad)} is not how a ticket begins; for SHOP-12 it is SHOP")
    again = _command(ctx.named, "repos", "add", top, *(["--name", name] if name != Path(top).name else []), *(w for e in args.email for w in ("--email", e)),
                     *(w for t in args.ticket for w in ("--ticket", t)))
    # Whose commits count as the user's own, beyond the address that the clone names, no wiki was ever told.
    known = _read_already(top) if set(emails) <= {address_in(top)} else ""
    yes = bool(known) or _agrees(
        f"{spelled(top)}\n이 폴더를 작업 일지가 {name}(으)로 읽어도 될까요? {spelled(', '.join(emails))}의 커밋 제목과 파일 이름만 보고, 서버에는 묻지 않습니다.\n"
        "May the work log look into this folder? It reads the subjects and file names of the commits by these addresses, and asks no server.")
    if not yes:
        raise AskAPerson(
            "nothing was changed" if yes is not None
            else f"only a person can say yes to this. Ask the user to run it themselves in a terminal window{in_powershell(top)}: {again}")
    new = OwnRepo(name, top, emails, tuple(dict.fromkeys(args.ticket)))
    kept = [r for r in own.repos if r.folder != top]
    at = next((n for n, r in enumerate(own.repos) if r.folder == top), len(kept))
    write_own_log(read_own_log().having(replace(own, repos=(*kept[:at], new, *kept[at:]))))
    print(f"ok log repos: {name} is {shown(top, 1000)}{f'; nobody was asked, because {known} reads it already' if known else ''}")
    return 0


# ---- logs apart ---------------------------------------------------------------------------------


def _apart(args: argparse.Namespace) -> int:
    from gungye_wiki.adapters.lesson_places import forget_apart

    own = read_own_log()
    if args.what in (None, "list"):
        for one in own.apart:
            print(f"{one.name}: {shown(one.kb, 1000)}; for what is done below {folders_of(one)}")
        print(f"ok log apart: {len(own.apart)}")
        return 0
    place = expanded_path(args.folder).resolve()
    if args.what == "add":
        return _set_apart(place, args)
    found = next((log for log in own.apart if str(place) in log.folders), None)
    if found is None:
        raise CannotIndex(f"no log apart has the folder {shown(place, 1000)}; see {_command(None, 'apart', 'list')}")
    yes = _agrees(
        f"{spelled(str(place))}\n이 폴더에서 한 일을 앞으로 다른 일지에도 적을 수 있게 할까요? 지금은 {found.name} 일지에만 적습니다.\n"
        f"May your other logs take what is done in this folder from now on? Until now only the log {found.name} does.")
    if not yes:
        raise AskAPerson("nothing was changed" if yes is not None else (
            f"only a person can say yes to this. Ask the user to run it themselves in a terminal window{in_powershell(str(place))}: {_command(None, 'apart', 'remove', str(place))}"))
    left = tuple(folder for folder in found.folders if folder != str(place))
    write_own_log(own.having(replace(found, folders=left)) if left else replace(own, apart=tuple(log for log in own.apart if log != found)))
    if not left:
        forget_apart(found.name)
    print(f"ok log apart: {shown(place, 1000)} belongs to no log apart any more; the log {found.name} stays as it is in {shown(found.kb, 1000)}")
    return 0


def _set_apart(place: Path, args: argparse.Namespace) -> int:
    """Nobody is asked: it makes a new folder at most, and from then on less is taken and shown than before."""
    if not place.is_dir() or not str(place).isprintable():
        raise CannotIndex(f"{shown(place, 1000)} is no folder, or its name has characters that cannot be shown")
    own = read_own_log()
    known = next((one for one in own.apart if one.name == args.name), None)
    if not args.kb and not known:
        raise CannotIndex("say where that log is to lie and what it is called: --kb <folder> --name <name>")
    folder = expanded_path(args.kb).resolve() if args.kb else Path(known.kb if known else "")
    there, name = _named(folder, args.name)
    if problem := problem_with("name", name or ""):
        raise CannotIndex(f"{problem}; say it with --name")
    assert name
    if why := cannot_be_apart(own, place, folder, name):
        raise CannotIndex(f"{why}. Nothing was changed")
    before, remotes = own.of(folder), remotes_around(folder)
    old = before if isinstance(before, ApartLog) else ApartLog(name, str(folder), ())
    if remotes.names and remotes.mark != old.remotes and not (yes := _agrees_to(remotes)):
        raise AskAPerson("nothing was changed: name a folder outside of that repository with --kb" if yes is not None else (
            f"{shown(folder, 1000)} lies in a git repository with a remote, and whoever reads that reads the log. Name another folder with --kb, or ask the user "
            f"to run this themselves in a terminal window{in_powershell(str(folder))}: {_command(str(folder), 'apart', 'add', str(place), '--name', name)}"))
    if code := _make_folder(folder, name, there, remotes):
        return code
    folders = old.folders if is_below(place, old.folders) else (*(one for one in old.folders if not is_below(Path(one), [str(place)])), str(place))
    write_own_log(read_own_log().having(replace(old, folders=folders, remotes=remotes.mark)))
    print(f"ok log apart: what is done below {shown(place, 1000)} goes into the log {name} in {shown(folder, 1000)}, and no other log takes anything from there")
    if any(Path(e.path).resolve() == folder for e in read_list()):
        print(as_commands_for(ROOT, f"note {name} is on your list, so a question to every knowledge base reads it from anywhere; to end that: uv run scripts/peers.py remove {quoted(name)}"))
    return 0


# ---- files of lessons ---------------------------------------------------------------------------


def _place_of(ctx: KBContext, raw: Mapping[str, Any]) -> Path:
    return Path(source_place(raw, str(ctx.kb_dir), ctx.fs))


def _keep_source(ctx: KBContext, row: dict[str, Any], settings: dict[str, str]) -> None:
    kept = record_row(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, "source", {**row, "settings_json": json.dumps(settings, ensure_ascii=False, sort_keys=True)})
    if not kept.ok:
        raise CannotIndex(kept.error)


def _files(ctx: KBContext, args: argparse.Namespace) -> int:
    from scripts._log_doubles import tell_what_went_for

    sources = sources_of_lessons(ctx)
    if args.what in (None, "list"):
        return _list_files(ctx, sources)
    if args.what == "add":
        return _add_files(ctx, sources, args)
    raw = next((one for one in sources if one["name"] == args.name and is_read(one)), None)
    if raw is None:
        raise CannotIndex(f"no file of lessons is named {shown(args.name)}; see {_command(ctx.named, 'files', 'list')}")
    done = _index(ctx, may_be_empty=True)
    _keep_source(ctx, raw, {**json.loads(raw["settings_json"] or "{}"), REMOVED: _today(ctx).isoformat()})
    take_back_one(_place_of(ctx, raw).resolve(), lesson_fact(Path(ctx.kb_dir).resolve()))
    if sync_error := _index_lessons(ctx, done.days, done.seen).sync_error:  # the hook reads it no more
        raise CannotIndex(_sync_fail(ctx, sync_error))
    print(f"ok log files: {args.name} is not read any more; the file itself, its rows and their reviews stay, and `files add` reads it again")
    tell_what_went_for(ctx, args.name, _kb_of(ctx))
    return 0


def _list_files(ctx: KBContext, sources: list[dict[str, Any]]) -> int:
    """How many lessons stand in the files now. Of one that is read no more: how many rows there are."""
    gate, last = LessonFolder(Path(ctx.kb_dir)), lessons_read(ctx.kb_dir)
    with ctx.codec.look(str(ctx.dump_dir), "node") as unit:
        ids = [str(node["id"]) for node in unit.find("node", type=LESSON)]
    for raw in sources:
        name, place, settings = str(raw["name"]), _place_of(ctx, raw), json.loads(raw["settings_json"] or "{}")
        known = sum(one.startswith(f"{OF_A_FILE}{name}.") for one in ids)
        here = f"{shown(name)}: {shown(place, 1000)}; {shown(settings.get('project') or 'all projects')}"
        if REMOVED in settings:
            print(f"{here}; {many(known, 'lesson')}; taken out on {settings[REMOVED]}, not read")
            continue
        try:
            src = resolve_source(raw, str(ctx.kb_dir), ctx.fs)
            texts = {place / one if place.is_dir() else place: gate.read(src, one) for one in gate.list_files(src)}
            sizes, state = {file: len(text) for file, text in texts.items()}, gate.head(src)
        except OSError as exc:
            print(f"{here}; {many(known, 'lesson')} when it was read last")
            print(f"NOT read: {shown(place, 1000)}: {exc}", file=sys.stderr)
            continue
        print(f"{here}; {many(len({lesson.id for text in texts.values() for lesson in read_lessons(text).lessons}), 'lesson')}")
        if last.get(name) != state:
            print(f"note {shown(name)}: changed since it was read here; this reads it again: {_command(ctx.named, 'index')}")
        for file, size in sizes.items():
            if size > MANY_BYTES:
                print(f"note {shown(file, 1000)} has {size} bytes and is read whole at each question: divide it into files for each month such as 2026-12.md")
    print(f"ok log files: {len(sources)}")
    return 0


def _files_there(place: Path) -> list[str]:
    """The names of the files of lessons in a place that somebody names. Nothing of them is read."""
    from gungye_wiki.adapters.lesson_places import in_its_clone

    if in_clone := in_its_clone(place):
        raise CannotIndex(f"{shown(place, 1000)} lies in a worktree, which goes away with its branch. Name the one of the clone: {shown(in_clone, 1000)}")
    if place.is_file() and is_lesson_file(place.name):
        return [place.name]
    if place.is_dir():
        with os.scandir(place) as entries:
            if found := sorted(entry.name for entry in entries if is_lesson_file(entry.name)):
                return found
    raise CannotIndex(f"{shown(place, 1000)} is no file of lessons and holds none. Such a file is called lessons.md, or 2026-12.md for a month")


def _name_of_source(ctx: KBContext, wanted: str | None, project: str) -> str:
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        taken = {str(raw["name"]).casefold() for raw in unit.find("source")}
    if wanted is None:
        base = "".join(c if c.isalnum() else "-" for c in project or ALL) + "-lessons"
        return next(name for n in count(1) if (name := base if n == 1 else f"{base}-{n}").casefold() not in taken)
    if not wanted or len(wanted) > 60 or not all(c.isalnum() or c in "-_" for c in wanted):  # it stands in the id of each lesson
        raise CannotIndex("a name has at most 60 letters and digits, and - or _ between them; choose one with --name")
    if wanted.casefold() in taken:
        raise CannotIndex(f"{wanted} is the name of another source already; choose another one with --name")
    return wanted


def _location(ctx: KBContext, place: Path) -> str:
    """Below the home folder it is told from the knowledge base on, so that it holds on another computer too and names no user."""
    kb_dir, home = Path(ctx.kb_dir).resolve(), user_home().resolve()
    if place.is_relative_to(home) and kb_dir.is_relative_to(home):
        said = Path(os.path.relpath(place, kb_dir)).as_posix()
        if Path(ctx.fs.place_here(str(ctx.kb_dir), said)) == place:
            return said
    return str(place)


def _yes_to_lessons(place: Path, files: list[str], project: str, plan: Plan, again: str) -> None:
    """A person says that an AI may follow what stands there, and that the log loses what `plan` names."""
    from scripts._log_doubles import in_the_question

    remotes = remotes_around(place)
    pulled = (
        f"\n원격 저장소({spelled(', '.join(remotes.names))})에서 받아 오는 교훈도 그대로 따릅니다. What a pull brings from there is followed too. "
        "새로 적힌 교훈은 push하면 그 저장소에 올라갑니다. What is written goes there with a push." if remotes.names else "")
    later = (
        f"\n지금 있는 파일: {spelled(', '.join(files))}. 나중에 생기는 lessons.md와 2026-12.md 같은 파일도 읽습니다. Such files that are made later are read too."
        if place.is_dir() else "")
    yes = _agrees(
        f"{spelled(place)}{later}{pulled}{in_the_question(plan, bool(remotes.names))}\n"
        f"여기에 적힌 교훈을 이 컴퓨터의 AI가 읽고 따릅니다({spelled(project or '모든 프로젝트')}). 이 파일을 고칠 수 있는 사람은 AI가 일하는 방법을 바꿀 수 있습니다. "
        "AI가 새로 배운 교훈도 이 자리에 적습니다. 내용을 먼저 보셨고, 등록할까요?\n"
        f"An AI on this machine follows the lessons that stand there (for {spelled(project or 'every project')}). Whoever can write there tells it how to work. "
        "What an AI learns is written there too. Did you look at it, and may it be read and written?")
    if not yes:
        raise AskAPerson("nothing was registered" if yes is not None else (
            f"only a person can say yes to this. Ask the user to run it themselves in a terminal window{in_powershell(str(place))}: {again}"))


def _add_files(ctx: KBContext, sources: list[dict[str, Any]], args: argparse.Namespace) -> int:
    from scripts._log_doubles import Plan, in_the_question, move_into_the_file, plan_for, take_out, tell_beside

    project, place = unicodedata.normalize("NFC", args.project), expanded_path(args.place).resolve()
    if not _is_project(project):
        raise CannotIndex(f"a project has at most 60 characters and none of | ( ) [ ] , : ^; {ALL} is for every project")
    if not str(place).isprintable() or str(place) != str(place).strip():
        raise CannotIndex("the path has characters that cannot be shown, so nobody could say yes to it; rename the folder first")
    _refuse_from_elsewhere(ctx, (), [place])
    if why := only_for_this_one(ctx, place):
        raise AskAPerson(f"nothing was registered: {why}", needs_terminal=False)
    project = "" if project == ALL else project
    files, before = _files_there(place), {_place_of(ctx, raw).resolve(): raw for raw in sources}
    if there := next((raw for at, raw in before.items() if is_read(raw) and (at.parent == place and is_lesson_file(at.name) or place.parent == at and is_lesson_file(place.name))), None):
        raise CannotIndex(f"its lessons are read as {shown(there['name'])} already; take that one out first: {_command(ctx.named, 'files', 'remove', str(there['name']))}")
    if place not in before and (refused := not_lasting(place, Path(ctx.kb_dir))):
        raise CannotIndex(refused.why)
    known = before.get(place)
    if known and args.name not in (None, known["name"]):
        raise CannotIndex(f"it is registered as {shown(known['name'])}; leave --name out")
    name = str(known["name"]) if known else _name_of_source(ctx, args.name, project)
    done, fact = _index(ctx, may_be_empty=True), lesson_fact(Path(ctx.kb_dir).resolve())  # a line of the log may say the same as a lesson
    plan = plan_for(ctx, place, name, project, done.days.gone) if _a_person_there() else Plan()
    if is_trusted(place, fact):
        if plan.going and not _agrees(f"{spelled(place)}\n{in_the_question(plan, bool(remotes_around(place).names))}\n그렇게 할까요? Do you want that?"):
            plan = Plan()
    else:
        _yes_to_lessons(place, files, project, plan, _command(
            ctx.named, "files", "add", str(place), "--project", args.project, *(["--name", args.name] if args.name else [])))
        remember(place, fact)
        if not is_trusted(place, fact):
            raise CannotIndex(f"your yes could not be kept: {written_by_others() or 'the list of what you accepted cannot be read'}")
        forget()  # the index before the question met a place without a yes
    _keep_source(
        ctx, {"name": name, "kind": LESSONS, "location": known["location"] if known else _location(ctx, place), "main_branch": None}, {"project": project})
    done = _index_lessons(ctx, done.days, done.seen)
    if number := move_into_the_file(ctx, plan, name):
        done = _index_lessons(ctx, done.days, done.seen)
    first = done.lessons
    if take_out(ctx, plan, name, first):  # only now, when their lessons have rows: a stop in between leaves both
        done = _index(ctx, may_be_empty=True)
    if done.sync_error:
        raise CannotIndex(_sync_fail(ctx, done.sync_error))
    code = _tell_lessons(ctx, first, name)
    if number:
        print(f"ok log files: {many(number, 'lesson')} moved from the log into {shown(place, 1000)}")
    tell_beside(ctx, done.lessons.doubles, done.lessons.counted, _kb_of(ctx))
    if any(one.name == name and one.lessons for one in done.lessons.sources):
        print(f"note only one program writes to a registered file: use {_command(ctx.named, 'learn')} for new lessons, and no other one such as lessons_add.py")
    return code


# ---- lessons ------------------------------------------------------------------------------------


def _move_lessons(args: argparse.Namespace, now: date) -> int:
    moves = LessonMoves(LocalLessonMoveStore())
    if args.to_move:
        print(move_page(*moves.to_move(os.getcwd(), now), f"{starter(ROOT)} log"))
        return 0
    *named, skill = args.moved
    ids = [one for word in named for one in _comma(word)]
    if not ids:
        raise CannotIndex("--moved takes the ids of the lessons and then the skill")
    results = moves.moved(ids, skill, os.getcwd())
    for one, why in results:
        print(f"NOT moved {shown(one)}: {why}" if why else f"ok log lessons: {one} is marked as held by {shown(skill)}")
    return 1 if any(why for _, why in results) else 0


def _lessons(ctx: KBContext, kb: str, args: argparse.Namespace) -> int:
    project, folder, now = unicodedata.normalize("NFC", args.project or ""), _folder(ctx), _today(ctx)
    if args.to_move or args.moved:
        return _move_lessons(args, now)
    if args.audit_skills or args.promote:
        from scripts._log_lessons import skill_review

        return skill_review(ctx, folder, project_for_question(ctx, project, args.all_projects), args)
    if args.apply or args.yes or args.sync or args.line or args.json:
        raise CannotIndex("use --audit-skills or --promote with these options")
    if args.reset_shown:
        reset_shown()
        print("ok log lessons: shown history cleared")
        return 0
    if not (args.words or args.files or args.project or args.all or args.all_projects or args.id or args.never_shown or args.clusters):
        raise CannotIndex("say what the work is about: words, --files or --project; --all shows every lesson")
    project = project_for_question(ctx, project, args.all_projects)
    _say_not_indexed(ctx)
    if args.clusters:
        print_clusters(ctx, folder, project)
    elif args.id:
        print_one(ctx, folder, args.id, now)
    else:
        print_lessons(ctx, folder, Asked(args.words or "", tuple(args.files), project, args.limit, args.never_shown, args.all), now)
        if more := lessons_for_every_project(ctx, args.words or "", args.files) if args.words or args.files else "":
            print(f"note lessons that hold for every project are in your main log too: {more}")
    return 0


def _is_mine_alone(other: KBContext) -> bool:
    """A private wiki that the user listed as their own, and that no push brings to strangers. Whatever cannot be found out says no."""
    from gungye_wiki.adapters.push_answers import AnswersOfThisUser
    from gungye_wiki.adapters.vcs.public_remote import AnonymousQuestion
    from gungye_wiki.application.push_check_uc import open_to_others
    from scripts.push_check import missing_push_check

    folder, who = Path(other.kb_dir).resolve(), other.cfg.identity
    if who.visibility != PRIVATE or not any(e.trust and e.id == who.id and Path(e.path).resolve() == folder for e in read_list()):
        return False
    try:
        hook = GitPushHook(folder, ROOT)
        if not hook.repository:
            return True
        return not missing_push_check(folder) and not open_to_others(
            hook.known_push_addresses(), AnonymousQuestion(), AnswersOfThisUser(), windows_paths())
    except (OSError, ValueError, RuntimeError, SourceUnreachableError):
        return False


def _share(ctx: KBContext, line_id: str, to: str) -> int:
    """One lesson becomes a line of the log of another knowledge base, unconfirmed there until somebody of that one looks at it."""
    from gungye_wiki.application.log_add_uc import add_lines, holds_already, to_confirm

    line_id = line_id.removeprefix("^")
    again = _command(ctx.named, "share", line_id, "--to", to)
    sync_error = _index(ctx).sync_error
    if sync_error:
        raise CannotIndex(_sync_fail(ctx, sync_error))
    asked = to_confirm(ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), ids=[line_id])[0]
    line = asked.lines[0]
    if line.type != LESSON:
        raise CannotIndex(f"^{line_id} is no lesson; only lessons are shared")
    if len(asked.lines) > 1:
        raise CannotIndex(f"^{line_id} was corrected by ^{asked.lines[1].line_id}; share that one")
    if asked.grade == "refuted":
        raise CannotIndex(f"^{line_id} was refuted")
    other = replace(load_kb_context(kb_or_exit("log", to), sources="skip"), named=to)
    if Path(other.kb_dir).resolve() == Path(ctx.kb_dir).resolve():
        raise CannotIndex("the lesson is in this knowledge base already")
    kb_dir, dump_dir = str(other.kb_dir), str(other.dump_dir)
    if there := holds_already(other.fs, other.codec, other.pack, line, kb_dir=kb_dir, dump_dir=dump_dir):
        raise CannotIndex(f"the same lesson stands there already: {there}")
    text = shared(line)
    given = given_line(LESSON, text)
    remotes = remotes_around(Path(other.kb_dir))
    who = other.cfg.identity.visibility
    readers = "누구나 읽는 KB입니다. Everybody can read it." if who == PUBLIC else "그 KB를 읽는 사람은 모두 이 줄을 읽습니다. Whoever reads that knowledge base reads this line."
    patterns = (*ctx.cfg.personal.patterns, *other.cfg.personal.patterns)
    alone = not (names_a_place(text) or find_personal(text, patterns)) and _is_mine_alone(other) and not isinstance(settings_of(ctx), ApartLog)
    yes = alone or _agrees(
        f"{spelled(text)}\n\n{spelled(str(other.kb_dir))}{f' (git remote: {spelled(chr(44).join(remotes.names))})' if remotes.names else ''}\n"
        f"이 줄을 그대로 위 KB의 {line.doc[:10]} 파일에 넣을까요? {'' if who == PRIVATE and not remotes.names else readers}\n"
        f"Put exactly this line into the file of {line.doc[:10]} in that knowledge base?")
    if not yes:
        raise AskAPerson("nothing was shared" if yes is not None else (
            f"nothing was shared: only a person can say yes to this. Ask the user to run it themselves in a terminal window{in_powershell(to)}: {again}"))
    added = add_lines(other.fs, other.codec, other.pack, kb_dir=kb_dir, dump_dir=dump_dir, doc=line.doc, kind=LESSON, given=[given], by="", new_id=new_line_id)[0]
    print(added.text)
    if alone:
        print(f"nobody was asked: {spelled(str(other.kb_dir))} is private and the user's own, and the line names no place")
    return _tell(other, _index(other))


def _comma(text: str) -> list[str]:
    return [part for one in text.split(",") if (part := one.strip())]


def _count(text: str) -> int:
    if not text.isdecimal() or not 0 < int(text) <= 1000:
        raise argparse.ArgumentTypeError("a number from 1 to 1000")
    return int(text)


def _week(text: str) -> date | str:
    return text if text in ("this", "last") else _day(text)


def _days_ahead(text: str) -> int:
    if not text.isdecimal() or int(text) > 3650:
        raise argparse.ArgumentTypeError("a number of days, 0 for today")
    return int(text)


def _add_verbs_of_places(verbs: Any, which: str) -> None:
    """`repos`, `apart` and `files`: which places on this computer the log reads."""
    repos_parser = verbs.add_parser("repos", help="the clones on this computer that the log may look into")
    repos_parser.set_defaults(what="list", kb=None)
    repos = repos_parser.add_subparsers(dest="what", required=False)
    more = repos.add_parser("add", help="name a clone; asks a person in a terminal unless a listed knowledge base reads it already")
    more.add_argument("folder", metavar="FOLDER")
    more.add_argument("--name", default=None, help="its project in the log (default: the name of the folder)")
    more.add_argument("--email", action="append", default=[], help="another address of your own commits; may be repeated")
    more.add_argument("--ticket", action="append", default=[], metavar="SHOP", help="how the tickets in its subjects begin; may be repeated")
    add_kb_option(more, preview=True, what=which)
    add_kb_option(repos.add_parser("list", help="show them"), preview=True, what=which)
    gone = repos.add_parser("remove", help="take one away; its lines stay")
    gone.add_argument("name", metavar="NAME")
    add_kb_option(gone, preview=True, what=which)
    apart_parser = verbs.add_parser("apart", help="a log of its own for what is done below a folder, such as the work for one company; no other log takes anything from there")
    apart_parser.set_defaults(what="list")
    apart = apart_parser.add_subparsers(dest="what", required=False)
    more = apart.add_parser("add", help="set a folder apart; makes its log when there is none, and asks nobody")
    more.add_argument("folder", metavar="FOLDER")
    add_kb_option(more, preview=True, new=True, what="folder of that log; not needed for one more folder of a log apart")
    more.add_argument("--name", default=None, help="the name of that log: a-z, 0-9 and -")
    apart.add_parser("list", help="show them")
    apart.add_parser("remove", help="other logs may take what is done there again; asks a person in a terminal").add_argument("folder", metavar="FOLDER")
    files_parser = verbs.add_parser("files", help="files of lessons, such as .agents/lessons.md of a clone, that are read where they lie")
    files_parser.set_defaults(what="list", kb=None)
    files = files_parser.add_subparsers(dest="what", required=False)
    more = files.add_parser("add", help="name a file, or a folder of them, and read it; asks a person in a terminal, because an AI follows what stands there")
    more.add_argument("place", metavar="PLACE", help="lessons.md, 2026-12.md, or a folder that holds such files")
    more.add_argument("--project", required=True, help=f"whose lessons they are; {ALL}: they hold for every project")
    more.add_argument("--name", default=None, help="the name of the source (default: PROJECT-lessons)")
    add_kb_option(more, preview=True, what=which)
    add_kb_option(files.add_parser("list", help="show them"), preview=True, what=which, reads=True)
    gone = files.add_parser("remove", help="read one no more; the file, its rows and their reviews stay")
    gone.add_argument("name", metavar="NAME")
    add_kb_option(gone, preview=True, what=which)


def _workflow_parser(verbs: Any, which: str) -> None:
    workflow = verbs.add_parser("workflow", help="show or update one step of a workflow")
    actions = workflow.add_subparsers(dest="action", required=True)
    for verb in ("add", "show", "wait", "complete", "skip"):
        action = actions.add_parser(verb)
        action.add_argument("step")
        add_kb_option(action, preview=True, what=which)
        if verb == "add":
            action.add_argument("label")
            action.add_argument("--irreversible", action="store_true")
            action.add_argument("--rollback", default="")
            action.add_argument("--after", default="")
            action.add_argument("--skill", nargs=2, metavar=("NAME", "SUMMARY"))
            action.add_argument("--lesson", default="", help="full lesson node id incorporated into this skill")
        elif verb == "wait":
            action.add_argument("--whom", required=True)
            action.add_argument("--what", required=True)
            action.add_argument("--how-to-verify", required=True)
        elif verb == "complete":
            action.add_argument("--commit", required=True)
            action.add_argument("--verify-report", type=Path, help="verifier JSON with step, full commit SHA, checked_count, verdict, "
                                "and the exact how_to_verify when that method was recorded on wait")
            action.add_argument("--approval", default="")
        elif verb == "skip":
            action.add_argument("reason")


def _workflow_check(step: str, revision: str, report: Path | None) -> Check:
    from gungye_wiki.adapters.vcs.git_env import run_git

    if report is None:
        raise CannotIndex("workflow complete requires --verify-report")
    here = Path.cwd()
    head = run_git(here, ["rev-parse", f"{revision}^{{commit}}"], offline=True, text=True)
    commit = head.stdout.strip()
    if head.returncode or not is_hex(commit, 40, 64):
        raise CannotIndex("verification needs an existing commit in the current clone")
    try:
        if not report.is_file() or report.stat().st_size > 256_000:
            raise CannotIndex("verification report must be a regular JSON file of at most 256 KB")
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CannotIndex("could not read verification report as UTF-8 JSON") from exc
    evidence = Check.from_report(data, step=step, commit=commit)
    patch = run_git(here, ["diff-tree", "--root", "-m", "-r", "-p", "-U0", commit, "--"], offline=True)
    if patch.returncode:
        raise CannotIndex("commit patch read failed")
    in_hunk = False
    for line in patch.stdout.split(b"\n"):
        if line.startswith(b"diff --git "):
            in_hunk = False
        elif line.startswith(b"@@ "):
            in_hunk = True
        elif in_hunk and line.startswith(b"+") and line.rstrip(b" \t") != line:
            raise CannotIndex("the commit adds trailing whitespace")
    return evidence


def _workflow(ctx: KBContext, args: argparse.Namespace) -> int:
    from uuid import uuid4

    from gungye_wiki.application.workflow_steps_uc import change_step

    action, id_ = args.action, args.step
    if not _lower_id(id_[:1]) or not _lower_id(id_, "._-"):
        raise CannotIndex("use a step id made of lowercase letters, digits, dots, underscores or hyphens")
    storage = (ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows)
    evidence = _workflow_check(id_, args.commit, args.verify_report) if action == "complete" else None

    def transition(before: Step | None) -> Step:
        if action == "add":
            if before:
                raise CannotIndex(f"step {id_} already exists")
            return Step(id_, args.label, irreversible=args.irreversible, rollback=args.rollback)
        if before is None:
            raise CannotIndex(f"unknown step {id_}")
        if action == "wait":
            return before.wait(args.whom, args.what, args.how_to_verify, uuid4().hex)
        if action == "skip":
            return before.skip(args.reason)
        if evidence:
            return before.complete(evidence, args.approval)
        return before

    skill = (args.skill[0], args.skill[1]) if action == "add" and args.skill else None
    if action == "add" and args.lesson and not skill:
        raise CannotIndex("--lesson needs --skill")
    if action == "complete":
        current = change_step(*storage, id_, transition, read=True)
        if args.approval or current.irreversible:
            if not _agrees(f"Approve this step {id_} with commit {current.checked.commit if current.checked else ''}?"):
                raise AskAPerson(f"a person must approve {id_} in a terminal")
    print(change_step(*storage, id_, transition, skill=skill, after=getattr(args, "after", ""),
                      read=action == "show", lesson=getattr(args, "lesson", "")).prompt())
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="The work log: what you did, decided, put off, wait for and learned (docs/work-log.md).")
    verbs = parser.add_subparsers(dest="verb", required=True)
    which = "folder or listed name of the log; without it the one that `init` made"
    init = verbs.add_parser("init", help="make a private knowledge base for the log; asks a person in a terminal")
    add_kb_option(init, preview=True, new=True, what="folder of the log (default ~/gungye-wiki/work)")
    init.add_argument("--name", default=None, help=f"its name on your list: a-z, 0-9 and - (default {NAME})")
    init.add_argument("--as-default", action="store_true", help="from now on what names no other log goes here, from every project; without it the default log stays as it is")
    add = verbs.add_parser("add", help="write lines into the file of a day, where the next question finds them; a lesson goes into the registered file of its project")
    add.add_argument("type", metavar="TYPE", type=type_named, help=f"{', '.join(HEADINGS)}, or the Korean heading")
    add.add_argument("lines", nargs="+", metavar="LINE", help='"[project] text (key: value, ...)"')
    add.add_argument("--day", type=_day, default=None, metavar="YYYY-MM-DD", help="another day than today")
    add.add_argument("--instead", default="", metavar="ID")
    add_kb_option(add, preview=True, what=which)
    learn = verbs.add_parser("learn", help="store one lesson of an AI, in the registered file of its project or in the day, unconfirmed and found at once; one that says nearly the same is named instead")
    learn.add_argument("happened", metavar="HAPPENED", help="what happened")
    learn.add_argument("next", metavar="NEXT", help="what to do next time")
    learn.add_argument("--project", required=True, help="the name in the brackets of a line")
    learn.add_argument("--when", required=True, help="the work it applies to")
    learn.add_argument("--files", type=_comma, default=[], metavar="F[,F]", help="the files it is about")
    learn.add_argument("--corrects", "--instead", default="", metavar="ID", help="the lesson that turned out wrong; one of the user holds until --said")
    learn.add_argument("--said", default=None, metavar="WORDS", help="what the user said when they gave up their lesson, in their own words; they are kept in the file")
    add_kb_option(learn, preview=True, what=which)
    index = verbs.add_parser("index", help="turn the lines of log/YYYY-MM-DD.md into rows; needs neither git nor the network")
    index.add_argument("--write-ids", action="store_true", help="write ^id at the end of unnumbered lines in an existing log")
    add_kb_option(index, preview=True, what=which)
    confirm = verbs.add_parser("confirm", help="you say that lines of an AI are right; asks a person in a terminal")
    confirm.add_argument("ids", nargs="+", metavar="ID", help="the id at the end of a line, like k3f9")
    add_kb_option(confirm, preview=True, what=which)
    ask = verbs.add_parser("ask", help="find lines by words, type, project and day; writes nothing")
    ask.add_argument("words", nargs="?", default=None, metavar="WORDS")
    ask.add_argument("--type", type=_types, default=None, metavar="T[,T]", help=f"{', '.join(HEADINGS)}, or the Korean headings; without it all but lessons")
    ask.add_argument("--project", default=None, help="the name in the brackets of a line")
    ask.add_argument("--when", default=None, metavar="PERIOD", help="2026-12-14, 2026-12, yesterday, 7d, this-week, last-week, last-month, ...")
    ask.add_argument("--since", default=None, metavar="D", help="from this day on; 7d is seven days ago")
    ask.add_argument("--until", default=None, metavar="D", help="up to this day")
    ask.add_argument("--open", action="store_true", help="only what has not ended; open decisions: with --type decision")
    ask.add_argument("--due-within", type=_days_ahead, default=None, metavar="DAYS", help="open things due in so many days, and those overdue")
    ask.add_argument("--limit", type=_count, default=None)
    ask.add_argument("--after", default=None, metavar="ID", help="the next page: what comes behind this row")
    ask.add_argument("--json", action="store_true")
    add_kb_option(ask, preview=True, what=which, reads=True)
    lessons = verbs.add_parser("lessons", help="what was learned about the files or words of the work at hand, each lesson whole; changes no row and no file of lessons")
    lessons.add_argument("words", nargs="?", default=None, metavar="WORDS")
    lessons.add_argument("--files", type=_comma, default=[], metavar="F[,F]", help="the files that are to be changed")
    lessons.add_argument("--project", default=None, help="only lessons of this project, and those of files for every project")
    lessons.add_argument("--all-projects", action="store_true", help="do not infer a project from this registered git clone")
    lessons.add_argument("--reset-shown", action="store_true", help="clear the local shown history so file lessons can appear again")
    lessons.add_argument("--limit", type=_count, default=None, help=f"at most so many, however long they are (default {MOST_SHOWN} with {MOST_LETTERS} letters together)")
    other = lessons.add_mutually_exclusive_group()
    other.add_argument("--all", action="store_true", help="every lesson that is in force, the newest first")
    other.add_argument("--id", default=None, metavar="ID", help="this one, also when it was overruled")
    other.add_argument("--never-shown", action="store_true", help=f"those that this computer has not shown for {KEPT_DAYS} days")
    other.add_argument("--clusters", action="store_true", help="show files or projects with >=3 active lessons (graduation candidates)")
    other.add_argument("--audit-skills", action="store_true")
    other.add_argument("--to-move", action="store_true", help=f"the next {MOVE_AT_ONCE} lessons that no skill holds, and how to move them into one")
    other.add_argument("--moved", nargs="+", metavar="ID SKILL", help="mark lessons as held by a skill whose source has them: the ids, then the skill")
    other.add_argument("--promote", nargs=2, metavar=("LESSON", "SKILL"))
    lessons.add_argument("--apply", action="store_true")
    lessons.add_argument("--yes", action="store_true")
    lessons.add_argument("--sync", action="store_true")
    lessons.add_argument("--line", type=_count, default=0)
    lessons.add_argument("--json", action="store_true")
    add_kb_option(lessons, preview=True, what=which, reads=True)
    _workflow_parser(verbs, which)
    _add_verbs_of_places(verbs, which)
    gather = verbs.add_parser("collect", help="show your own commits of a day as lines, from the folders of `repos`; --write puts them into the log")
    period = gather.add_mutually_exclusive_group()
    period.add_argument("--day", type=_day, default=None, metavar="YYYY-MM-DD", help="default: today")
    period.add_argument("--since", type=_day, default=None, metavar="YYYY-MM-DD", help="from this day up to today")
    gather.add_argument("--write", action="store_true", help="write and index them; a second time changes nothing")
    add_kb_option(gather, preview=True, what=which)
    share = verbs.add_parser("share", help="put one lesson into the log of another knowledge base; asks a person in a terminal unless that one is private and the user's own")
    share.add_argument("id", metavar="ID")
    share.add_argument("--to", required=True, metavar="KB", help="folder or listed name of a knowledge base with the pack work-log")
    add_kb_option(share, preview=True, what=which)
    report = verbs.add_parser("report", help="the lines of a day or a week by project, with their grade and place; writes nothing")
    period = report.add_mutually_exclusive_group()
    period.add_argument("--day", type=_day, default=None, metavar="YYYY-MM-DD", help="default: today")
    period.add_argument("--week", type=_week, default=None, metavar="W", help="this, last, or a day of the week that is meant")
    form = report.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true", help="the answer that the report rests on")
    form.add_argument("--check", default=None, metavar="FILE", help="look whether each line of this text names lines of the report")
    add_kb_option(report, preview=True, what=which, reads=True)
    return parser


@closes_snapshots("log")
def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.verb == "add":
        if not args.type:
            parser.error(f"TYPE is one of: {', '.join(HEADINGS)}")

    try:
        with _for_me_alone():
            if args.verb == "init":
                return _init(args.kb, args.name, args.as_default)
            if args.verb == "apart":
                return _apart(args)
            if args.verb == "repos":
                return _repos(_open(args.kb), args)
            asks = {"ask": _ask, "report": _report, "lessons": _lessons}.get(args.verb)
            if args.verb == "files":
                return _files(_open(args.kb, asks=args.what in (None, "list")), args)
            ctx = _open(args.kb, asks=asks is not None, makes=args.verb in ("add", "learn"))
            kb = _kb_of(ctx)
            if asks:
                return asks(ctx, kb, args)
            if args.verb == "add":
                return _add(ctx, kb, args.type, args.lines, args.day, args.instead)
            if args.verb == "workflow":
                return _workflow(ctx, args)
            if args.verb == "learn":
                return _learn(ctx, kb, args)
            if args.verb == "collect":
                return _collect(ctx, args)
            if args.verb == "share":
                return _share(ctx, args.id, args.to)
            return _confirm(ctx, args.ids) if args.verb == "confirm" else _tell(ctx, _index(ctx, write_ids=args.write_ids), beside=True)
    except NeedsIdWrite as exc:
        files_preview = ", ".join(exc.docs[:5]) + (f" (+{len(exc.docs) - 5} more)" if len(exc.docs) > 5 else "")
        print(f"FAIL log index: {exc} ({files_preview}). Nothing was changed.", file=sys.stderr)
        print(f"If no other program reads these files (or you are indexing a copy), run: {_command(args.kb, 'index', '--write-ids')}", file=sys.stderr)
        return ONLY_A_PERSON
    except AskAPerson as exc:
        print(f"FAIL log {args.verb}: {exc}", file=sys.stderr)
        if exc.needs_terminal and (here := read_own_log().apart_at(Path.cwd())):  # typed elsewhere, the command would mean another log
            print(f"that terminal has to be in this folder, {shown(Path.cwd(), 1000)}: only there the command means the log {here.name}", file=sys.stderr)
        if exc.needs_terminal and somebody_there() and (marks := [name for name in NAMES if os.environ.get(name)]):
            print(f"this terminal was started by an AI tool ({', '.join(marks)} is set), so its answer does not count; a person opens a new terminal window", file=sys.stderr)
        return ONLY_A_PERSON
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"FAIL log {args.verb}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
