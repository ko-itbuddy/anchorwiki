"""CLI: uv run scripts/collab.py detect|spaces|open-space|send|status [--runtime auto|herdr-core|herdr-cli|orca]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("collab")  # before an import that such a Python cannot do

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from scripts._output import plain_output  # noqa: E402
from gungye_wiki.adapters.collab.registry import detect_collab_runtimes, select_collab_adapter  # noqa: E402


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collaborate across separate spaces via herdr-core, herdr CLI, or orca."
    )
    parser.add_argument(
        "--runtime",
        default="auto",
        choices=["auto", "herdr-core", "herdr-cli", "orca"],
        help="Collaboration backend (default: auto-detect herdr-core -> herdr-cli -> orca)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("detect", help="Report availability of herdr-core, herdr-cli, and orca.")
    sub.add_parser("spaces", help="List live spaces/agents in the selected runtime.")

    p_open = sub.add_parser("open-space", help="Open a new collaboration space/tab without stealing focus.")
    p_open.add_argument("--name", required=True, help="Space name")
    p_open.add_argument("--folder", required=True, help="Working directory for the space")
    p_open.add_argument("--cli", default="claude", choices=["claude", "codex", "agy", "gemini"], help="Agent CLI")
    p_open.add_argument("--role", default="kb-reader", help="Role label used in <role>·<cli>")
    p_open.add_argument("--task", default="", help="Optional initial task prompt")
    p_open.add_argument("--focus", action="store_true", help="Focus the newly created space/tab")

    p_send = sub.add_parser("send", help="Send a message to an agent terminal/space.")
    p_send.add_argument("target", help="Terminal/agent identifier")
    p_send.add_argument("message", help="Prompt text")
    p_send.add_argument("--wait", action="store_true", help="Wait until target becomes idle/done/blocked")

    p_stat = sub.add_parser("status", help="Read status JSON of a terminal/agent.")
    p_stat.add_argument("target", help="Terminal/agent identifier")

    args = parser.parse_args(argv)
    if args.cmd == "detect":
        print(json.dumps(detect_collab_runtimes(), ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    try:
        adapter = select_collab_adapter(args.runtime)
        if args.cmd == "spaces":
            out = {"runtime": adapter.name, "spaces": adapter.list_spaces()}
        elif args.cmd == "open-space":
            out = adapter.open_space(
                args.name,
                args.folder,
                agent_cli=args.cli,
                role=args.role,
                task=args.task,
                focus=args.focus,
            )
        elif args.cmd == "send":
            out = adapter.send_message(args.target, args.message, wait=args.wait)
        elif args.cmd == "status":
            out = adapter.read_status(args.target)
        else:
            return 2
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL collab {args.cmd} {exc}", file=sys.stderr)
        return 1

    print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
