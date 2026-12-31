"""Manage `[own_reader]` entries in `kb.toml` (sources read by a user-supplied program).

Usage:
    gye own_reader [list] --kb DIR
    gye own_reader add <source> <reason> --kb DIR
    gye own_reader remove <source> --kb DIR
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("own_reader", packages=True)

from gungye_wiki.adapters.own_reader_list import write_own_reader  # noqa: E402
from gungye_wiki.application.sources import own_sources  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._wiring import add_kb_option, load_kb_context  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="List, add, or remove [own_reader] entries in kb.toml.")
    sub = parser.add_subparsers(dest="cmd")

    p_list = sub.add_parser("list", help="Show configured [own_reader] entries")
    add_kb_option(p_list, reads=True)

    p_add = sub.add_parser("add", help="Mark a registered source as read by your own program")
    p_add.add_argument("source", help="Registered source name")
    p_add.add_argument("reason", help="Program name and why it reads this source")
    add_kb_option(p_add)

    p_rm = sub.add_parser("remove", help="Remove a source from [own_reader]")
    p_rm.add_argument("source", help="Source name to remove")
    add_kb_option(p_rm)

    add_kb_option(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    with plain_output():
        return _main(argv)


def _main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cmd = args.cmd or "list"
    try:
        ctx = load_kb_context(args.kb, sources="skip")
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"FAIL own_reader: {exc}", file=sys.stderr)
        return 2
    current = dict(ctx.cfg.own_reader)

    if cmd == "list":
        if not current:
            print("(no [own_reader] entries)")
            return 0
        for name, reason in sorted(current.items()):
            print(f"{name} = {reason}")
        return 0

    if cmd == "add":
        source = args.source.strip()
        reason = args.reason.strip()
        if not source or not reason:
            print("FAIL own_reader: source and reason must be non-empty", file=sys.stderr)
            return 2
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            registered = {str(row["name"]) for row in own_sources(seen.everything().table("source"))}
        if source not in registered:
            print(f"FAIL own_reader: source {source!r} is not registered in this KB", file=sys.stderr)
            return 2
        current[source] = reason
        try:
            write_own_reader(ctx.kb_dir, current)
        except (OSError, ValueError) as exc:
            print(f"FAIL own_reader: {exc}", file=sys.stderr)
            return 2
        print(f"ok own_reader add {source}")
        return 0

    if cmd == "remove":
        source = args.source.strip()
        if source not in current:
            print(f"FAIL own_reader: {source!r} is not in [own_reader]", file=sys.stderr)
            return 2
        current.pop(source)
        try:
            write_own_reader(ctx.kb_dir, current)
        except (OSError, ValueError) as exc:
            print(f"FAIL own_reader: {exc}", file=sys.stderr)
            return 2
        print(f"ok own_reader remove {source}")
        return 0

    print(f"FAIL own_reader: unknown command {cmd!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
