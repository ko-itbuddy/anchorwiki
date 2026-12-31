"""Which commands were slow, and in which step: uv run scripts/show_times.py [--command NAME] [--limit N]

Reads the log that a command writes with `--debug`, or every command while GUNGYE_WIKI_DEBUG=1 is set. It holds no question, text, path or address.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("show_times")  # before an import that such a Python cannot do

from gungye_wiki.adapters.debug_log import VARIABLE, folder, read_log  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from scripts._output import plain_output  # noqa: E402


def _line(one: dict[str, Any]) -> str:
    when = datetime.fromisoformat(one["at"]).astimezone().strftime("%m-%d %H:%M:%S")
    steps = sorted(one["steps"].items(), key=lambda s: -s[1][0])
    rest = one["seconds"] - sum(took for _, (took, _) in steps)
    said = [f"{name} {took:.2f}" + (f" ({times}x)" if times > 1 and name != "print" else "") for name, (took, times) in steps if took >= 0.005]
    if rest >= 0.005:
        said.append(f"other {rest:.2f}")
    busy = "?" if one["load"] is None else f"{one['load']:.0f}/{one['cores']}"
    counts = " ".join(f"{name}={number}" for name, number in one["counts"].items())
    broke = f" | {one['broke']['kind']} at {one['broke']['at'] or '?'}" if one.get("broke") else ""
    return (f"{when} {one['command']} {one.get('kb', '-')} exit {one['exit']} | {one['seconds']:.2f} s, cpu {one['cpu']:.2f}, "
            f"load {busy} | {', '.join(said) or '-'} | {counts}{broke}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="show_times", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--command", help="only this one, such as answer")
    parser.add_argument("--limit", type=int, default=10, help="how many lines; the slowest come first (10)")
    args = parser.parse_args(argv)
    with plain_output():
        try:
            found = [one for one in read_log() if args.command in (None, one.get("command"))]
        except OSError as exc:
            print(f"FAIL show_times {one_line(exc)}", file=sys.stderr)
            return 1
        shown = []
        for one in found:
            try:
                shown.append((float(one["seconds"]), one_line(_line(one))))
            except (KeyError, TypeError, ValueError, AttributeError):  # of another version, or damaged
                continue
        if not shown:
            print(f"nothing is recorded in {one_line(folder())}; add --debug to a command, or set {VARIABLE}=1")
            return 0
        slowest = [text for _, text in sorted(shown, key=lambda s: -s[0])[:max(args.limit, 0)]]
        print(f"{len(slowest)} of {len(shown)} calls, the slowest first; load: programs that want to work / cores; little cpu in a long call: it waited")
        print("\n".join(slowest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
