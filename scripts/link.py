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
import json
import re
import sys
from collections.abc import Callable, Collection, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("link", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.peer_folder import PeerFolders  # noqa: E402
from gungye_wiki.adapters.peers import id_of, read_list  # noqa: E402
from gungye_wiki.adapters.seen_kbs import repository_of  # noqa: E402
from gungye_wiki.application.links_uc import Kept, add_link, all_states, find_items, remove_link  # noqa: E402
from gungye_wiki.application.link_scan_uc import answer_none, open_gaps, scan_links  # noqa: E402
from gungye_wiki.domain.disclosure import PEER_KIND, PEER_SOURCE, RESERVED, claims  # noqa: E402
from gungye_wiki.domain.link_scan import IN_ADDRESS, NO_SITE, SEVERAL, Keyed, sites_of  # noqa: E402
from gungye_wiki.domain.links import ID_LIMIT, RELATIONS, REFERS_TO, in_quotes, links_of, stored_address  # noqa: E402
from gungye_wiki.domain.model import DriftStatus  # noqa: E402
from gungye_wiki.domain.peer_items import NAME_LIMIT, PeerReading, quoted as shown_words  # noqa: E402
from gungye_wiki.domain.peers import PRIVATE, problem_with  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import told  # noqa: E402
from scripts import context_pack  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, kb_or_exit, load_kb_context, named_row  # noqa: E402

SHORT = [rel.removeprefix(RESERVED) for rel in RELATIONS]


def words_of(text: str, limit: int = NAME_LIMIT) -> str:
    """Words of a knowledge base in a line of ours, where they can give no grade."""
    return told(shown_words(text, limit))


def our_id(text: str) -> str:
    """In full: a command takes it from what is printed."""
    return words_of(text, len(text))


def their_id(text: str) -> str:
    """In full as far as it can be linked."""
    return words_of(text, ID_LIMIT)


def _named(folders: PeerFolders, name: str) -> PeerReading:
    """A KB of the user's list and of no other place: only there does it say what is trusted."""
    return folders.read(id_of(kb_or_exit("link", f"@{name}", reads=True).label))


def _find(name: str, words: list[str]) -> int:
    reading = _named(PeerFolders(), name)
    if reading.peer.problem:
        print(f"FAIL link find {name} was not read: {reading.peer.problem}", file=sys.stderr)
        return 1
    found, total = find_items(reading, words)
    for item in found:
        print(f"{their_id(item.id)} ({words_of(item.type, 60)}) \"{in_quotes(mask_values(shown_words(item.label)))}\"{' [refuted there]' if item.refuted else ''}")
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


def _side(items: tuple[Keyed, ...], shown: Callable[[str], str]) -> str:
    return ", ".join(shown(k.id) for k in items[:5]) + (f" and {len(items) - 5} more" if len(items) > 5 else "")


def _scan(ctx: KBContext, args: argparse.Namespace, peer: str) -> int:
    reading = _named(ctx.folders, peer)
    address, folder = repository_of(Path(reading.peer.path)) if reading.peer.path else ("", None)
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        before = {str(s["name"]) for s in unit.find("source")}
    done = scan_links(
        ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, reading, me=ctx.cfg.identity, fs=ctx.fs, kb_dir=str(ctx.kb_dir),
        name=args.name, kept=Kept(address, folder), apply=args.apply,
    )
    if done.error:
        print(f"FAIL link scan {done.error}", file=sys.stderr)
        return 1
    would = "" if done.applied else "would "
    lines = {
        "link": [f"{our_id(m.id)} -> {peer} {their_id(t.id)} ({t.kind} {words_of(m.value)} at {words_of(m.site)})" for m, t in done.added],
        "update": [f"{our_id(m.id)} -> {peer} {their_id(t.id)} (it says something else there now)" for m, t in done.updated],
        "remove": [f"{our_id(x.node)} -> {words_of(x.kb)} {their_id(x.item)} (no longer the one item on each side with an equal key)" for x in done.removed],
    }
    for word, found in lines.items():
        for line in found[: args.limit]:
            print(f"{would}{word} {line}")
        if len(found) > args.limit:
            print(f"  {len(found) - args.limit} more to {word}; --limit {len(found)} shows all")
    for gap in done.gaps[: args.limit]:
        why = _WHY.get(gap.why) or (
            f"equal at {words_of(sites_of(gap.mine))} and {words_of(sites_of(gap.theirs))}"
            + (f", as {gap.keys - 1} more key(s) are" if gap.keys > 1 else "") + ". Are the two sites one system")
        print(f"gap {gap.kind} {words_of(gap.value)}: here {_side(gap.mine, our_id)}; in {peer} {_side(gap.theirs, their_id)}: {why}, or none?")
    if len(done.gaps) > args.limit:
        print(f"  {len(done.gaps) - args.limit} more gap(s); --limit {len(done.gaps)} shows all")
    if done.gaps:
        print(f"answer a gap with: uv run scripts/link.py add <item here> {quoted(peer)} <item there> --rel same_as")
        print(f"or, when none is the same: uv run scripts/link.py none {quoted(peer)} <key> --reason <why>")
    if done.unfit:
        print(f"note: {done.unfit} item(s) of {peer} with such a key were left out: their ids are too long or cannot be shown")
    if done.older:
        print(f"note: {done.older} link(s) were left alone: the copy of {peer} here is older than the one they were made from")
    counts = f"{len(done.added)} to link, {len(done.updated)} to update, {len(done.removed)} to remove, {len(done.gaps)} gap(s)"
    if not done.applied:
        print(f"ok link scan preview: {counts}; nothing was written, the same command with --apply does it")
        return 0
    _place_note(ctx, peer, before)
    if done.added or done.updated:
        print("these links count only after a review: uv run scripts/review.py next --row-key '<edge>', then review.py add and promote.py")
    print(f"ok link scan {counts.replace(' to ', ' ')}; run build.py next")
    return 0


def _listed_names() -> dict[str, str]:
    """Id -> name on the user's list; without a usable list only the names stored here are known."""
    try:
        return {kb.id: kb.name for kb in read_list()}
    except ValueError:
        return {}


def _place_note(ctx: KBContext, peer: str, before: Collection[str]) -> None:
    """What of this other KB's repository now stands in a KB that others may read. Its own word that it is public says nothing of that address."""
    if ctx.cfg.identity.visibility == PRIVATE:
        return
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        stored = unit.find("source")
    for row in stored:
        if row["kind"] == PEER_KIND and row["name"] not in before and (place := json.loads(row["settings_json"])).get("addresses"):
            inside = f", folder {words_of(place['folder'])}" if place.get("folder") else ""
            print(f"note: this knowledge base now says where {peer} can be fetched: {', '.join(map(words_of, place['addresses']))}{inside}. "
                  f"Whoever can read it sees that. If they may not, do not commit this")


def _none(ctx: KBContext, args: argparse.Namespace, peer: str) -> int:
    reading = _named(ctx.folders, peer)
    address, folder = repository_of(Path(reading.peer.path)) if reading.peer.path else ("", None)
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        before = {str(s["name"]) for s in unit.find("source")}
    done = answer_none(
        ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, ctx.clock, reading, me=ctx.cfg.identity, fs=ctx.fs, kb_dir=str(ctx.kb_dir), value=args.value,
        reason=args.reason, ask_again=args.ask_again, name=args.name, kept=Kept(address, folder),
    )
    if done.error:
        print(f"FAIL link none {done.error}", file=sys.stderr)
        return 1
    for mine, theirs in done.pairs:
        print(f"not the same: {our_id(mine)} and {peer} {their_id(theirs)}")
    if done.named:
        print(f"no scan links these or asks about them again; if two are the same after all: uv run scripts/restore.py {quoted(done.named[0])} --apply{in_powershell(done.named[0])}")
    for kind, here, there in done.sites:
        print(f"{'asked again' if args.ask_again else 'two systems'}: {words_of(here)} and {words_of(there)}, for every {kind}")
    if done.sites and not args.ask_again:
        print(f"if they are one after all: uv run scripts/link.py none {quoted(peer)} {quoted(args.value)} --ask-again{in_powershell(args.value)}")
    _place_note(ctx, peer, before)
    print(f"ok link none {len(done.pairs)} pair(s), {len(done.sites)} pair(s) of sites; run build.py next")
    return 0


def _listed_id(name: str) -> str:
    try:
        return id_of(name)
    except ValueError:  # the list cannot be used, but the name may be the one stored here
        return ""


def _tell_removed(keys: Sequence[str], peer: str) -> None:
    print("\n".join(f"deleted {our_id(key)}; uv run scripts/restore.py {quoted(key)}{in_powershell(key)} brings it back" for key in keys))
    purge = " ".join(quoted(key) for key in keys)
    print(f"for that the name of the item and its address stay stored here. This takes them out, after which this link cannot be added again; "
          f"the id of the item and what {peer} is called here stay for good, as the key of the deletion{in_powershell(*keys)}: uv run scripts/delete.py --purge {purge} --apply")


def _failed(command: str, error: str) -> int:
    print(f"FAIL link {command} {error}", file=sys.stderr)
    return 1


def _options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Links from an item of this knowledge base to one of another.")
    commands = parser.add_subparsers(dest="command", required=True)
    context_pack.add_options(commands.add_parser("handoff", help="pack task context as portable KB links"))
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
    reasons = none.add_mutually_exclusive_group(required=True)
    reasons.add_argument("--reason", default="", help="why; it is kept with the answer")
    reasons.add_argument("--ask-again", action="store_true", help="take back the answer that two sites are two systems")
    none.add_argument("--as", dest="name", default="", metavar="NAME", help="what this KB calls the other one, when its own name is taken here")
    for command in (add, remove, listing, scan, none):
        add_kb_option(command)
    return parser


@closes_snapshots("link")
def main(argv: list[str] | None = None) -> int:
    args = _options().parse_args(argv)
    if args.command == "handoff":
        return context_pack.run(args)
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
    if args.command in ("add", "remove"):
        if (node := named_row(ctx, args.node, ("link.py", argv))) is None:
            return 2
        args.node = node
    dumps = str(ctx.dump_dir)
    with ctx.codec.look(dumps, "source") as unit:
        stored = claims(unit.find("source"))
    if args.command == "list":
        with ctx.codec.look(dumps) as unit:
            rows = unit.everything()
            readable = ctx.peers.readable(rows) if ctx.peers else rows
            states, open_links = all_states(readable, ctx.folders), {x.row_key for x in links_of(readable)}
            closed = [x for x in links_of(rows) if x.row_key not in open_links]
            for link in closed:  # only what is stored here anyway, and nothing of how it is there now
                print(f"closed {words_of(link.row_key, 1000)}: this knowledge base may not name {words_of(link.kb)} any more (check.py says why); link.py remove takes it away")
            for state in states:
                link, why = state.link, state.why
                print(f"{state.status} {our_id(link.node)} --{link.rel}--> {words_of(state.kb)} {their_id(link.item)} \"{in_quotes(shown_words(link.name))}\"{f' ({words_of(why, 500)})' if why else ''}")
            names = _listed_names() | {who[0]: name for name, who in claims(readable.table("source")).items()}
            for kb_id, number in open_gaps(ctx.fs, str(ctx.kb_dir), names).items():
                print(f"{number} gap(s) with {words_of(names[kb_id])} since the last scan; link.py scan shows them")
            print(f"ok link list {len(states) + len(closed)}")
            return 1 if closed or any(x.link.mixed_up or x.status in (DriftStatus.CHANGED.value, DriftStatus.GONE.value) for x in states) else 0
    if args.command == "scan":
        return _scan(ctx, args, peer)
    if args.command == "none":
        return _none(ctx, args, peer)
    if args.command == "remove":
        gone = remove_link(ctx.codec, dumps, ctx.pack, ctx.clock, node=args.node, kb=peer, item_id=args.item, reason=args.reason, kb_id=_listed_id(peer))
        if not gone.ok:
            return _failed(args.command, gone.error)
        _tell_removed(gone.keys, peer)
        applied = gone.applied
    else:
        reading = _named(ctx.folders, peer)
        first = reading.peer.id not in {who[0] for who in stored.values()}
        address, folder = repository_of(Path(reading.peer.path)) if reading.peer.path else ("", None)
        added = add_link(
            ctx.codec, dumps, ctx.pack, ctx.check_rows, reading, node=args.node, item_id=args.item, rel=RESERVED + args.rel, itself=ctx.cfg.identity.id,
            name=args.name, kept=Kept(address, folder, tuple(map(stored_address, args.address)), args.branch),
        )
        if not added.ok:
            return _failed(args.command, added.error)
        if first and reading.peer.visibility == PRIVATE == ctx.cfg.identity.visibility:
            print(f"note: both knowledge bases are private. Whoever can read this one will see the name of the linked item of {peer}")
        if first:
            _place_note(ctx, peer, {PEER_SOURCE + name for name in stored})
        if first and not (address or args.address):
            print(f"note: no address is stored for {peer}, so teammates cannot fetch it. Give one: the same command with --address <https or ssh address>")
        applied = bool(added.applied)
    said = "" if applied else " (it says that already)"
    print(f"ok link {args.command} {our_id(args.node)} -> {peer} {their_id(args.item)}{said}; run build.py next")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
