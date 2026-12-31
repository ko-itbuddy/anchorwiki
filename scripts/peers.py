"""CLI: uv run scripts/peers.py name [--name N] [--visibility private|public] [--kb DIR]   say who a KB is
     uv run scripts/peers.py add DIR [--trust]     put a KB on your own list on this machine
     uv run scripts/peers.py list                  show the list and what is wrong with an entry
     uv run scripts/peers.py remove NAME           take a KB off the list; the KB itself stays
     uv run scripts/peers.py list --copies         every KB that was seen on this machine, also those not on the list
     uv run scripts/peers.py find [FOLDER ...]     look for KBs in these folders; a person is asked once for each
     uv run scripts/peers.py find --stop FOLDER    never look in it again

What was seen is only shown. It is on the list when you add it, and nothing is read from it before."""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("peers", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.peer_folder import EMPTY, count_folder  # noqa: E402
from gungye_wiki.adapters.peers import change_identity, list_file, read_identity, read_list, write_list  # noqa: E402
from gungye_wiki.adapters.seen_kbs import (  # noqa: E402
    changed_at,
    commit_of,
    note,
    search,
    search_folders,
    seen,
    seen_or_searched,
    set_search_folders,
)
from gungye_wiki.adapters.vcs.trust import in_powershell, quoted, shown, spelled  # noqa: E402
from gungye_wiki.adapters.which_kb import forget_default  # noqa: E402
from gungye_wiki.domain.peers import PUBLIC, VISIBILITIES, ListedKB, problem_with  # noqa: E402
from gungye_wiki.domain.row_time import as_text  # noqa: E402
from gungye_wiki.domain.row_time import shown as local  # noqa: E402
from gungye_wiki.domain.told import told  # noqa: E402
from scripts._wiring import add_kb_option  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._terminal import answered, somebody_there  # noqa: E402
from scripts.push_check import may_declare_public, refused_public  # noqa: E402


def _name(args: argparse.Namespace) -> str:
    kb = Path(args.kb).resolve()
    if args.name is not None and (problem := problem_with("name", args.name)):
        raise ValueError(problem)
    new = change_identity(kb, lambda now: replace(
        now, id=now.id or uuid.uuid4().hex, name=args.name or now.name, visibility=args.visibility or now.visibility))
    return f"{kb} id={new.id} name={new.name or 'not stated'} visibility={new.visibility or 'not stated'}"


def _add(args: argparse.Namespace) -> str:
    kb = Path(args.dir).resolve()
    if not str(kb).isprintable():
        raise ValueError("the path of this folder has characters that cannot be shown: rename it first")
    who = read_identity(kb)
    if not (who.id and who.name):
        raise ValueError(f"{kb} has no id or no name yet; run{in_powershell(str(kb))}: uv run scripts/peers.py name --name <name> --kb {quoted(str(kb))}")
    trust = args.trust

    def with_it(now: tuple[ListedKB, ...]) -> Iterable[ListedKB]:
        nonlocal trust
        listed = {entry.name: entry for entry in now}
        there = listed.get(who.name)
        if there and there.id != who.id:
            raise ValueError(f"another KB is listed as {who.name}: {there.path}; rename one, or remove it from the list")
        if twin := next((e.name for e in now if e.id == who.id and e.name != who.name), ""):
            raise ValueError(f"this KB is listed as {twin}, its earlier name or a copy of it; run: uv run scripts/peers.py remove {twin}")
        # Anyone can copy an id and a name, so trust given to one folder does not go over to another.
        same = there if there and there.path == str(kb) else None
        trust = args.trust or bool(same and same.trust)
        return {**listed, who.name: ListedKB(who.name, str(kb), who.id, trust, same.split_from if same else "")}.values()

    write_list(with_it)
    note(kb)
    return f"{who.name} {kb} trust={'yes' if trust else 'no'} visibility={who.visibility or 'not stated, so treated as private'}"


def _forget_default(name: str) -> None:
    """A default that names a KB outside the list would end every question that names none."""
    try:
        was = forget_default(name)
    except (OSError, ValueError) as exc:
        print(f"WARN peers remove: whether {name} was your default could not be looked at: {shown(exc, 300)}", file=sys.stderr)
        return
    for folder in was:
        said = "A question that names no KB finds none by it now"
        if folder:
            print(f"note: {name} was your default in {shown(folder, 300)}, and that was taken back. {said}. "
                  "To set another, in that folder: uv run scripts/gye.py default <name> --here")
        else:
            print(f"note: {name} was your default, and that was taken back. {said}. To set another: uv run scripts/gye.py default <name>")


def _state(entry: ListedKB) -> tuple[bool, str]:
    try:
        who = read_identity(Path(entry.path))
    except (OSError, ValueError) as exc:
        return False, f"cannot be read: {shown(exc, 300)}"
    if who.id != entry.id:
        return False, "another KB lies in this folder now (its id differs)"
    if who.name != entry.name:
        return False, f"calls itself {who.name or 'nothing'} now; remove it and add it again"
    said = f"visibility={who.visibility or 'not stated, so treated as private'}"
    count, problem = count_folder(entry)
    if problem == EMPTY or not problem and not count:
        return True, f"{said} nothing recorded yet"
    if problem:
        return False, f"cannot be read: {problem}"
    return True, f"{said} items={count}"


def _copies() -> int:
    listed = {(entry.path, entry.id) for entry in read_list()}
    found = seen_or_searched()
    for kb in found:
        changed = changed_at(Path(kb.path))
        when = local(as_text(datetime.fromtimestamp(changed, timezone.utc))) if changed else "not known"
        print(
            f"{'on your list' if (kb.path, kb.id) in listed else 'not listed'} {kb.name or 'without a name'} {told(kb.path)} id={kb.id[:8]} "
            f"commit={commit_of(Path(kb.path))[:10] or 'not known'} rows written {when}"
        )
    print("\nto use one by its name: uv run scripts/peers.py add <folder>" if found else "no KB was seen on this machine yet; to look for some: uv run scripts/peers.py find <folder>")
    return 0


def _allowed(folder: Path) -> bool:
    """A person's yes, asked once for a folder; one that lies in an allowed folder needs none."""
    allowed = search_folders()
    if any(folder.is_relative_to(there) for there in allowed):
        return True
    if not str(folder).isprintable():
        raise ValueError("the path of this folder has characters that cannot be shown: rename it first")
    if not folder.is_dir():
        raise ValueError(f"{folder} is no folder")
    if not somebody_there():
        return False
    question = (
        f"{spelled(folder)}\n이 폴더와 그 아래 다섯 단계까지에서 지식 베이스를 찾아볼까요? 한 번 허락하면 다음부터는 묻지 않고 찾습니다. kb.toml만 읽습니다.\n"
        "Look for knowledge bases in this folder, five levels deep? After one yes it is searched again without asking. Only kb.toml is read. [y/N] "
    )
    if answered(question).lower() not in ("y", "yes"):
        return False
    set_search_folders([*(there for there in allowed if not Path(there).is_relative_to(folder)), str(folder)])
    return True


def _find(folders: list[str], stop: str | None) -> int:
    if stop is not None:
        allowed = search_folders()
        left = [there for there in allowed if there not in (stop, str(Path(stop).resolve()))]
        if left == allowed:
            raise ValueError(f"{shown(stop)} is not among the folders that are searched: {', '.join(allowed) or 'none'}")
        set_search_folders(left)
        print(f"ok peers find: {shown(stop)} is not searched any more")
        return 0
    refused = [folder for folder in map(Path.resolve, map(Path, folders)) if not _allowed(folder)]
    for folder in refused:
        print(f"FAIL peers find: {spelled(folder)} was not searched: only a person allows it, in a terminal", file=sys.stderr)
    if not search_folders():
        if not refused:
            raise ValueError("say in which folder to look: uv run scripts/peers.py find <folder>")
        return 4
    before = {(kb.path, kb.id) for kb in seen()}
    whole = search()
    new = [kb for kb in seen() if (kb.path, kb.id) not in before]
    for kb in new:
        print(f"found {kb.name or 'without a name'} {told(kb.path)}")
    if not whole:
        print("WARN peers find: it took more than 10 seconds, so the deeper folders were not looked at; name a folder nearer to the KBs", file=sys.stderr)
    print(f"ok peers find: {len(new)} new, {len(before) + len(new)} seen in all; see them: uv run scripts/peers.py list --copies")
    return 4 if refused else 0


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The names of knowledge bases, and your own list of them.")
    commands = parser.add_subparsers(dest="command", required=True)
    name = commands.add_parser("name", help="give a KB its id, and state its name and visibility")
    name.add_argument("--name", default=None, help="a-z, 0-9 and -")
    name.add_argument("--visibility", default=None, choices=VISIBILITIES, help="who may read this KB")
    add_kb_option(name)
    add = commands.add_parser("add", help="put a KB on your list")
    add.add_argument("dir", help="KB directory")
    add.add_argument("--trust", action="store_true", help="you or your team write this KB")
    show = commands.add_parser("list", help="show your list")
    show.add_argument("--copies", action="store_true", help="show every KB that was seen on this machine")
    find = commands.add_parser("find", help="look for KBs in folders that you allow")
    find.add_argument("folders", nargs="*", metavar="FOLDER")
    find.add_argument("--stop", metavar="FOLDER", help="do not look in this folder any more")
    remove = commands.add_parser("remove", help="take a KB off your list")
    remove.add_argument("name")
    args = parser.parse_args(argv)
    try:
        if args.command == "find":
            return _find(args.folders, args.stop)
        if args.command == "list" and args.copies:
            return _copies()
        if args.command == "list":
            states = [(entry, *_state(entry)) for entry in read_list()]
            for entry, fine, said in states:
                print(f"{'ok' if fine else 'FAIL'} {entry.name} {told(entry.path)} trust={'yes' if entry.trust else 'no'} {said}")
            if not states:
                print(f"no KB is listed in {list_file()}")
            return 0 if all(fine for _, fine, _ in states) else 1
        if args.command == "remove":
            def without_it(now: tuple[ListedKB, ...]) -> list[ListedKB]:
                left = [entry for entry in now if entry.name != args.name]
                if len(left) == len(now):
                    raise ValueError(f"no KB is listed as {shown(args.name)}")
                return left

            write_list(without_it)
            done = args.name
            _forget_default(done)
        else:
            if args.command == "name" and args.visibility == PUBLIC != read_identity(kb := Path(args.kb).resolve()).visibility:
                if not (answer := may_declare_public(kb)):
                    return refused_public("peers name:", answer)
            done = _name(args) if args.command == "name" else _add(args)
    except (OSError, ValueError) as exc:
        print(f"FAIL peers {args.command}: {exc}", file=sys.stderr)
        return 1
    print(f"ok peers {args.command} {done}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
