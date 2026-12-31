"""The options that filter a search, the same for query.py and answer.py."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from gungye_wiki.application.deleted_list_uc import DeletedList, page_of_deleted
from gungye_wiki.application.findings import Made
from gungye_wiki.application.view_uc import CheckedView
from gungye_wiki.application.removal_uc import list_deletions
from gungye_wiki.domain.asked_dates import Calendar
from gungye_wiki.domain.filters import REVIEWED, STATES, FilterError, Page, Where, read_page, read_where
from gungye_wiki.domain.logical_form import QueryPlan, parse_plan
from gungye_wiki.domain.model import CONFIDENCE_VALUES
from gungye_wiki.domain.pack_schema import CATEGORIES, Pack
from gungye_wiki.domain.row_time import shown
from gungye_wiki.domain.shown_groups import GroupList, list_of
from gungye_wiki.domain.told import NEXT_IN_JSON, cell, cell_code, in_text, option_in_text, to_copy
from gungye_wiki.ports.protocols import KnowledgeStore
from scripts._wiring import KBContext, make_records, named_row


def add_relations_option(parser: argparse.ArgumentParser) -> None:
    """No filter: it says what else the answer holds, so it stands with the options of the commands that answer."""
    parser.add_argument("--relations", action="store_true", help="With --json: `relations` has the relations of every item of the answer: kind, direction, id of the other end and place of the evidence")


def add_filter_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("filters", "only rows that match are found; all options must hold, values joined by a comma are alternatives")
    group.add_argument("--type", metavar="T[,T]", default=None, help="Node types of the pack")
    group.add_argument("--category", "--only", dest="category", metavar="CAT[,CAT]", default=None, help=f"Top-level categories across packs: {' | '.join(CATEGORIES)}")
    group.add_argument("--exclude-category", metavar="CAT[,CAT]", default=None, help=f"Exclude top-level categories: {' | '.join(CATEGORIES)}")
    group.add_argument("--source", metavar="NAME[,NAME]", default=None, help="Rows with evidence in this source, and passages of it")
    group.add_argument("--exclude-source", metavar="NAME[,NAME]", default=None, help="Exclude rows with evidence in this source, and passages of it")
    group.add_argument("--confidence", metavar="GRADE", default=None, help=" | ".join(CONFIDENCE_VALUES))
    group.add_argument("--reviewed", metavar="HOW", default=None, help=f"The latest review that counts: {' | '.join(REVIEWED)}")
    group.add_argument("--state", metavar="STATE", default=None, help=f"Decisions, as they stand now: {' | '.join(STATES)}")
    group.add_argument("--group", metavar="KEY", default=None, help="Rows of one calculated group (scripts/group.py): its key, its id, or its label")
    group.add_argument("--in-force", action="store_true", help="Decisions that are valid and whose evidence still says so")
    group.add_argument(
        "--where", metavar='"FIELD OP VALUE"', action="append", default=[],
        help='An attribute of the pack, with = != < <= > >= ~ (contains) or "in a,b"; may be given more than once',
    )
    for field, does in (("created", "were written down"), ("updated", "or whose evidence last changed")):
        for way, side in (("since", "from D on"), ("until", "up to the end of D")):
            names = [f"--{field}-{way}", *([f"--{way}"] if field == "updated" else [])]  # the plain word means the date of the original
            group.add_argument(*names, metavar="D", default=None, help=f"Rows that {does} {side}: 2026-12-01, 2026-12, today, 7d, 2w, 3m, 1y, last-week, this-month, 지난주, ...")
    group.add_argument("--deleted", action="store_true", help="List what was deleted, when and why, instead of rows; goes with --tz, --limit and --after only")
    for way, side in (("since", "from D on"), ("until", "up to the end of D")):
        group.add_argument(f"--deleted-{way}", metavar="D", default=None, help=f"The same, only what was deleted {side}")
    group.add_argument("--group-of", metavar="ID", default=None, help="List what is grouped together with this row, or all of this group; calculated and no evidence; goes with --limit, --after and --include-stale only")
    group.add_argument("--tz", metavar="ZONE", default=None, help="Whose days are meant, such as Asia/Seoul, +09:00 or, with =, --tz=-10:00 (default: timezone under [kb] in kb.toml, else this computer's)")
    group.add_argument("--include-unknown", action="store_true", help="List rows without a value for a field or date that is asked for too, marked")
    group.add_argument("--sort", metavar="FIELD", default=None, help="rank (for a question), created, updated or an attribute of the pack; rows without a value come last. Without a question: updated")
    direction = group.add_mutually_exclusive_group()
    direction.add_argument("--desc", action="store_true", help="Highest first")
    direction.add_argument("--asc", action="store_true", help="Lowest first, which is the default for an attribute; created and updated start with the newest")
    group.add_argument("--limit", type=int, default=None, help="Rows on a page (default 20 with a filter)")
    group.add_argument("--after", metavar="ID", default=None, help="The next page: what comes behind this row")


def wants_deleted(args: argparse.Namespace) -> bool:
    return args.deleted or args.deleted_since is not None or args.deleted_until is not None


_CHOOSE = ("question", "plan", "type", "category", "exclude_category", "source", "exclude_source", "confidence", "reviewed", "state", "in_force", "where", "created_since", "created_until",
           "updated_since", "updated_until", "include_unknown", "include_refuted", "sort", "desc", "asc", "group", "relations")
_WIDE_ALLOWED = frozenset({"question", "type", "category", "exclude_category", "source", "exclude_source"})


def _given(args: argparse.Namespace, *names: str) -> list[str]:
    return [name if name == "question" else f"--{name.replace('_', '-')}" for name in names if getattr(args, name)]


class NodesByKey(Mapping[str, Mapping[str, Any]]):
    """Rows of nodes, read by key when one is asked for, and those that stand behind it in `order` in the same statement."""

    AT_ONCE = 200

    def __init__(self, store: KnowledgeStore, order: Sequence[str]) -> None:
        self._store, self._order, self._at = store, order, {node_id: at for at, node_id in reversed(list(enumerate(order)))}
        self._read: dict[str, Mapping[str, Any] | None] = {}

    def __getitem__(self, node_id: str) -> Mapping[str, Any]:
        if node_id not in self._read:
            at = self._at.get(node_id)
            ids = [node_id] if at is None else list(self._order[at:at + self.AT_ONCE])
            self._read |= dict.fromkeys(ids) | {str(n["id"]): n for n in self._store.neighbours(ids, depth=0)[0]}
        if (row := self._read[node_id]) is None:
            raise KeyError(node_id)
        return row

    def __iter__(self) -> Iterator[str]:
        return iter(dict.fromkeys(self._order))

    def __len__(self) -> int:
        return len(self._at)


def groups_of(args: argparse.Namespace, ctx: KBContext, view: CheckedView) -> GroupList:
    """What `--group-of` lists."""
    if args.limit is not None and not 1 <= args.limit <= ctx.pack.max_rows:
        raise FilterError(f"--limit goes from 1 to {ctx.pack.max_rows}, the row budget of the pack; use --after <next> for the next page")
    order: list[str] = []
    if view.groups:
        inside = view.groups.of(args.group_of) or [g for g in (view.groups.named(args.group_of),) if g]
        order = [m for g in inside for m in view.groups.members[g]]
    nodes = NodesByKey(view.full, order)
    def status_of(node_id: str) -> str | None:
        found = view.stale.get(f"node:{node_id}")
        return found[0]["status"] if found else None

    view.stale.read(f"node:{m}" for m in order)
    status = Made(status_of)
    return list_of(
        view.groups, ctx.cfg.grouper, args.group_of, nodes, status,
        include_stale=args.include_stale, limit=args.limit or min(20, ctx.pack.max_rows), after=args.after or "")


def as_of_today(args: argparse.Namespace, ctx: KBContext, view: Any) -> bool:
    """Puts the names of today where `--group-of` and `--after` give former ones. False: one can mean more than one row, which
    are listed."""
    if wants_deleted(args):
        return True
    for name in ("group_of", "after"):
        given = getattr(args, name)
        if given and NodesByKey(view.full, []).get(given) is None:
            if (now := named_row(ctx, given)) is None:
                return False
            setattr(args, name, now)
    return True


def wants_groups(args: argparse.Namespace) -> bool:
    if args.group_of is None:
        return False
    if given := _given(args, *_CHOOSE, "tz"):
        raise FilterError(f"--group-of lists a calculated group; it takes --limit, --after and --include-stale, and not {', '.join(given)}")
    return True


def search_of(args: argparse.Namespace, ctx: KBContext) -> tuple[bool, bool, Where, Page | None]:
    """(a calculated group is listed, the places of a subject are asked, the filter, the page), as the options of a command ask."""
    if args.relations and getattr(args, "fmt", None) != "json":  # they stand in no text output
        raise FilterError("--relations goes with --json (answer.py: --format json)")
    listing = wants_groups(args)
    wide = "wide" in vars(args) and wants_wide(args, ctx)
    where = where_of(args, ctx.pack, ctx.cfg.timezone, ctx.clock.now())
    page = None if listing or wide else page_of(args, ctx.pack, where)
    if not listing and not args.question and not args.plan and not where:
        raise FilterError("without a question a filter is needed, such as --type")
    return listing, wide, where, page


def plan_of(args: argparse.Namespace, pack: Pack) -> QueryPlan | None:
    """The plan of the file of `--plan`."""
    return parse_plan(json.loads(Path(args.plan).read_text(encoding="utf-8")), max_steps=pack.max_steps) if args.plan else None


def wants_wide(args: argparse.Namespace, ctx: KBContext) -> bool:
    """Whether `--global` or `--quick` is asked for, with nothing beside it that it would not heed."""
    if not args.wide and not args.quick:
        if args.global_words is not None or args.global_sql is not None:
            raise FilterError("--global-words and --global-sql go with --global")
        return False
    if given := _given(args, *(c for c in _CHOOSE if c not in _WIDE_ALLOWED), "group_of", "after", "tz"):
        raise FilterError(f"{'--global' if args.wide else '--quick'} takes a question, --category/--only, --exclude-category, --type, --source, --exclude-source, --global-words, --global-sql, --limit and --include-stale, and not {', '.join(given)}")
    if not (args.question or "").strip():
        raise FilterError(f"{'--global' if args.wide else '--quick'} needs a question")
    if args.global_sql is not None and not args.wide:
        raise FilterError("--global-sql goes with --global")
    if args.limit is not None and not 1 <= args.limit <= ctx.pack.max_rows:
        raise FilterError(f"--limit goes from 1 to {ctx.pack.max_rows}, the row budget of the pack")
    return True


def deleted_of(args: argparse.Namespace, ctx: KBContext) -> DeletedList:
    """What was deleted. Nothing that chooses live rows goes with it."""
    if given := _given(args, *_CHOOSE, "group_of", "include_stale"):
        raise FilterError(f"--deleted lists deletions, not rows; it takes --deleted-since, --deleted-until, --tz, --limit and --after, and not {', '.join(given)}")
    return page_of_deleted(
        list_deletions(ctx.codec, str(ctx.dump_dir), make_records(ctx.dump_dir)), calendar_of(args.tz, ctx.cfg.timezone, ctx.clock.now()),
        {"since": args.deleted_since, "until": args.deleted_until}, args.limit, args.after, ctx.pack.max_rows)


def _zone(args: argparse.Namespace, ctx: KBContext) -> tzinfo | None:
    name = args.tz or ctx.cfg.timezone
    return zone_of(name) if name else None


def deleted_text(found: DeletedList, args: argparse.Namespace, ctx: KBContext) -> str:
    zone = _zone(args, ctx)
    lines = [f"[deleted] {len(found.items)} of {found.total} deletion(s), the newest first{''.join(f'; {a}' for a in found.asked)}"]
    for one in found.items:
        label, more = f": {in_text(one['label'])}" if one["label"] else "", f", {one['with_it']} row(s) went with it" if one["with_it"] else ""
        lines.append(f"  - {in_text(one['row_key'])}{label} — {shown(one['deleted_at'], zone) if one['deleted_at'] else 'unknown day'}; {one['state']}{more}; reason: {in_text(one['reason']) if one['reason'] else 'none is kept'}")
    if found.undated:
        lines.append(f"{found.undated} more without a known day")
    if found.next:
        lines.append(f"next page: {option_in_text('--after', found.next, NEXT_IN_JSON)}")
    return "\n".join(" ".join(line.splitlines()) for line in lines)  # a reason with a line end forges no line


def deleted_table(found: DeletedList, args: argparse.Namespace, ctx: KBContext) -> str:
    zone = _zone(args, ctx)

    states = {"restorable": "되살릴 수 있음", "purged": "본문까지 지움"}
    lines = [f"## 지운 항목 {found.total}건" + (f" 중 {len(found.items)}건" if len(found.items) < found.total else ""), ""]
    lines += [f"- 조건: {cell(a)}" for a in found.asked]
    if found.items:
        lines += ["", "| 지운 시각 | 항목 | 이름 | 이유 | 함께 지운 행 | 상태 |", "|---|---|---|---|---|---|"]
        lines += [
            f"| {cell(shown(one['deleted_at'], zone) if one['deleted_at'] else '모름')} | `{cell_code(one['row_key'])}` | {cell(one['label'] or '-')} | {cell(one['reason'] or '-')} "
            f"| {one['with_it']} | {cell(states.get(one['state'], one['state']))} |" for one in found.items]
    if found.undated:
        lines += ["", f"지운 날을 몰라서 뺀 항목이 {found.undated}건 있습니다."]
    if found.next:
        lines += ["", f"다음 쪽: {to_copy('--after', found.next, 'JSON 답의 next 값 다음부터')}"]
    return "\n".join(lines)


def page_of(args: argparse.Namespace, pack: Pack, where: Where) -> Page | None:
    if args.sort is None and args.limit is None and args.after is None and not args.desc:
        return None
    return read_page(pack, where, sort=args.sort, desc=args.desc, limit=args.limit, after=args.after, asc=args.asc)


def zone_of(name: str) -> tzinfo:
    if found := re.fullmatch(r"([+-])(\d\d):(\d\d)", name):
        minutes = int(found[2]) * 60 + int(found[3])
        if minutes < 24 * 60:
            return timezone(timedelta(minutes=-minutes if found[1] == "-" else minutes))
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, LookupError):  # Windows has no list of zones
        raise FilterError(f"this computer does not know the time zone {in_text(repr(name))}; give an offset such as +09:00") from None


def calendar_of(asked: str | None, configured: str, now: datetime) -> Calendar:
    if name := asked or configured:
        zone = zone_of(name)
        return Calendar(now.astimezone(zone), name, lambda moment: moment.replace(tzinfo=zone))
    here = now.astimezone()  # a day of last summer has the offset of last summer, so each one is asked for
    return Calendar(here, here.isoformat()[-6:], lambda moment: moment.astimezone())


def where_of(args: argparse.Namespace, pack: Pack, configured: str, now: datetime) -> Where:
    return read_where(
        pack, types=args.type, sources=args.source, confidence=args.confidence, reviewed=args.reviewed,
        state=args.state, in_force=args.in_force, conditions=args.where, include_unknown=args.include_unknown,
        calendar=calendar_of(args.tz, configured, now),
        times={name: getattr(args, name) for name in ("created_since", "created_until", "updated_since", "updated_until")},
        group=args.group,
        categories=args.category,
        exclude_categories=args.exclude_category,
        exclude_sources=args.exclude_source,
    )
