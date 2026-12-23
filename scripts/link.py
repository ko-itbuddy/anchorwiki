"""CLI: uv run scripts/link.py find KB_NAME [WORDS ...]              look for an item in another knowledge base
     uv run scripts/link.py add NODE KB_NAME ITEM [--rel refers_to|same_as] [--as NAME] [--address URL] [--branch NAME] [--kb KB]
     uv run scripts/link.py scan KB_NAME [--apply] [--kb KB]        find links by equal keys: tickets, wiki pages, design frames
     uv run scripts/link.py none KB_NAME KEY --reason WHY [--kb KB]  answer a gap of the scan: none of these are the same
     uv run scripts/link.py list [--kb KB]                          each link and what it leads to now
     uv run scripts/link.py remove NODE KB_NAME ITEM --reason TEXT [--kb KB]

A link is stored in one knowledge base only; the other one is read and never changed. KB_NAME is a name on your list
(peers.py list). A removed link is a deleted row like any other: restore.py brings it back."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.peer_folder import PeerFolders  # noqa: E402
from kagkit.adapters.peers import id_of  # noqa: E402
from kagkit.adapters.seen_kbs import repository_of  # noqa: E402
from kagkit.application.links_uc import Kept, add_link, all_states, find_items, remove_link  # noqa: E402
from kagkit.application.link_scan_uc import answer_none, open_gaps, scan_links  # noqa: E402
from kagkit.domain.disclosure import RESERVED, claims  # noqa: E402
from kagkit.domain.link_scan import IN_ADDRESS, NO_SITE, SEVERAL, Keyed, sites_of  # noqa: E402
from kagkit.domain.links import RELATIONS, REFERS_TO, quoted, stored_address  # noqa: E402
from kagkit.domain.model import DriftStatus  # noqa: E402
from kagkit.domain.peer_items import PeerReading  # noqa: E402
from kagkit.domain.peers import PRIVATE, problem_with  # noqa: E402
from kagkit.domain.redaction import mask_values  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, kb_or_exit, load_kb_context  # noqa: E402

SHORT = [rel.removeprefix(RESERVED) for rel in RELATIONS]


def _named(folders: PeerFolders, name: str) -> PeerReading:
    """A KB of the user's list and of no other place: only there does it say what is trusted."""
    return folders.read(id_of(kb_or_exit("link", f"@{name}").label))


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


def _wrong(args: argparse.Namespace) -> str:
    if args.name and (problem := problem_with("name", args.name)):
        return f"--as: {problem}"
    if args.command == "scan":
        return "" if args.limit > 0 else "--limit is at least 1"
    if not all(map(stored_address, args.address)):
        return "--address takes the https or ssh address of a repository on a server that teammates can reach, not a folder or a short name of this computer"
    if args.branch and (not re.fullmatch(r"[\w.][\w./-]*", args.branch) or ".." in args.branch):
        return "--branch is no name of a branch"
    return ""


_WHY = {
    SEVERAL: "more than one item holds this key. Which are the same",
    NO_SITE: "for one of them nobody can tell which site gave the key. Are they the same",
    IN_ADDRESS: "one of them has the key only in its address. Are they the same",
}


def _side(items: tuple[Keyed, ...]) -> str:
    return ", ".join(quoted(k.id) for k in items[:5]) + (f" and {len(items) - 5} more" if len(items) > 5 else "")


def _scan(ctx: KBContext, args: argparse.Namespace, peer: str) -> int:
    reading = _named(ctx.folders, peer)
    address, folder = repository_of(Path(reading.peer.path)) if reading.peer.path else ("", None)
    done = scan_links(
        ctx.codec, str(ctx.dump_dir), ctx.pack, reading, me=ctx.cfg.identity, fs=ctx.fs, kb_dir=str(ctx.kb_dir),
        name=args.name, kept=Kept(address, folder), stored_as=ctx.cfg.codec, apply=args.apply,
    )
    if done.error:
        print(f"FAIL link scan {done.error}", file=sys.stderr)
        return 1
    would = "" if done.applied else "would "
    lines = {
        "link": [f"{m.id} -> {peer} {quoted(t.id)} ({t.kind} {quoted(m.value)} at {quoted(m.site)})" for m, t in done.added],
        "update": [f"{m.id} -> {peer} {quoted(t.id)} (it says something else there now)" for m, t in done.updated],
        "remove": [f"{x.node} -> {x.kb} {quoted(x.item)} (no longer the one item on each side with an equal key)" for x in done.removed],
    }
    for word, found in lines.items():
        for line in found[: args.limit]:
            print(f"{would}{word} {line}")
        if len(found) > args.limit:
            print(f"  {len(found) - args.limit} more to {word}; --limit {len(found)} shows all")
    for gap in done.gaps[: args.limit]:
        why = _WHY.get(gap.why) or (
            f"equal at {quoted(sites_of(gap.mine))} and {quoted(sites_of(gap.theirs))}"
            + (f", as {gap.keys - 1} more key(s) are" if gap.keys > 1 else "") + ". Are the two sites one system")
        print(f"gap {gap.kind} {quoted(gap.value)}: here {_side(gap.mine)}; in {peer} {_side(gap.theirs)}: {why}, or none?")
    if len(done.gaps) > args.limit:
        print(f"  {len(done.gaps) - args.limit} more gap(s); --limit {len(done.gaps)} shows all")
    if done.gaps:
        print(f"answer a gap with: uv run scripts/link.py add <item here> {peer} <item there> --rel same_as")
        print(f"or, when none is the same: uv run scripts/link.py none {peer} <key> --reason <why>")
    if done.older:
        print(f"note: {done.older} link(s) were left alone: the copy of {peer} here is older than the one they were made from")
    counts = f"{len(done.added)} to link, {len(done.updated)} to update, {len(done.removed)} to remove, {len(done.gaps)} gap(s)"
    if not done.applied:
        print(f"ok link scan preview: {counts}; nothing was written, the same command with --apply does it")
        return 0
    if done.added or done.updated:
        print("these links count only after a review: uv run scripts/review.py next --row-key '<edge>', then review.py add and promote.py")
    print(f"ok link scan {counts.replace(' to ', ' ')}; run build.py next")
    return 0


def _none(ctx: KBContext, args: argparse.Namespace, peer: str) -> int:
    reading = _named(ctx.folders, peer)
    address, folder = repository_of(Path(reading.peer.path)) if reading.peer.path else ("", None)
    done = answer_none(
        ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.clock, reading, me=ctx.cfg.identity, fs=ctx.fs, kb_dir=str(ctx.kb_dir), value=args.value,
        reason=args.reason, ask_again=args.ask_again, name=args.name, kept=Kept(address, folder), stored_as=ctx.cfg.codec,
    )
    if done.error:
        print(f"FAIL link none {done.error}", file=sys.stderr)
        return 1
    for mine, theirs in done.pairs:
        print(f"not the same: {mine} and {peer} {quoted(theirs)}")
    if done.named:
        print(f"no scan links these or asks about them again; if two are the same after all: uv run scripts/restore.py '{done.named[0]}' --apply")
    for kind, here, there in done.sites:
        print(f"{'asked again' if args.ask_again else 'two systems'}: {quoted(here)} and {quoted(there)}, for every {kind}")
    if done.sites and not args.ask_again:
        print(f"if they are one after all: uv run scripts/link.py none {peer} {quoted(args.value)} --ask-again")
    print(f"ok link none {len(done.pairs)} pair(s), {len(done.sites)} pair(s) of sites; run build.py next")
    return 0


def _listed_id(name: str) -> str:
    try:
        return id_of(name)
    except ValueError:  # the list cannot be used, but the name may be the one stored here
        return ""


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
    add.add_argument("--rel", default=REFERS_TO.removeprefix(RESERVED), choices=SHORT, help="same_as: both are about the same thing")
    add.add_argument("--as", dest="name", default="", metavar="NAME", help="what this KB calls the other one, when its own name is taken here")
    add.add_argument("--address", action="append", default=[], metavar="URL",
                     help="where a teammate can fetch the other KB (https or ssh); may be given again; else the origin of its repository")
    add.add_argument("--branch", help="the branch it lies on, when that is not the one the server gives by itself")
    remove.add_argument("--reason", required=True, help="why; it is kept with the deletion")
    listing = commands.add_parser("list", help="each link and what it leads to now")
    scan = commands.add_parser("scan", help="find links by equal keys of tickets, wiki pages and design frames; shows them, --apply stores them")
    scan.add_argument("peer", help="name on your list (peers.py list)")
    scan.add_argument("--apply", action="store_true", help="store the links; without this only a preview")
    scan.add_argument("--as", dest="name", default="", metavar="NAME", help="what this KB calls the other one, when its own name is taken here")
    scan.add_argument("--limit", type=int, default=20, metavar="N", help="show at most N of each (20); all are counted")
    none = commands.add_parser("none", help="answer a gap of the scan: none of its items are the same, or its two sites are two systems")
    none.add_argument("peer", help="name on your list (peers.py list)")
    none.add_argument("value", metavar="key", help="the key that the gap names, such as PAY-12")
    why = none.add_mutually_exclusive_group(required=True)
    why.add_argument("--reason", default="", help="why; it is kept with the answer")
    why.add_argument("--ask-again", action="store_true", help="take back the answer that two sites are two systems")
    none.add_argument("--as", dest="name", default="", metavar="NAME", help="what this KB calls the other one, when its own name is taken here")
    for command in (add, remove, listing, scan, none):
        add_kb_option(command)
    args = parser.parse_args(argv)
    peer = getattr(args, "peer", "").removeprefix("@")
    if args.command == "find":
        return _find(peer, args.words)
    if args.command in ("add", "scan") and (wrong := _wrong(args)):
        print(f"FAIL link {args.command} {wrong}", file=sys.stderr)
        return 1
    try:
        ctx = load_kb_context(args.kb, sources="skip")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL link {args.command} {exc}", file=sys.stderr)
        return 1
    dumps = str(ctx.dump_dir)
    stored = claims(ctx.codec.read(dumps).table("source"))
    if args.command == "list":
        states = all_states(ctx.codec.read(dumps), ctx.folders)
        for state in states:
            link, why = state.link, state.why
            print(f"{state.status} {link.node} --{link.rel}--> {state.kb} {quoted(link.item)} \"{quoted(link.name)}\"{f' ({why})' if why else ''}")
        for kb_id, number in open_gaps(ctx.fs, str(ctx.kb_dir)).items():
            name = next((n for n, who in stored.items() if who[0] == kb_id), "") or ctx.folders.read(kb_id).peer.name or "a knowledge base that is not on your list"
            print(f"{number} gap(s) with {name} since the last scan; link.py scan shows them")
        print(f"ok link list {len(states)}")
        return 1 if any(x.link.mixed_up or x.status in (DriftStatus.CHANGED.value, DriftStatus.GONE.value) for x in states) else 0
    if args.command == "scan":
        return _scan(ctx, args, peer)
    if args.command == "none":
        return _none(ctx, args, peer)
    if args.command == "remove":
        res = remove_link(ctx.codec, dumps, ctx.pack, ctx.clock, node=args.node, kb=peer, item_id=args.item, reason=args.reason, kb_id=_listed_id(peer))
    else:
        reading = _named(ctx.folders, peer)
        first = reading.peer.id not in {who[0] for who in stored.values()}
        address, folder = repository_of(Path(reading.peer.path)) if reading.peer.path else ("", None)
        res = add_link(
            ctx.codec, dumps, ctx.pack, reading, node=args.node, item_id=args.item, rel=RESERVED + args.rel, itself=ctx.cfg.identity.id,
            name=args.name, kept=Kept(address, folder, tuple(map(stored_address, args.address)), args.branch), stored_as=ctx.cfg.codec,
        )
        if res.ok and first and reading.peer.visibility == PRIVATE == ctx.cfg.identity.visibility:
            print(f"note: both knowledge bases are private. Whoever can read this one will see the name of the linked item of {peer}")
        if res.ok and first and not (address or args.address):
            print(f"note: no address is stored for {peer}, so teammates cannot fetch it. Give one: the same command with --address <https or ssh address>")
    if not res.ok:
        print(f"FAIL link {args.command} {res.error}", file=sys.stderr)
        return 1
    if args.command == "remove":
        print("\n".join(f"deleted {key}; uv run scripts/restore.py '{key}' brings it back" for key in res.keys))
        purge = " ".join(f"'{key}'" for key in res.keys)
        print(f"for that the item and the name of {peer} stay stored here; to take them out for good, after which this link cannot be added again: uv run scripts/delete.py --purge {purge} --apply")
    said = "" if res.applied else " (it says that already)"
    print(f"ok link {args.command} {args.node} -> {peer} {quoted(args.item)}{said}; run build.py next")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
