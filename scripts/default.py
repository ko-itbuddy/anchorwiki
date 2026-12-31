"""CLI: uv run scripts/default.py                    your KBs, and which one answers when none is named
     uv run scripts/default.py NAME [--here]     this one from now on; --here: only in this folder and below
     uv run scripts/default.py --none [--here]   none any more

Only questions use it. Whatever writes into a KB has to be told which one."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("default", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.peers import list_file, read_list  # noqa: E402
from gungye_wiki.adapters.which_kb import WhichKBError, choose, kb_of_folder, read_defaults, write_defaults  # noqa: E402
from scripts._output import plain_output  # noqa: E402


def _show() -> None:
    now, listed = read_defaults(), read_list()
    for kb in listed:
        print(f"{'*' if kb.name == now.everywhere else ' '} {kb.name} {kb.path}")
    if not listed:
        print(f"no KB is listed in {list_file()}; add one: uv run scripts/peers.py add <its folder>")
    for folder, name in sorted(now.here.items()):
        print(f"in {folder}: {name}")
    print(f"ok default {now.everywhere}" if now.everywhere else "ok no default: a question has to name its KB outside a folder that has one")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", nargs="?", help="a name on your list (scripts/peers.py list)")
    parser.add_argument("--none", action="store_true", help="take the default back")
    parser.add_argument("--here", action="store_true", help="only for the folder you are in and what lies in it")
    args = parser.parse_args(argv)
    if args.name and args.none:
        parser.error("a name or --none, not both")
    if args.here and not (args.name or args.none):
        parser.error("--here needs a name or --none")
    with plain_output():
        try:
            if not (args.name or args.none):
                _show()
                return 0
            name = args.name.removeprefix("@") if args.name else ""
            if name:
                choose(f"@{name}", False)  # it has to be there now
            before, folder = read_defaults(), Path.cwd().resolve()
            if args.here:
                here = {place: kb for place, kb in before.here.items() if place != str(folder)}
                new = replace(before, here=here | ({str(folder): name} if name else {}))
            else:
                new = replace(before, everywhere=name)
            write_defaults(new)
        except WhichKBError as exc:
            print(f"FAIL default {exc}", file=sys.stderr)
            return 2
        except (OSError, ValueError) as exc:
            print(f"FAIL default {exc}", file=sys.stderr)
            return 1
        print(f"ok default {name or 'none'}{f' in {folder}' if args.here else ''}")
        if args.here and name and (near := kb_of_folder(folder)):
            print(f"note: {near} lies in this folder and is used before it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
