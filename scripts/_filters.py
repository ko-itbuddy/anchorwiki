"""The options that filter a search, the same for query.py and answer.py."""

from __future__ import annotations

import argparse
import re
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

from kagkit.application.deleted_list_uc import DeletedList, page_of_deleted
from kagkit.application.removal_uc import TABLE as DELETIONS, list_deletions
from kagkit.domain.asked_dates import Calendar
from kagkit.domain.filters import REVIEWED, STATES, FilterError, Page, Where, read_page, read_where
from kagkit.domain.model import CONFIDENCE_VALUES
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_time import shown
from kagkit.domain.shell_words import in_powershell, quoted  # noqa: E402
from kagkit.domain.told import span, told
from scripts._wiring import KBContext, make_records


def add_filter_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("filters", "only rows that match are found; all options must hold, values joined by a comma are alternatives")
    group.add_argument("--type", metavar="T[,T]", default=None, help="Node types of the pack")
    group.add_argument("--source", metavar="NAME[,NAME]", default=None, help="Rows with evidence in this source")
    group.add_argument("--confidence", metavar="GRADE", default=None, help=" | ".join(CONFIDENCE_VALUES))
    group.add_argument("--reviewed", metavar="HOW", default=None, help=f"The latest review that counts: {' | '.join(REVIEWED)}")
    group.add_argument("--state", metavar="STATE", default=None, help=f"Decisions, as they stand now: {' | '.join(STATES)}")
    group.add_argument("--in-force", action="store_true", help="Decisions that are valid and whose evidence still says so")
    group.add_argument(
        "--where", metavar='"FIELD OP VALUE"', action="append", default=[],
        help='An attribute of the pack, with = != < <= > >= ~ (contains) or "in a,b"; may be given more than once',
    )
    for field, does in (("created", "were written down"), ("updated", "or whose evidence last changed")):
        for way, side in (("since", "from D on"), ("until", "up to the end of D")):
            group.add_argument(f"--{field}-{way}", metavar="D", default=None, help=f"Rows that {does} {side}: 2026-12-01, 2026-12, today, 7d, 2w, 3m, 1y, last-week, this-month, ...")
    group.add_argument("--deleted", action="store_true", help="List what was deleted, when and why, instead of rows; goes with --tz, --limit and --after only")
    for way, side in (("since", "from D on"), ("until", "up to the end of D")):
        group.add_argument(f"--deleted-{way}", metavar="D", default=None, help=f"The same, only what was deleted {side}")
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


def deleted_of(args: argparse.Namespace, ctx: KBContext) -> DeletedList:
    """What was deleted. Nothing that chooses live rows goes with it."""
    others = ("question", "plan", "type", "source", "confidence", "reviewed", "state", "in_force", "where", "created_since", "created_until",
              "updated_since", "updated_until", "include_unknown", "include_stale", "include_refuted", "sort", "desc", "asc")
    if given := [name if name == "question" else f"--{name.replace('_', '-')}" for name in others if getattr(args, name)]:
        raise FilterError(f"--deleted lists deletions, not rows; it takes --deleted-since, --deleted-until, --tz, --limit and --after, and not {', '.join(given)}")
    if DELETIONS not in ctx.codec.tables:
        raise FilterError("this KB has an older format without a place for deletions; `uv run scripts/migrate.py --times --apply` adds it")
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
        label, more = f": {one['label']}" if one["label"] else "", f", {one['with_it']} row(s) went with it" if one["with_it"] else ""
        lines.append(f"  - {told(one['row_key'])}{told(label)} — {shown(one['deleted_at'], zone) if one['deleted_at'] else 'unknown day'}; {one['state']}{more}; reason: {told(one['reason']) if one['reason'] else 'none is kept'}")
    if found.undated:
        lines.append(f"{found.undated} more without a known day")
    if found.next:
        lines.append(f"next page: --after {quoted(found.next)}{in_powershell(found.next)}")
    return "\n".join(" ".join(line.splitlines()) for line in lines)  # a reason with a line end forges no line


def deleted_table(found: DeletedList, args: argparse.Namespace, ctx: KBContext) -> str:
    zone = _zone(args, ctx)

    def cell(text: object) -> str:
        return " ".join(told(text or "-").replace("|", "\\|").split())

    states = {"restorable": "되살릴 수 있음", "purged": "본문까지 지움"}
    lines = [f"## 지운 항목 {found.total}건" + (f" 중 {len(found.items)}건" if len(found.items) < found.total else ""), ""]
    lines += [f"- 조건: {cell(a)}" for a in found.asked]
    if found.items:
        lines += ["", "| 지운 시각 | 항목 | 이름 | 이유 | 함께 지운 행 | 상태 |", "|---|---|---|---|---|---|"]
        lines += [
            f"| {cell(shown(one['deleted_at'], zone) if one['deleted_at'] else '모름')} | `{cell(span(one['row_key']))}` | {cell(one['label'])} | {cell(one['reason'])} "
            f"| {one['with_it']} | {cell(states.get(one['state'], one['state']))} |" for one in found.items]
    if found.undated:
        lines += ["", f"지운 날을 몰라서 뺀 항목이 {found.undated}건 있습니다."]
    if found.next:
        # Copied with its marks, a backtick in the id would end them for a shell, quotes or not; a line end would end them for Markdown.
        odd = "`" in found.next or not found.next.isprintable()
        lines += ["", "다음 쪽: 위 표의 마지막 항목 다음부터. 그 ID 에 명령으로 옮길 수 없는 글자가 있어 명령을 적지 않습니다" if odd
                  else f"다음 쪽: `--after {quoted(found.next)}`{in_powershell(found.next)}"]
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
        raise FilterError(f"this computer does not know the time zone {name!r}; give an offset such as +09:00") from None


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
    )
