"""Composition root wiring adapters from `kb.toml`."""

from __future__ import annotations

import argparse
import atexit
import functools
import json
import os
import signal
import sqlite3
import sys
import tempfile
import threading
import uuid
from contextlib import contextmanager, suppress
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from gungye_wiki.adapters.activity_log import track_command
from gungye_wiki.adapters.ai_session import session_here
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.cache.kept_facts import KeptFacts
from gungye_wiki.adapters.cache.view_cache import FolderViewCache, program_id
from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec
from gungye_wiki.adapters.fs import LocalFS, is_closed, is_empty, is_here
from gungye_wiki.adapters.kept_store import KeptStore
from gungye_wiki.adapters.lesson_folder import LessonFolder
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.peer_folder import PeerFolders, place_of
from gungye_wiki.adapters.peers import PeersOfThisMachine, read_list
from gungye_wiki.adapters.program import as_commands_for, kind_of, starter
from gungye_wiki.adapters.store.findings_store import FindingsStore
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.store.following import seeded_view
from gungye_wiki.adapters.store.living import NAME as LIVING_DB_NAME, NotLiving
from gungye_wiki.adapters.store.living_codec import LivingCodec, LocalDocumentCodec
from gungye_wiki.adapters.store.one_opening import let_go, one_opening
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of
from gungye_wiki.adapters.system.home_place import expanded  # noqa: E402
from gungye_wiki.adapters.system.names_here import one_name
from gungye_wiki.adapters.vcs.cited_git import CitedGit
from gungye_wiki.adapters.vcs.git_facts import command_scope, forget
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.adapters.vcs.last_fetched import last_fetched
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
from gungye_wiki.adapters.vcs.push_hook import has_a_remote
from gungye_wiki.adapters.vcs.questions import linked_folders, open_questions, refusal
from gungye_wiki.adapters.vcs.state_folder import open_journal_question, refuse_foreign_state, waits
from gungye_wiki.adapters.vcs.trust import Question, may_read, shown, spelled
from gungye_wiki.adapters.vcs.waiting import note_refusal
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter
from gungye_wiki.adapters.seen_kbs import note, places_of  # noqa: E402
from gungye_wiki.adapters.moved_mark import MovedAway, moved_to
from gungye_wiki.adapters.which_kb import ChosenKB, WhichKBError, choose
from gungye_wiki.application.cut_files import files_not_taken, names_read  # noqa: E402
from gungye_wiki.application.fetch_uc import load_fetch_stamp  # noqa: E402
from gungye_wiki.application.once_uc import reading  # noqa: E402
from gungye_wiki.application.snapshot_uc import SnapshotPlan, age_of_read, age_of_unread, folders_away, snapshot_sources
from gungye_wiki.domain.left_out import NOT_TRACKED, NOT_TRACKED_WHY, LeftOut, by_reason, in_short, only_read
from gungye_wiki.application.sources import own_sources, resolve_source, source_place
from gungye_wiki.ports.rows import Row  # noqa: E402
from gungye_wiki.domain import former_names
from gungye_wiki.domain.disclosure import Guard, RESERVED
from gungye_wiki.domain.freshness import RUN_FETCH
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.model import DUMP_FORMATS, OLD_FORMATS, DumpFormatError, KBConfig, DumpState, Source, SourceUnreachableError, UntrustedRepositoryError, Rows, older_format
from gungye_wiki.domain.read_once import Places, Reading  # noqa: E402
from gungye_wiki.domain.not_seen import FOLDER_AWAY, FOLDER_CLOSED, FOLDER_EMPTY, NOT_REACHED
from gungye_wiki.domain.older_readers import NEWER_PACKS, OPTION, READS_FROM, Newer, OlderReaders
from gungye_wiki.domain.pack_merge import merge_packs
from gungye_wiki.domain.pack_schema import NO_PACK, Pack
from gungye_wiki.domain.personal_data import looks_like
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.repository import repository_in
from gungye_wiki.domain.source_state import ended_mark, is_read, said_of_source
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.steps import count, in_step, listening, step, works_on
from gungye_wiki.domain.table_files import path_of
from gungye_wiki.domain.told import one_line
from gungye_wiki.domain.who_wrote import sealed
from scripts._output import plain_output
from gungye_wiki.ports.protocols import Clock, RowChecker

if TYPE_CHECKING:  # a command loads the readers only when it builds them: most commands read no source
    from gungye_wiki.adapters.cache.reading_cache import FolderReadings
    from gungye_wiki.adapters.vcs.dump_history import GitDumpHistory
    from gungye_wiki.application.links_uc import Originals

REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class KBContext:
    kb_dir: Path
    dump_dir: Path
    cfg: KBConfig
    pack_paths: tuple[Path, ...]
    pack: Pack
    fs: LocalFS
    clock: SystemClock
    codec: Any
    store: Any
    named: str | None = None  # `--kb` as it was typed, for the commands that are printed; None: the command found the knowledge base itself
    peers: PeersOfThisMachine | None = None
    folders: PeerFolders = field(default_factory=PeerFolders)  # the other KBs, read once in one command
    snapshotted: frozenset[str] = frozenset()
    notes: tuple[str, ...] = ()
    read: tuple[tuple[str, str, str], ...] = ()  # (source, commit, when it was committed)
    branches: tuple[tuple[str, str], ...] = ()  # (source, the branch that was read)
    untracked: frozenset[str] = frozenset()  # sources whose folder no git keeps

    check_rows: RowChecker = faults_of
    unreached: Mapping[str, str] = field(default_factory=dict)  # source whose origin did not answer -> why

    def _sources(self) -> list[dict[str, Any]]:
        """Those that are read. One that a person took out is not missed."""
        return [raw for raw in own_sources(self._table("source")) if is_read(raw)]

    def _table(self, table: str) -> list[dict[str, Any]]:
        with self.codec.look(str(self.dump_dir), table) as unit:
            return unit.find(table)

    def _closed(self, sources: list[dict[str, Any]]) -> dict[str, str]:
        at_origin = {name for name, _, _ in self.read}
        return {
            str(s["name"]): FOLDER_CLOSED for s in sources
            if s["name"] not in at_origin and s["kind"] != "web" and not str(s["location"]).startswith(("http://", "https://"))
            and is_closed(Path(source_place(s, str(self.kb_dir), self.fs)))}

    def closed(self) -> dict[str, str]:
        """The sources whose folder this user may not open, with the reason. Those read from their origin are none of them."""
        return self._closed(self._sources())

    def _away(self, sources: list[dict[str, Any]], closed: dict[str, str]) -> dict[str, str]:
        names = folders_away(self.fs, sources, str(self.kb_dir), self._table, {name for name, _, _ in self.read})
        places = {str(s["name"]): source_place(s, str(self.kb_dir), self.fs) for s in sources if s["name"] in names}
        return {name: place for name, place in places.items() if name not in closed and (not is_here(Path(place)) or is_empty(Path(place)))}

    def away(self) -> dict[str, str]:
        """The sources whose folder is not here -> its place. One that is here and may only be entered is read by the names of its files."""
        sources = self._sources()
        return self._away(sources, self._closed(sources))

    def unseen(self) -> dict[str, str]:
        """Each source that nobody can look at now, with the reason."""
        sources = self._sources()
        closed = self._closed(sources)
        away = {name: FOLDER_EMPTY if is_empty(Path(place)) else FOLDER_AWAY for name, place in self._away(sources, closed).items()}
        return {**closed, **away, **{name: NOT_REACHED for name in self.unreached if name in away}}

    def not_checked(self, name: str, reason: str, place: str = "") -> str:
        """The line about a source that nobody could look at; `place` is where its folder should be."""
        with self.codec.look(str(self.dump_dir), "evidence", "chunk") as unit:
            rows, passages = (sum(row["source"] == name for row in unit.find(table)) for table in ("evidence", "chunk"))
        place = "" if name in self.unreached else place  # its folder may well be here
        advice = f". Bring the folder back to {one_line(place)}, or give its new place with scripts/add_source.py --move" if place else ""
        if reason == FOLDER_EMPTY:
            kb = str(self.kb_dir)
            advice += (f". If its files were deleted for good, this shows what would go{in_powershell(name, kb)}: "
                       f"uv run scripts/clear_old_text.py --source {quoted(name)} --source-is-empty --kb {quoted(kb)}")
        return f"source {one_line(name)!r} was not checked: {reason}. Not compared with the original: {rows} piece(s) of evidence, {passages} passage(s){advice}"

    @staticmethod
    def _from(source: Mapping[str, Any]) -> str:
        """Where a source can be fetched, when its row keeps that."""
        place = repository_in(source)
        return f", from {place['address']}" if place else ""

    def ended_marks(self) -> tuple[tuple[str, str], ...]:
        """(source, what is said of each of its rows) for the sources whose service has ended or that git does not keep."""
        sources = self._sources()
        marks = ((str(s["name"]), (ended_mark(json.loads(str(s.get("settings_json") or "{}"))), NOT_TRACKED if s["name"] in self.untracked else "")) for s in sources)
        return tuple((name, ", ".join(filter(None, said))) for name, said in marks if any(said))

    def age(self) -> tuple[str, str]:
        """Which state of each source this command read and how old that is; and the sources that cannot be read, with the time of the last read."""
        sources = self._sources()
        now = self.clock.now()
        stamp = load_fetch_stamp(self.fs, str(self.kb_dir), now)
        closed = self._closed(sources)
        away = self._away(sources, closed)
        nowhere = {*closed, *away}
        # As the KB writes the place: an answer goes on to others, and a path of this computer says nothing there.
        places = {
            str(s["name"]): f"{s['location']}, seen from the folder of the knowledge base{self._from(s)}" for s in sources
            if s["name"] in away and s["name"] not in self.unreached and not is_here(Path(away[str(s["name"])]))
        }
        unread = [str(s["name"]) for s in sources if s["name"] in nowhere]
        branches = dict(self.branches)
        notes = {str(s["name"]): said_of_source(branches.get(str(s["name"]), ""), json.loads(str(s.get("settings_json") or "{}"))) for s in sources}
        return age_of_read(self.read, stamp, [str(s["name"]) for s in sources], now, unread, notes), age_of_unread(unread, stamp, now, closed, places)


_SNAPSHOTTERS: list[GitWorktreeSnapshotter] = []


def _warn(message: str) -> None:
    print(f"WARN {message}", file=sys.stderr)


def _pinned_commit(repo_root: str) -> str | None:
    return next((c for s in _SNAPSHOTTERS if (c := s.pinned_commit(repo_root))), None)


def _pinned_branch(repo_root: str) -> str | None:
    return next((b for s in _SNAPSHOTTERS if (b := s.pinned_branch(repo_root))), None)


def _is_kb_repo(repo_root: str) -> bool:
    return any(s.is_kb_repo(repo_root) for s in _SNAPSHOTTERS)


def _say_left_out(left: Mapping[str, LeftOut], untracked: Collection[str], at_length: bool) -> None:
    """`at_length`: by reason and what to do, and the folders without git, as update and add_source say it."""
    lines = by_reason(left) if at_length else in_short(left)
    lines += [f"source {name!r}: {NOT_TRACKED_WHY}" for name in sorted(untracked)] if at_length else []
    for line in lines:
        _warn(one_line(mask_values(line)))


def _of_files_read(left: Mapping[str, LeftOut], pack: Pack, kb_dir: Path, codec: Any) -> Mapping[str, LeftOut]:
    """`left` without the files that their source would not read either."""
    return only_read(left, names_read(pack, _sources_in(kb_dir, codec.look))) if left else left


def say_what_is_left_out(name: str, kb_dir: Path, folder: Path, branch: str | None, takes: Mapping[str, Callable[[str], bool]]) -> None:
    snapshotter = GitWorktreeSnapshotter(_warn)  # `look` makes no copy, so there is nothing to remove
    try:
        snapshotter.look(name, str(folder), branch, kb_dir=str(kb_dir))
    except SourceUnreachableError as exc:
        _warn(one_line(str(exc)))
    _say_left_out(only_read(snapshotter.left_out(), takes), snapshotter.untracked(), True)


def read_at_origin(name: str, folder: str, branch: str | None) -> tuple[str, str]:
    """(folder to read, commit): the pushed state of a source with an origin, else the folder.

    The temporary worktree is removed by `closes_snapshots`. Exits 4 when origin fails.
    """
    snapshotter = GitWorktreeSnapshotter(_warn)
    _SNAPSHOTTERS.append(snapshotter)
    path = snapshotter.snapshot(name, folder, branch, kb_dir="", require_path=True)
    if path is None:
        return folder, ""
    head = GitVersionControl().head(Source(name, "code", path))
    return path, head


def make_history() -> GitVersionControl:
    return GitVersionControl()


def make_records(dump_dir: Path) -> GitDumpHistory:
    """The git history of the KB itself."""
    from gungye_wiki.adapters.vcs.dump_history import GitDumpHistory

    return GitDumpHistory(dump_dir)


@in_step("clean")
def close_snapshots() -> None:
    while _SNAPSHOTTERS:
        _SNAPSHOTTERS.pop().close()


atexit.register(close_snapshots)


GIVES_NONE_NOW = 5  # the exit code of ingest.py and update.py when a source that gave text gives none any more


ROOT = Path(__file__).resolve().parents[1]


def with_fetch_line(error: str, kb_dir: Path) -> str:
    """The error, and where reading the originals helps the whole line that does it."""
    if not error.endswith(RUN_FETCH):
        return error
    program = f"{starter(ROOT)} fetch" if kind_of(ROOT) == "plugin" else "uv run scripts/fetch.py"
    return f"{error.removesuffix(RUN_FETCH)}run: {program} --kb {quoted(str(kb_dir))}"


def report_refused(refused: Iterable[Any]) -> int:
    """Print every refused item on stdout; the exit code is 1 when there is any."""
    code = 0
    for entry in refused:
        print(one_line(entry.format()))
        code = 1
    return code


MOST_PERSONAL_LINES = 20


def tell_personal(found: list[tuple[str, str, int, str]]) -> None:
    """Name on stderr what was not stored for its personal data, and how to allow a document. No value is said.

    `found`: (source, document, line, kind).
    """
    if not found:
        return
    for source, document, line, kind in found[:MOST_PERSONAL_LINES]:
        print(f"FAIL ingest source {source!r}: {one_line(document)} line {line}: {looks_like(kind)}. Not stored.", file=sys.stderr)
    if more := len(found[MOST_PERSONAL_LINES:]):
        print(f"FAIL ingest {more} more lines of personal data are not shown; their documents are not stored either", file=sys.stderr)
    source, document = (json.dumps(said, ensure_ascii=False) for said in found[0][:2])  # a text of TOML too
    print("To store a document all the same, write in kb.toml why it may hold this:\n"
          f'[[personal_data.allowed]]\nsource = {source}\ndocument = {document}\nreason = "<why>"', file=sys.stderr)


def _is_recorded(argv: Any) -> bool:
    given = argv if isinstance(argv, list) else sys.argv[1:]
    return (os.environ.get("GUNGYE_WIKI_DEBUG", "") not in ("", "0") or "--debug" in given) and not listening()


NOT_TRUSTED, SOURCE_NOT_READ = "not_trusted", "source_not_read"


def exit_4(reason: str) -> int:
    """Exit code 4 has two causes that ask for different things. A script tells them apart by this line, whose words stay the same:
    `not_trusted` waits for a person and scripts/trust.py, `source_not_read` for a folder, a disk or a server."""
    print(f"exit 4: {reason}", file=sys.stderr)
    return 4


def named_row(
    ctx: KBContext, given: str, writes: tuple[str, Sequence[str] | None] | None = None, *, key: bool = False, rows: Rows | None = None,
) -> str | None:
    """What `given` is called today: the id of a node, or with `key` the key of a row. Says so when `given` is a former name.

    None: it can mean more than one row, which are listed. `writes`: the script and arguments of a command that writes; it is
    told None too when a former name of one row is the name of another today, and gets the command for each."""
    find = former_names.find_in_key if key else former_names.find
    try:
        if rows is None:
            with ctx.codec.look(str(ctx.dump_dir)) as unit:
                found = find(unit.everything(), given)
        else:
            found = find(rows, given)
    except ValueError:  # no row key, or files that cannot be read: the command says so itself
        return given
    if not found.ids:
        return given
    now = found.ids[0]
    if len(found.ids) == 1 and not (found.also and writes):
        if found.former:
            others = f"; others are called {given} today: {', '.join(found.also)}" if found.also else ""
            print(mask_values(f"{given} is called {now} now{others}"), file=sys.stderr)
        return now
    print(mask_values(f"{given} can mean more than one row" + (", nothing is written:" if writes else ":")), file=sys.stderr)
    for one in (*found.ids, *found.also):
        print(mask_values(f"  {one}"), file=sys.stderr)
        if writes:
            script, argv = writes
            words = [one if w == given else w.removesuffix(given) + one if w.endswith(f"={given}") else w
                     for w in (sys.argv[1:] if argv is None else argv)]
            print(mask_values(f"    uv run scripts/{script} {' '.join(map(quoted, words))}"), file=sys.stderr)
    return None


def named_rows(ctx: KBContext, given: Sequence[str], writes: tuple[str, Sequence[str] | None]) -> list[str] | None:
    """`named_row` for the row keys of a command that writes. A deleted key is meant as it is written. None: one is not clear."""
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows, deleted = unit.everything(), unit.deletions().keys()
        found = [k if k in deleted else named_row(ctx, k, writes, key=True, rows=rows) for k in given]
    return None if None in found else [k for k in found if k is not None]


def closes_snapshots(command: str) -> Callable[[Callable[..., int]], Callable[..., int]]:
    """CLI boundary: exit 4 when a source cannot be fetched, and always remove snapshots. The log of a fault begins here."""

    def decorate(main: Callable[..., int]) -> Callable[..., int]:
        @functools.wraps(main)
        def run(*args: Any, **kwargs: Any) -> int:
            previous = None
            if threading.current_thread() is threading.main_thread():
                previous = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
            with command_scope():  # also while the snapshots are removed: git starts once more in each repository
                try:
                    raw_argv = args[0] if args else kwargs.get("argv")
                    tracked_argv = list(raw_argv) if isinstance(raw_argv, (list, tuple)) else sys.argv[1:]
                    with track_command(command, tracked_argv) as outcome, one_opening(), plain_output(refusals=False):  # said below, with the name of the command
                        code = main(*args, **kwargs)
                        outcome.ok = code == 0
                        return code
                except SourceUnreachableError as exc:
                    note_refusal(exc)
                    print(f"FAIL {command} {exc}", file=sys.stderr)
                    return exit_4(NOT_TRUSTED if isinstance(exc, UntrustedRepositoryError) else SOURCE_NOT_READ)
                except DumpFormatError as exc:
                    print(f"FAIL {command} {exc}", file=sys.stderr)
                    return 1
                finally:
                    close_snapshots()
                    if previous is not None:
                        signal.signal(signal.SIGTERM, previous)

        @functools.wraps(main)
        def start(*args: Any, **kwargs: Any) -> int:
            if not _is_recorded(args[0] if args else kwargs.get("argv")):
                return run(*args, **kwargs)
            from gungye_wiki.adapters.debug_log import recording  # no command pays for it when nothing is recorded

            with recording(command) as kept:
                kept.code = code = run(*args, **kwargs)
            return code

        return start

    return decorate


class _EachKB(argparse.Action):
    """`kbs` holds every `--kb` of the call as written; with one of them `kb` is what it always is."""

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace, values: Any, option_string: str | None = None) -> None:
        namespace.kbs = [*getattr(namespace, "kbs", ()), values]
        namespace.kb = values


_told_readers_updated = False  # the call said that every reader of a shared wiki is updated


class _ReadersUpdated(argparse.Action):
    def __init__(self, option_strings: Sequence[str], dest: str, **options: Any) -> None:
        super().__init__(option_strings, dest, nargs=0, default=False, **options)

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace, values: Any, option_string: str | None = None) -> None:
        global _told_readers_updated
        _told_readers_updated = True
        setattr(namespace, self.dest, True)


class _NotGiven(str):
    """What argparse hands over when `--kb` does not stand in the call; whoever writes `--kb kb` means something."""


@in_step("choose")
def resolve_kb(arg: str | None, may_default: bool = False, reads: bool = True) -> ChosenKB:
    """The one place that says which KB a command means: a folder, a listed name, or for a question the default. Where that is a folder
    which the wiki was moved out of, a command that only `reads` goes on after a word about it, and every other one ends: MovedAway."""
    chosen = choose(arg, may_default)
    note(Path(chosen))
    if chosen.note:
        _warn(chosen.note)
    if said := _moved(Path(chosen), reads):
        if not reads:
            raise MovedAway(said)
        _warn(said)
    return chosen


def _moved(kb_dir: Path, reads: bool) -> str:
    """What is said of a folder that the wiki was moved out of, "" of any other."""
    kb_dir = kb_dir.resolve()
    new = moved_to(kb_dir)
    if new is None:
        return ""
    try:
        refuse_foreign_state(kb_dir)
    except ValueError:  # the mark came through git: it counts for nothing, and the command that opens this folder says what to do
        return ""
    is_there = (new / "kb.toml").is_file()
    there = f"use it there{in_powershell(str(new))}: --kb {quoted(str(new))}" if is_there else "no knowledge base is there now"
    listed = [kb.name for kb in read_list() if Path(kb.path).resolve() == kb_dir] if is_there else []
    point = f". Your list still names the old folder ({', '.join(listed)}){in_powershell(str(new))}: uv run scripts/peers.py add {quoted(str(new))}" if listed else ""
    back = f". To use the old folder again{in_powershell(str(kb_dir))}: uv run scripts/move_wiki.py --kb {quoted(str(kb_dir))} --use-again"
    what = "What this command reads is the old folder" if reads else "This is the old folder, and nothing was changed"
    return as_commands_for(ROOT, f"this wiki was moved to {shown(new, 400)}. {what}; {there}{point}{back}")


def kb_or_exit(command: str, arg: str | None, may_default: bool = False, reads: bool = False) -> ChosenKB:
    try:
        return resolve_kb(arg, may_default, reads or may_default)
    except MovedAway as exc:
        print(f"FAIL {command} {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except WhichKBError as exc:
        print(f"FAIL {command} {exc}", file=sys.stderr)
        raise SystemExit(2) from None


def add_kb_option(
    parser: argparse.ArgumentParser, *, may_default: bool = False, required: bool = True, preview: bool = False, new: bool = False,
    what: str = "KB folder, or a name on your list", several: bool = False, reads: bool = False, defer: bool = False,
) -> None:
    """Every script takes `--kb` from here; tests/test_which_kb.py holds that.

    `may_default`: only for commands that answer and write nothing. Not every use of a command needs a KB:
    with `required=False` it gets the plain text "kb" when none is named, with `preview` None.
    `new`: the command makes the folder, so what is written is no name.
    `several`: it may stand more than once; the command gets the texts as written in `kbs` and resolves them itself.
    `defer`: require an explicit choice and resolve it after the command's preliminary checks.
    `reads`: a use that puts nothing into the folder of the KB but rows, if anything: it goes on where the wiki was moved out of that
    folder, and the lock of the rows refuses them.
    """

    command = Path(sys._getframe(1).f_code.co_filename).stem  # the script that asks for it

    def folder(written: str) -> str:
        if defer:
            return written
        if isinstance(written, _NotGiven):
            return kb_or_exit(command, None, may_default, reads) if required and not new else str(written)
        return expanded(written) if new else written if several else kb_or_exit(command, written, may_default, reads)

    folder.may_default = may_default  # type: ignore[attr-defined]
    global _told_readers_updated
    _told_readers_updated = False  # this call has not said it yet
    if not may_default:  # those write nothing, so there is nothing to stop
        parser.add_argument(OPTION, action=_ReadersUpdated,
                            help=f"write to a shared wiki what versions before {READS_FROM} cannot read; say it when every reader is updated")
    parser.add_argument("--debug", action="store_true", help="write down where the time goes, on this computer only; show_times.py shows it")
    parser.add_argument("--kb", type=folder, required=defer, default=None if preview else _NotGiven("kb"), help=what, metavar="KB",
                        action=_EachKB if several else "store")


def make_codec(
    name: str, guard: Guard | None = None, clock: Clock | None = None, first: RowsFirst | None = None, session: str = "",
    older: OlderReaders | None = None,
) -> Any:
    """With `first` the rows are found and changed in the living database. Without it the files are only moved, or looked at for their form.
    `session`: the AI session that writes, as `who_wrote.sealed` gives it."""
    if name in DUMP_FORMATS:
        files = SqlDumpCodec(name, guard, clock, first, session=session, older=older)
        if first is None:
            return files
        living = LocalDocumentCodec if first.restore_documents is not None else LivingCodec
        return living(files, first, clock or SystemClock())
    if name in OLD_FORMATS:
        raise ValueError(older_format(name))
    raise ValueError(f"unknown codec adapter: {name!r} (supported: {', '.join(map(repr, DUMP_FORMATS))})")


def make_store(name: str, kb_dir: Path) -> Any:
    if name == "sqlite":
        return SqliteStore(str(kb_dir / "kb.db"))
    raise ValueError(f"unknown store adapter: {name!r} (supported: 'sqlite')")


def codec_apart(ctx: KBContext) -> Any:
    """The codec of this wiki for files that are looked at by themselves: its database lies in memory, so nothing of before is in it."""
    return make_codec(ctx.cfg.codec, None, ctx.clock, RowsFirst(lambda: None, ctx.pack))


def _unreached_place() -> str:
    return str(Path(tempfile.gettempdir()).resolve() / f"kag-not-reached-{uuid.uuid4().hex}")


@contextmanager
def _open_document_snapshotter(*, offline: bool) -> Iterator[GitWorktreeSnapshotter]:
    snapshotter = GitWorktreeSnapshotter(_warn, offline=offline or _offline_snapshot())
    _SNAPSHOTTERS.append(snapshotter)
    try:
        yield snapshotter
    finally:
        _SNAPSHOTTERS.remove(snapshotter)
        snapshotter.close()


def make_first(cfg: KBConfig, kb_dir: Path, pack: Pack, *, offline: bool = False) -> RowsFirst | None:
    """Where the rows are held while commands work with them, and the rules of a write."""
    if cfg.store != "sqlite":
        return None
    folder = (lambda: None) if cfg.cache == "null" else FolderViewCache(default_cache_dir() / "views", kb_dir, kb_dir).rows_folder
    if cfg.store_doc_passages:
        return RowsFirst(folder, pack)
    from gungye_wiki.adapters.codec.document_cache import DocumentCache
    from gungye_wiki.adapters.program import version_in
    from gungye_wiki.application.restore_docs_uc import restore_local_documents

    def refused(choices: list[Row]) -> None:
        if questions := open_questions(kb_dir, _local_sources(kb_dir, choices)):
            raise _refused(kb_dir, questions)

    restore = functools.partial(
        restore_local_documents, kb_dir=str(kb_dir), pack=pack,
        make_fs=lambda redirects: LocalFS(REPO_ROOT, redirects),
        open_snapshotter=functools.partial(_open_document_snapshotter, offline=offline),
        make_vcs=lambda: make_vcs_by_kind(kb_dir),
        make_adapters=lambda: make_evidence_adapters(kb_dir), nowhere=_unreached_place, warn=_warn, refused=refused,
    )
    cache = folder()
    policy = f"{version_in(REPO_ROOT)}:{pack.raw_fingerprint}:{(kb_dir / 'kb.toml').read_text(encoding='utf-8')}"
    documents = DocumentCache(cache / "documents", policy, _pinned_commit) if cache else None
    return RowsFirst(folder, pack, document_cache=documents, restore_documents=restore)


def make_kept_store(cfg: KBConfig, kb_dir: Path, codec: Any) -> Any:
    """`kb.db`. A KB that sets `cache = "null"` keeps nothing on the machine: its file is made anew by every build."""
    if cfg.store != "sqlite":
        return make_store(cfg.store, kb_dir)

    def missing() -> set[str]:
        with codec.look(str(kb_dir / "dumps"), "chunk") as look:
            return {str(row["chunk_id"]) for row in look.missing_texts()}

    folder = (lambda: None) if cfg.cache == "null" else FolderViewCache(default_cache_dir() / "views", kb_dir, kb_dir).rows_folder
    return KeptStore(str(kb_dir / "kb.db"), folder, missing)


def drawn_again_now(ctx: KBContext) -> list[str]:
    """Drawn rows that look like deleted ones whose file is gone (`drawn_again_uc`)."""
    from gungye_wiki.application.drawn_again_uc import drawn_again, files_now

    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        state = DumpState(unit.everything(), unit.mark(), [], deletions=unit.deletions())
        sources = {str(s["name"]): resolve_source(s, str(ctx.kb_dir), ctx.fs) for s in own_sources(state.rows.table("source"))}
        return drawn_again(state, files_now(sources, make_vcs_by_kind()["code"]))


def make_view(cfg: KBConfig, kb_dir: Path, work: Path) -> tuple[Callable[[str], Any], FolderViewCache | None, FindingsStore]:
    """Stores for a checked view inside `work`, the place where the last one is kept, and the file for what its check finds.

    A KB that sets `cache = "null"` keeps nothing on the machine, so not this either.
    """

    def stores(part: str) -> Any:
        (work / part).mkdir(exist_ok=True)
        return make_store(cfg.store, work / part)

    findings = FindingsStore(str(work / "notes" / "findings.db"))  # below `work`: kept with the view
    if cfg.cache == "null":
        return stores, None, findings
    cache = FolderViewCache(default_cache_dir() / "views", kb_dir, work)
    return seeded_view(cache.rows_folder, work) if cfg.store == "sqlite" else stores, cache, findings


def make_readings(cfg: KBConfig, kb_dir: Path) -> FolderReadings | None:
    """What the readers of the map found last time; a KB with `cache = "null"` keeps nothing."""
    from gungye_wiki.adapters.cache.reading_cache import FolderReadings

    return None if cfg.cache == "null" else FolderReadings(default_cache_dir() / "readings", Path(kb_dir))


def program_version() -> str:
    """Changes with this program and its Python: another version may read sources differently."""
    return program_id()


def cache_or_none(name: str) -> Any:
    """The cache of excerpts; a question is answered without one too."""
    try:
        if name == "sqlite-cache":
            from gungye_wiki.adapters.cache.lazy_cache import LazySourceCache

            def open_or_null() -> Any:
                try:
                    return make_cache(name)
                except Exception:  # noqa: BLE001
                    from gungye_wiki.adapters.cache.null_cache import NullCache

                    return NullCache()

            return LazySourceCache(open_or_null)
        return make_cache(name)
    except Exception:  # noqa: BLE001
        return None


def make_cache(name: str, cap_bytes: int | None = None) -> Any:
    if name == "null":
        from gungye_wiki.adapters.cache.null_cache import NullCache

        return NullCache()
    if name == "sqlite-cache":
        from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache
        from gungye_wiki.domain.cache_policy import DEFAULT_CACHE_CAP_BYTES

        return SqliteSourceCache(
            cap_bytes=cap_bytes if cap_bytes is not None else DEFAULT_CACHE_CAP_BYTES
        )
    raise ValueError(f"unknown cache adapter: {name!r}")


def make_grouper(name: str) -> Any:
    if name == "none":
        from gungye_wiki.adapters.grouper.none import NoGrouper

        return NoGrouper()
    if name == "by-table":
        from gungye_wiki.adapters.grouper.by_table import ByTable

        return ByTable()
    if name == "by-calls":
        from gungye_wiki.adapters.grouper.by_calls import ByCalls

        return ByCalls()
    raise ValueError(f"unknown grouper adapter: {name!r} (supported: 'none', 'by-table', 'by-calls'; see docs/grouper.md)")


def unread_types_note(ctx: KBContext, row: Mapping[str, Any], told: Collection[str] = ()) -> str:
    """One line for a source that has files no rule takes; "" when it has none or cannot be listed. `told`: endings that need no word here."""
    try:
        src = resolve_source(dict(row), str(ctx.kb_dir), ctx.fs)
        vcs = make_vcs_by_kind()[ctx.pack.adapter_of(str(row["kind"]))]
        unread, mapped = files_not_taken(ctx.pack, vcs, src, str(row["kind"]), told)
    except (Exception, SourceUnreachableError):  # noqa: BLE001 - a note only: what is wrong is said by who reads the source
        return ""
    said = [f"not read, no rule takes files of these types: {unread}"] if unread else []
    if mapped:
        said.append(f"read for the map alone (calls, routes, tables), a question does not find other words in them: {mapped}")
    return f"note {row['name']}: {'; '.join(said)}" if said else ""


def source_reading(
    ctx: KBContext, row: Mapping[str, Any], *, files: bool = True, kb_dir: Path | None = None, named: bool = False,
) -> Reading | None:
    """What a source reads, for telling whether something stands twice. `files` false: only where it is. The files of a folder
    are listed only when this computer may read it, or the user names it in this call (`named`)."""
    def where(location: str) -> tuple[Places, bool, Callable[[str], str]]:
        return places_of(Path(location)), Path(location).is_file(), one_name

    try:
        may = files and (named or may_read(kb_dir or ctx.kb_dir, Path(ctx.fs.place_here(str(kb_dir or ctx.kb_dir), str(row["location"])))))
        vcs = make_vcs_by_kind() if may else {}
        return reading(row, ctx.pack, ctx.fs, str(kb_dir or ctx.kb_dir), vcs, where)
    except (ValueError, KeyError, OSError):  # a row that cannot be resolved is named by check
        return None


def other_wikis(kb_dir: Path) -> list[tuple[str, Path]]:
    """(name, folder) of the other wikis of the user's own list that are on this computer."""
    try:
        listed = read_list()
    except ValueError:
        return []
    here = Path(kb_dir).resolve()
    return [(one.name, Path(one.path)) for one in listed if (Path(one.path) / "dumps").is_dir() and Path(one.path).resolve() != here]


def _offline_snapshot() -> bool:
    """Source readers created during loading follow the current snapshot's transport policy."""
    return bool(_SNAPSHOTTERS and _SNAPSHOTTERS[-1].offline)


def make_vcs_by_kind(kb_dir: Path | None = None, *, offline: bool = False) -> dict[str, Any]:
    """`kb_dir`: who reads; without it no file of lessons is opened."""
    git_vcs = CitedGit(_pinned_commit, _is_kb_repo, _pinned_branch, offline=offline or _offline_snapshot())
    none_vcs = NoneVersionControl()
    return {
        "code": git_vcs,
        "doc": none_vcs,
        "doc_lines": none_vcs,
        LESSONS: LessonFolder(kb_dir),
        "law": none_vcs,
        "paper": none_vcs,
        "web": none_vcs,
        "design": none_vcs,
        "media": none_vcs,
        "none": none_vcs,
    }


def originals_of(folders: PeerFolders, *, offline: bool = False) -> Callable[[str], Originals | str]:
    """Opens the sources of another KB as they lie here. Only of one the user trusts, and nothing is fetched for it."""
    from gungye_wiki.application.links_uc import Originals

    def opened(kb_id: str) -> Originals | str:
        entry = place_of(kb_id)
        if isinstance(entry, str):
            return entry
        if not entry.trust:
            return "you have not said that you trust that knowledge base (peers.py add <folder> --trust)"
        kb_dir, fs = Path(entry.path).resolve(), LocalFS(REPO_ROOT)
        try:
            sources = own_sources(map(dict, folders.read(kb_id).sources.values()))
            pack_paths = resolve_packs(fs.read_kb_config(str(kb_dir)), kb_dir)
            places = [(s, Path(fs.resolve_path(str(kb_dir), str(s["location"])))) for s in sources
                      if s["kind"] != LESSONS and not str(s["location"]).startswith(("http://", "https://"))]
            packs = [place for place in pack_paths if not place.is_relative_to(REPO_ROOT)]
            if linked_folders(kb_dir) or open_questions(kb_dir, [place for _, place in places], packs):
                return "it names places or settings that you have not accepted on this machine"
            pack = open_packs(TomlPackLoader(), pack_paths)
            vcs, closed = last_fetched(kb_dir, [
                (str(s["name"]), place, s["main_branch"], (spec := pack.evidence_kinds.get(str(s["kind"]))) is not None and spec.adapter == "code")
                for s, place in places
            ])
        except Exception:  # noqa: BLE001  # the words of the error may hold a path of this machine
            return "its settings, its pack or its sources could not be opened here"
        return Originals(fs, pack, make_evidence_adapters(kb_dir, vcs, offline=offline), str(kb_dir), closed)

    return opened


def make_evidence_adapters(
    kb_dir: Path | None = None, vcs: GitVersionControl | None = None, servers: Any = None, *, offline: bool = False,
) -> dict[str, Any]:
    """`servers`: the language servers that confirm where the pieces of code begin; for a command that cuts and stores them."""
    from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
    from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter, DocLinesAdapter
    from gungye_wiki.adapters.evidence.folder_first import folder_first
    from gungye_wiki.adapters.evidence.kb_adapter import KbItemEvidence
    from gungye_wiki.adapters.evidence.lesson_adapter import LessonsAdapter
    from gungye_wiki.adapters.lsp.definitions import ServerDefinitions

    offline = offline or _offline_snapshot()
    if vcs is None:
        vcs = GitVersionControl(_pinned_commit, _is_kb_repo, _pinned_branch, offline=offline)
    elif offline:
        vcs = vcs.offline_reader()
    adapters: dict[str, Any] = {
        "kb": KbItemEvidence(PeerFolders()),
        "code": CodeEvidenceAdapter(vcs, ServerDefinitions(servers) if servers is not None else None),
        "doc": DocEvidenceAdapter(vcs=GitVersionControl(offline=True) if offline else None),
        "doc_lines": DocLinesAdapter(vcs=GitVersionControl(offline=True) if offline else None),
        LESSONS: LessonsAdapter(LessonFolder(kb_dir)),
    }
    try:
        from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter

        adapters["law"] = LawEvidenceAdapter()
    except ImportError:
        pass
    try:
        from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter

        adapters["paper"] = PaperEvidenceAdapter()
    except ImportError:
        pass
    try:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter

        snap_dir = str(kb_dir / "snapshots") if kb_dir else None
        adapters["web"] = WebEvidenceAdapter(snap_dir)
    except ImportError:
        pass
    try:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter

        config = kb_dir / "kb.toml" if kb_dir else None
        dated = bool(config and config.is_file())
        adapters["design"] = DesignEvidenceAdapter(service_dates=dated)
    except ImportError:
        pass
    try:
        from gungye_wiki.adapters.evidence.media_adapter import media_evidence_adapter

        adapters["media"] = media_evidence_adapter()
    except ImportError:
        pass
    return {kind: folder_first(adapter) for kind, adapter in adapters.items()}


def make_code_analyzers(pack: Pack) -> dict[str, Any]:
    """`python` for *.py, `rules` for everything else. Used by extraction and by the id migration."""
    from gungye_wiki.adapters.analyzer.python_ast import PythonAstAnalyzer
    from gungye_wiki.adapters.analyzer.regex_rules import RegexRulesAnalyzer

    git_vcs = GitVersionControl(_pinned_commit, _is_kb_repo, _pinned_branch)
    return {
        "python": PythonAstAnalyzer(git_vcs),
        "rules": RegexRulesAnalyzer(git_vcs, pack.extractors),
    }


def make_definition_reader() -> Any:
    """What the map would define, for hand-written rows about code `extract.py` does not read."""
    from gungye_wiki.adapters.analyzer.map_definitions import MapDefinitions

    return MapDefinitions(GitVersionControl(_pinned_commit, _is_kb_repo, _pinned_branch))


def make_projections() -> list[Any]:
    from gungye_wiki.adapters.projection.agy_proj import AgyProjection
    from gungye_wiki.adapters.projection.claude_proj import ClaudeProjection
    from gungye_wiki.adapters.projection.codex_proj import CodexProjection
    from gungye_wiki.adapters.projection.gemini_proj import GeminiProjection
    from gungye_wiki.adapters.projection.plugin_proj import PluginProjection

    return [
        ClaudeProjection(),
        CodexProjection(),
        AgyProjection(),
        GeminiProjection(),
        PluginProjection(),
    ]


def make_asset_cache() -> Any:
    from gungye_wiki.adapters.cache.image_cache import DesignImageCache

    return DesignImageCache()


def make_connector(kind: str) -> Any:
    cache = make_asset_cache()
    if kind == "figma":
        from gungye_wiki.adapters.connectors.figma import FigmaConnector

        return FigmaConnector(image_cache=cache)
    if kind == "confluence":
        from gungye_wiki.adapters.connectors.confluence import ConfluenceConnector

        return ConfluenceConnector(image_cache=cache)
    if kind == "jira":
        from gungye_wiki.adapters.connectors.jira import JiraConnector

        return JiraConnector(image_cache=cache)
    if kind == "github":
        from gungye_wiki.adapters.connectors.github import GitHubConnector

        return GitHubConnector(image_cache=cache)
    if kind == "amplitude":
        from gungye_wiki.adapters.connectors.amplitude import AmplitudeConnector

        return AmplitudeConnector()
    if kind == "braze":
        from gungye_wiki.adapters.connectors.braze import BrazeConnector

        return BrazeConnector()
    raise ValueError(f"unsupported connector: {kind!r}")


def make_sign_in() -> Any:
    from gungye_wiki.adapters.connectors.atlassian_sign_in import AtlassianSignIn
    from gungye_wiki.adapters.key_store import key_store
    from gungye_wiki.adapters.vcs.trust import settings_dir

    return AtlassianSignIn(key_store, settings_dir())


def make_atlassian(sign_in: Any) -> Any:
    from gungye_wiki.adapters.connectors.atlassian_mcp import AtlassianMcp

    return AtlassianMcp(sign_in.access)


def resolve_pack_path(pack_ref: str, kb_dir: Path | None = None) -> Path:
    """The folder that is meant: as seen from the program, from the KB, from the folder around it, or from here."""
    tops = (REPO_ROOT, *((kb_dir, kb_dir.parent) if kb_dir else ()), Path.cwd())
    for top in tops:
        if (place := (top / pack_ref).resolve()).exists():
            return place
    looked = "" if Path(pack_ref).is_absolute() else f" (looked in {', '.join(spelled(top) for top in dict.fromkeys(tops))})"
    raise FileNotFoundError(f"pack directory not found: {spelled(pack_ref)}{looked}")


def resolve_packs(cfg: KBConfig, kb_dir: Path | None = None) -> list[Path]:
    return [resolve_pack_path(ref, kb_dir) for ref in cfg.pack]


def open_packs(loader: TomlPackLoader, places: Sequence[Path]) -> Pack:
    """The packs of a KB, read as one."""
    return merge_packs([loader.load(str(place), beside=len(places) > 1) for place in places], loader.catalogue())


def packs_that_know(part: str, key: str) -> str:
    """The packs of the program that have this type, relation or kind of evidence, and how one gets into the KB; "" for none."""
    loader, having = TomlPackLoader(), []
    if not key.startswith(RESERVED):
        places = sorted(p.parent for p in (REPO_ROOT / "packs").glob("*/pack.toml"))
        having = [f"packs/{p.name}" for p in places if key in getattr(loader.load(str(p)), part)]
    return f". It is in {', '.join(having)}: `uv run scripts/pack.py add <pack> --kb <dir>` brings a pack into this KB" if having else ""


def pack_as_written(pack: Path, kb_dir: Path) -> str:
    """The path of a pack for `kb.toml`: a short one that also holds on another computer, where there is one."""
    repo = next((d for d in (kb_dir, *kb_dir.parents) if (d / ".git").exists()), kb_dir)
    near = next((top for top in (REPO_ROOT, kb_dir, kb_dir.parent) if pack.is_relative_to(top)), None)
    if near is None and not pack.is_relative_to(repo):
        return pack.as_posix()
    ref = Path(os.path.relpath(pack, near or kb_dir)).as_posix()
    return ref if resolve_pack_path(ref, kb_dir) == pack else pack.as_posix()  # another folder of that name comes first


def _old_sources(kb_dir: Path) -> list[dict[str, Any]]:
    """The sources of a KB of an older format, as far as its file can be read: trust.py has to ask before the KB can be moved."""
    path = kb_dir / "dumps" / path_of("source")
    found: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n") if path.is_file() and not path.is_symlink() else ():
        with suppress(ValueError):
            found += SqlDumpCodec().parse_table("source", line)
    return found


def _local_sources(kb_dir: Path, rows: Sequence[dict[str, Any]], lessons: bool = False) -> list[Path]:
    """As the KB writes them; links are followed where they are judged. `lessons`: the files of lessons, else all but those."""
    places = [str(row["location"]) for row in own_sources(rows) if "location" in row and (row.get("kind") == LESSONS) is lessons and is_read(row)]
    return [kb_dir / place for place in places if not place.startswith(("http://", "https://"))]


def _sources_in(kb_dir: Path, look: Callable[..., Any]) -> list[dict[str, Any]]:
    with look(str(kb_dir / "dumps"), "source") as unit:
        return list(unit.find("source"))


def _packs_outside(kb_dir: Path, cfg: KBConfig) -> list[Path]:
    return [pack for pack in resolve_packs(cfg, kb_dir) if not pack.is_relative_to(REPO_ROOT)]


def _open(kb_dir: Path, cfg: KBConfig, sources: bool, old_too: bool = False) -> list[Question]:
    """The pack is among what is asked about, so the sources are looked at without it."""
    rows: list[dict[str, Any]] = []
    if sources and old_too and cfg.codec in OLD_FORMATS:
        rows = _old_sources(kb_dir)
    elif sources:
        rows = _sources_in(kb_dir, make_codec(cfg.codec, first=RowsFirst(lambda: None, NO_PACK)).look_at_some)
    return open_questions(
        kb_dir, _local_sources(kb_dir, rows), _packs_outside(kb_dir, cfg), git=sources, lessons=_local_sources(kb_dir, rows, lessons=True))


def _beside_dumps(kb_dir: Path) -> Path:
    """The state lies beside the dumps, also when the user accepted that they lie elsewhere."""
    return (kb_dir / "dumps").resolve().parent


def _about_state(kb_dir: Path) -> list[Question]:
    """What to accept before anything in `.state` is used. ValueError when git tracks some of it."""
    home = _beside_dumps(kb_dir)
    if questions := open_questions(home, []):  # git has to be asked, so its settings come first
        return questions
    for place in dict.fromkeys((kb_dir.resolve(), home)):
        refuse_foreign_state(place)
    return open_journal_question(home)


def what_is_open(kb_dir: Path) -> list[Question]:
    """All that the user has to accept before this KB can be used. Nothing is fetched to find out."""
    if linked := linked_folders(kb_dir):
        return linked  # what is behind them is asked about when they are accepted
    if waits(_beside_dumps(kb_dir)) and (questions := _about_state(kb_dir)):
        return questions  # the sources are read from the dumps, which that write would replace
    return _open(kb_dir, LocalFS(REPO_ROOT).read_kb_config(str(kb_dir)), True, old_too=True)


def bring_missing_texts(ctx: KBContext, again: bool = False) -> None:
    """The texts of passages that this computer lacks, from the originals that `ctx` may read. Where none is missing, one look by index is
    all. `again`: also what was looked for in the same state of its source, for a command that has just fetched.

    A command goes on without them, also where nothing can be kept: what stays missing is found by `Look.missing_texts`."""
    try:
        with ctx.codec.look(str(ctx.dump_dir), "chunk") as look:
            if not look.missing_texts():
                return
    except (OSError, ValueError, NotLiving, sqlite3.Error):
        return  # rows that cannot be read: the command says it when it asks for them
    from gungye_wiki.application.texts_uc import bring_texts

    vcs = make_vcs_by_kind(ctx.kb_dir)
    try:
        with step("texts"):
            bring_texts(
                ctx.codec, ctx.codec, ctx.fs, ctx.pack, vcs, make_evidence_adapters(ctx.kb_dir), vcs["code"],
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), closed=ctx.unseen(), again=again)
    except (RuntimeError, OSError, ValueError, NotLiving, sqlite3.Error) as exc:
        _warn(f"texts that are missing on this computer were not read again: {one_line(mask_values(str(exc)))}")


_READ_WHILE_MOVED = "sqldump-4"  # its rows have numbers and its files the texts: how an older wiki is read until its files are exchanged


def _validate_pulled_kb(cfg: KBConfig, pack: Pack, clock: Clock) -> Callable[[Path], str | None]:
    """Validate an incoming wiki commit by building SQLite in a temporary folder, matching build.py."""
    def check(tmp_kb: Path) -> str | None:
        tmp_dumps = tmp_kb / "dumps"
        if not tmp_dumps.is_dir():
            return None
        from gungye_wiki.application.build_uc import build_kb

        files_codec = SqlDumpCodec(cfg.codec, clock=clock)
        try:
            files_codec.refuse_newer(str(tmp_dumps))
            if errors := files_codec.check_format(str(tmp_dumps)):
                return errors[0]
            tmp_codec = LivingCodec(files_codec, RowsFirst(lambda: None, pack), clock)
            with tempfile.TemporaryDirectory(prefix="gye-autopull-db-") as db_tmp:
                res = build_kb(tmp_codec, SqliteStore(str(Path(db_tmp) / "kb.db")), clock, str(tmp_dumps), pack)
        except (OSError, ValueError) as exc:
            return str(exc)
        if not res.ok:
            return "; ".join(res.errors or ["build failed"])
        return None

    return check


def _refused(kb_dir: Path, questions: Sequence[Question], arrived: str = "") -> UntrustedRepositoryError:
    """The refusal of a wiki, which `gye trust` can then ask about."""
    refused = UntrustedRepositoryError(refusal(kb_dir, questions, arrived))
    refused.waits = str(kb_dir.resolve())
    return refused


class _SourceFS(LocalFS):
    @staticmethod
    def source_folder_exists(location: str) -> bool | None:
        try:
            Path(location).stat()
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return None
        return True


def _snapshot_for_context(
    fs: LocalFS, codec: Any, snapshotter: GitWorktreeSnapshotter, kb_dir: Path, *,
    require_path: bool, unreached: dict[str, str] | None, document_query: bool,
) -> SnapshotPlan:
    dump_dir = str(kb_dir / "dumps")
    try:
        return snapshot_sources(
            fs, codec, snapshotter, kb_dir=str(kb_dir), dump_dir=dump_dir,
            require_path=require_path, unreached=unreached,
            nowhere=_unreached_place(),
        )
    except SourceUnreachableError as exc:
        if document_query and isinstance(codec, LocalDocumentCodec):
            from gungye_wiki.application.view_uc import local_documents, unindexed_documents

            with codec.look(dump_dir) as unit:
                rows = unit.everything()
            documents = local_documents(rows.table("source"), codec.document_pack)
            names = {name for name in documents if str(exc).startswith(f"source {name!r}: ")}
            if names and (unindexed := names - codec.indexed_local_documents(rows)):
                raise SourceUnreachableError(f"{exc}; {unindexed_documents(unindexed, str(kb_dir))}") from exc
        raise


@in_step("load")
def load_kb_context(
    kb_arg: str, *, sources: str = "read", unreached: dict[str, str] | None = None, moving: bool = False,
    left_out_at_length: bool = False, offline: bool = False, document_query: bool = False,
) -> KBContext:
    """Load the KB. This is the single place where git sources are fetched and snapshotted.

    `sources`: "read" reads git/origin sources from their latest remote state;
    "verify" only fetches them (commands that write into the source folder);
    "skip" is for commands that never open a source. With `offline`, origin refs are read without contacting origin.
    With `unreached` a source whose origin fails is put there and the others go on; the caller leaves it out.
    `document_query` adds indexing instructions if a document source cannot be snapshotted for a question.
    `moving` is for `migrate.py --format` alone: a KB of an older format gets the codec of `_READ_WHILE_MOVED`.
    """
    forget()  # `sync.py watch` loads the KB again on every run: read its files again too
    kb_dir = Path(kb_arg).resolve()
    works_on(str(kb_dir))
    if linked := linked_folders(kb_dir):  # before anything in the KB is read
        raise _refused(kb_dir, linked)
    fs = _SourceFS(REPO_ROOT)
    clock = SystemClock()
    loader = TomlPackLoader()
    cfg = fs.read_kb_config(str(kb_dir))
    pack_paths = resolve_packs(cfg, kb_dir)
    if waits(_beside_dumps(kb_dir)) and (questions := _about_state(kb_dir)):  # before the sources are read from the dumps
        raise _refused(kb_dir, questions)
    if open_questions(kb_dir, [], _packs_outside(kb_dir, cfg), git=sources != "skip"):  # all at once, before any remote is asked
        raise _refused(kb_dir, _open(kb_dir, cfg, sources != "skip"))
    if questions := _about_state(kb_dir):
        raise _refused(kb_dir, questions)
    pack = open_packs(loader, pack_paths)
    peers = PeersOfThisMachine(
        kb_dir, cfg.identity, cfg.identity_problems, None if cfg.cache == "null" else KeptFacts(default_cache_dir()))
    moves = moving and cfg.codec in OLD_FORMATS and cfg.codec != "sqldump"  # that one is moved with an older program first
    of_the_program = [place.name for place in pack_paths if place.parent == REPO_ROOT / "packs"]
    # with one of the newer packs no older reader can open the wiki: none is left to protect
    older = None if _told_readers_updated or NEWER_PACKS.intersection(of_the_program) else OlderReaders(
        Newer.of(of_the_program), functools.partial(has_a_remote, kb_dir))
    codec = make_codec(_READ_WHILE_MOVED if moves else cfg.codec, peers.refuse, clock, None if moves else make_first(cfg, kb_dir, pack, offline=offline),
                       sealed(cfg.identity.id, session_here()), older)
    codec.refuse_newer(str(kb_dir / "dumps"))
    store = make_kept_store(cfg, kb_dir, codec)
    snapshotter: GitWorktreeSnapshotter | None = None  # none: no source is read
    if sources != "skip":
        snapshotter = GitWorktreeSnapshotter(_warn, validate_kb=_validate_pulled_kb(cfg, pack, clock), offline=offline)
        _SNAPSHOTTERS.append(snapshotter)
        # Before any row is read: every question below is then about the rows that this command goes on with.
        with step("originals"):
            pulled = None if offline else snapshotter.pull_kb_repo(str(kb_dir))
        if snapshotter.kb_pulled:
            forget()
            if cfg.cache != "null" and (rows_dir := FolderViewCache(default_cache_dir() / "views", kb_dir, kb_dir).rows_folder()) is not None:
                let_go(rows_dir / LIVING_DB_NAME)
            codec.refuse_newer(str(kb_dir / "dumps"))
        arrived = pulled or "" if snapshotter.kb_pulled else ""
        if arrived and (linked := linked_folders(kb_dir)):
            raise _refused(kb_dir, linked, arrived)
        rows = _sources_in(kb_dir, codec.look)
        if questions := open_questions(kb_dir, _local_sources(kb_dir, rows), lessons=_local_sources(kb_dir, rows, lessons=True)):
            raise _refused(kb_dir, questions, arrived)
    snapshotted: frozenset[str] = frozenset()
    notes: tuple[str, ...] = ()
    read: tuple[tuple[str, str, str], ...] = ()
    branches: tuple[tuple[str, str], ...] = ()
    untracked: frozenset[str] = frozenset()
    if snapshotter is not None:
        with step("originals"):
            plan = _snapshot_for_context(
                fs, codec, snapshotter, kb_dir, require_path=sources == "read", unreached=unreached,
                document_query=document_query,
            )
        count("originals", len(plan.names))
        notes, read, branches, untracked = plan.notes, plan.read, plan.branches, plan.untracked
        for note in notes:
            _warn(note)
        _say_left_out(_of_files_read(dict(plan.left), pack, kb_dir, codec), untracked, left_out_at_length)
        if sources == "read":
            fs = _SourceFS(REPO_ROOT, plan.redirects)
            snapshotted = plan.names
    ctx = KBContext(
        snapshotted=snapshotted,
        unreached=unreached or {},
        notes=notes,
        read=read,
        branches=branches,
        untracked=untracked,
        kb_dir=kb_dir,
        dump_dir=kb_dir / "dumps",
        cfg=cfg,
        pack_paths=tuple(pack_paths),
        pack=pack,
        fs=fs,
        clock=clock,
        codec=codec,
        store=store,
        peers=peers,
    )
    if sources == "read":
        bring_missing_texts(ctx)
    return ctx


def with_texts_to_build(ctx: KBContext, *, offline: bool = False) -> KBContext:
    """`ctx`, for a command that opened no source and builds the store. Texts that this computer lacks are taken from its older databases;
    what is missing after that is read from the originals. Where they cannot be, it is built without them, and the build says which."""
    from gungye_wiki.application.texts_uc import take_older_texts

    def lacking() -> list[Row]:
        with ctx.codec.look(str(ctx.dump_dir), "chunk") as look:
            return look.missing_texts()

    if not (rows := lacking()):
        return ctx
    # A wiki that keeps nothing on the machine would lose what is kept here when its sources are read below: the build takes it then.
    if ctx.cfg.cache != "null" and take_older_texts(ctx.codec, ctx.store, str(ctx.dump_dir), rows, ctx.cfg.personal) and not lacking():
        return ctx
    try:
        return load_kb_context(str(ctx.kb_dir), unreached={}, offline=offline)
    except (SourceUnreachableError, RuntimeError, OSError, ValueError, NotLiving, sqlite3.Error) as exc:
        _warn(f"texts that are missing on this computer were not read again: {one_line(mask_values(str(exc)))}")
        return ctx
