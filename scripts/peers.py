"""CLI: uv run scripts/peers.py name [--name N] [--visibility private|public] [--kb DIR]   say who a KB is
     uv run scripts/peers.py add DIR [--trust]     put a KB on your own list on this machine
     uv run scripts/peers.py list                  show the list and what is wrong with an entry
     uv run scripts/peers.py remove NAME           take a KB off the list; the KB itself stays"""

from __future__ import annotations

import argparse
import sys
import uuid
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.peer_folder import EMPTY, read_folder  # noqa: E402
from kagkit.adapters.peers import list_file, read_identity, read_list, write_identity, write_list  # noqa: E402
from kagkit.adapters.vcs.trust import in_powershell, quoted, shown  # noqa: E402
from kagkit.domain.peers import VISIBILITIES, ListedKB, problem_with  # noqa: E402
from scripts._wiring import add_kb_option  # noqa: E402


def _name(args: argparse.Namespace) -> str:
    kb = Path(args.kb).resolve()
    now = read_identity(kb)
    if args.name is not None and (problem := problem_with("name", args.name)):
        raise ValueError(problem)
    new = replace(
        now, id=now.id or uuid.uuid4().hex, name=args.name or now.name, visibility=args.visibility or now.visibility
    )
    if new != now:
        write_identity(kb, new)
    return f"{kb} id={new.id} name={new.name or 'not stated'} visibility={new.visibility or 'not stated'}"


def _add(args: argparse.Namespace) -> str:
    kb = Path(args.dir).resolve()
    if not str(kb).isprintable():
        raise ValueError("the path of this folder has characters that cannot be shown: rename it first")
    who = read_identity(kb)
    if not (who.id and who.name):
        raise ValueError(f"{kb} has no id or no name yet; run{in_powershell(str(kb))}: uv run scripts/peers.py name --name <name> --kb {quoted(str(kb))}")
    listed = {entry.name: entry for entry in read_list()}
    there = listed.get(who.name)
    if there and there.id != who.id:
        raise ValueError(f"another KB is listed as {who.name}: {there.path}; rename one, or remove it from the list")
    if twin := next((e.name for e in listed.values() if e.id == who.id and e.name != who.name), ""):
        raise ValueError(f"this KB is listed as {twin}, its earlier name or a copy of it; run: uv run scripts/peers.py remove {twin}")
    # Anyone can copy an id and a name, so trust given to one folder does not go over to another.
    trust = args.trust or bool(there and there.trust and there.path == str(kb))
    listed[who.name] = ListedKB(who.name, str(kb), who.id, trust)
    write_list(listed.values())
    return f"{who.name} {kb} trust={'yes' if trust else 'no'} visibility={who.visibility or 'not stated, so treated as private'}"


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
    reading = read_folder(entry)
    if reading.peer.problem == EMPTY or not reading.peer.problem and not reading.items:
        return True, f"{said} nothing recorded yet"
    if reading.peer.problem:
        return False, f"cannot be read: {reading.peer.problem}"
    return True, f"{said} items={len(reading.items)}"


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
    commands.add_parser("list", help="show your list")
    remove = commands.add_parser("remove", help="take a KB off your list")
    remove.add_argument("name")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            states = [(entry, *_state(entry)) for entry in read_list()]
            for entry, fine, said in states:
                print(f"{'ok' if fine else 'FAIL'} {entry.name} {entry.path} trust={'yes' if entry.trust else 'no'} {said}")
            if not states:
                print(f"no KB is listed in {list_file()}")
            return 0 if all(fine for _, fine, _ in states) else 1
        if args.command == "remove":
            listed = read_list()
            left = [entry for entry in listed if entry.name != args.name]
            if len(left) == len(listed):
                raise ValueError(f"no KB is listed as {shown(args.name)}")
            write_list(left)
            done = args.name
        else:
            done = _name(args) if args.command == "name" else _add(args)
    except (OSError, ValueError) as exc:
        print(f"FAIL peers {args.command}: {exc}", file=sys.stderr)
        return 1
    print(f"ok peers {args.command} {done}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
