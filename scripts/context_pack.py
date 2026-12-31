"""Preview, export, and resolve links to a task's source KB items."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.peers import id_of  # noqa: E402
from kagkit.application.context_handoff_uc import collect, inspect  # noqa: E402
from kagkit.domain.context_handoff import Handoff  # noqa: E402
from kagkit.domain.disclosure import Peer  # noqa: E402
from kagkit.domain.peer_items import PeerReading, items_of  # noqa: E402
from kagkit.domain.redaction import mask_tree, mask_values  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context, with_fetch_line  # noqa: E402


def _local(ctx: KBContext) -> PeerReading:
    identity = ctx.cfg.identity
    with ctx.codec.look(str(ctx.dump_dir)) as opened:
        items, whole = items_of(opened.everything())
        deletions = opened.deletions()
    return PeerReading(Peer(identity.name, identity.id, identity.visibility), items, whole=whole, deletions=deletions)


def add_options(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("preview", "export"):
        command = commands.add_parser(name, help=f"{name} references for a task")
        command.add_argument("task")
        command.add_argument("--peer", action="append", default=[], help="also search a KB registered on this machine")
        command.add_argument("--include", action="append", default=[], metavar="ITEM", help="keep an item by id or KB-ID/ITEM-ID")
        command.add_argument("--exclude", action="append", default=[], metavar="ITEM", help="leave out an item by id or KB-ID/ITEM-ID")
        command.add_argument("--max-bytes", type=int, default=3800, help="maximum size of the UTF-8 manifest")
        if name == "export":
            command.add_argument("--output", type=Path, help="new manifest file; omit to write to stdout")
        add_kb_option(command, may_default=True)
    for name in ("import", "complete"):
        command = commands.add_parser(name, help="resolve a manifest and check its stamps")
        command.add_argument("manifest", type=Path, help="handoff manifest, or - to read stdin")
        if name == "complete":
            command.add_argument("--finding", action="append", default=[])
            command.add_argument("--decision", action="append", default=[])
        add_kb_option(command, may_default=True)


def _print(value: Any) -> None:
    print(json.dumps(mask_tree(value), ensure_ascii=False, indent=2))


def run(args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        local = _local(ctx)

        def read(kb: str) -> PeerReading:
            return local if kb == local.peer.id else ctx.folders.read(kb)

        if args.action in ("export", "preview"):
            peers = dict.fromkeys(id_of(name.removeprefix("@")) for name in args.peer)
            if "" in peers:
                raise ValueError("each peer must have a stable KB id on the registered list")
            readings = [local, *(read(kb) for kb in peers if kb != local.peer.id)]
            handoff = collect(mask_values(args.task, words=True), readings, {}, include=args.include, exclude=args.exclude, max_bytes=args.max_bytes)
            if args.action == "export":
                if any(mask_values(ref.kb, words=True) != ref.kb or mask_values(ref.item, words=True) != ref.item
                       for ref in handoff.items):
                    raise ValueError("exclude items with redacted reference identifiers before exporting")
                if args.output is None:
                    print(handoff.text(), end="")
                else:
                    with args.output.open("x", encoding="utf-8", newline="") as stream:
                        stream.write(handoff.text())
                return 0
            _print({"manifest_bytes": len(handoff.text().encode("utf-8")),
                    "omitted": handoff.omitted, "items": inspect(handoff, read, {})})
            return 0
        text = sys.stdin.read() if str(args.manifest) == "-" else args.manifest.read_text(encoding="utf-8")
        handoff = Handoff.read(text)
        result = {"task": handoff.task, "omitted": handoff.omitted, "items": inspect(handoff, read, {})}
        if args.action == "complete":
            result.update(findings=args.finding, decisions=args.decision, destinations=["personal", "team"])
        _print(result)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"FAIL context_pack {mask_values(with_fetch_line(str(exc), Path(args.kb)))}", file=sys.stderr)
        return 1


@closes_snapshots("context_pack")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
