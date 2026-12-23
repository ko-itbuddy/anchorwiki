"""CLI: uv run scripts/link.py find KB_NAME [WORDS ...]              look for an item in another knowledge base
     uv run scripts/link.py add NODE KB_NAME ITEM [--rel refers_to|same_as] [--kb DIR]
     uv run scripts/link.py list [--kb DIR]                         each link and what it leads to now
     uv run scripts/link.py remove NODE KB_NAME ITEM [--kb DIR]

A link is stored in one knowledge base only; the other one is read and never changed."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.peer_folder import PeerFolders  # noqa: E402
from kagkit.adapters.peers import id_of  # noqa: E402
from kagkit.application.links_uc import add_link, all_states, find_items, remove_link  # noqa: E402
from kagkit.domain.disclosure import PEER_KIND, PEER_SOURCE, Peer  # noqa: E402
from kagkit.domain.links import RELATIONS, REFERS_TO, quoted  # noqa: E402
from kagkit.domain.model import DriftStatus  # noqa: E402
from kagkit.domain.peer_items import PeerReading  # noqa: E402
from kagkit.domain.peers import PRIVATE  # noqa: E402
from kagkit.domain.redaction import mask_values  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402


def _named(folders: PeerFolders, name: str) -> PeerReading:
    try:
        kb_id = id_of(name)
    except ValueError as exc:
        return PeerReading(Peer(name, "", problem=str(exc)))
    return folders.read(kb_id) if kb_id else PeerReading(Peer(name, "", problem="it is not on your list of knowledge bases on this machine"))


def _find(name: str, words: list[str]) -> int:
    reading = _named(PeerFolders(), name)
    if reading.peer.problem:
        print(f"FAIL link find {name} was not read: {reading.peer.problem}", file=sys.stderr)
        return 1
    found, total = find_items(reading, words)
    for item in found:
        print(f"{quoted(item.id)} ({quoted(item.type, 60)}) \"{mask_values(quoted(item.label))}\"{' [refuted there]' if item.refuted else ''}")
    print(f"ok link find {len(found)} of {total} item(s) in {name}; the names in quotes are its words")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Links from an item of this knowledge base to one of another.")
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("find", help="look for an item in another KB of your list")
    find.add_argument("peer", help="name on your list (peers.py list)")
    find.add_argument("words", nargs="*")
    add = commands.add_parser("add", help="store a link; again = bring it up to what the item says now")
    remove = commands.add_parser("remove", help="take a link away")
    for command in (add, remove):
        command.add_argument("node", help="id of the item in this KB")
        command.add_argument("peer", help="name on your list (peers.py list)")
        command.add_argument("item", help="id of the item over there (link.py find)")
    add.add_argument("--rel", default=REFERS_TO, choices=RELATIONS, help="same_as: both are about the same thing")
    listing = commands.add_parser("list", help="each link and what it leads to now")
    for command in (add, remove, listing):
        command.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)
    if args.command == "find":
        return _find(args.peer, args.words)
    try:
        ctx = load_kb_context(args.kb, sources="skip")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL link {args.command} {exc}", file=sys.stderr)
        return 1
    dumps = str(ctx.dump_dir)
    if args.command == "list":
        states = all_states(ctx.codec.read(dumps), ctx.folders)
        for link, status, why in states:
            print(f"{status} {link.node} --{link.rel}--> {link.kb} {quoted(link.item)} \"{quoted(link.name)}\"{f' ({why})' if why else ''}")
        print(f"ok link list {len(states)}")
        return 1 if any(status in (DriftStatus.CHANGED.value, DriftStatus.GONE.value) for _, status, _ in states) else 0
    if args.command == "remove":
        res = remove_link(ctx.codec, dumps, ctx.pack, node=args.node, kb=args.peer, item_id=args.item)
    else:
        reading = _named(ctx.folders, args.peer)
        first = not any(s["kind"] == PEER_KIND and s["name"] == PEER_SOURCE + args.peer for s in ctx.codec.read(dumps).table("source"))
        res = add_link(ctx.codec, dumps, ctx.pack, reading, node=args.node, item_id=args.item, rel=args.rel, itself=ctx.cfg.identity.id)
        if res.ok and first and reading.peer.visibility == PRIVATE == ctx.cfg.identity.visibility:
            print(f"note: both knowledge bases are private. Whoever can read this one will see the name of the linked item of {args.peer}")
    if not res.ok:
        print(f"FAIL link {args.command} {res.error}", file=sys.stderr)
        return 1
    said = "" if res.applied else " (it says that already)"
    print(f"ok link {args.command} {args.node} -> {args.peer} {quoted(args.item)}{said}; run build.py next")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
