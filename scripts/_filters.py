"""The options that filter a search, the same for query.py and answer.py."""

from __future__ import annotations

import argparse
import re
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

from kagkit.domain.asked_dates import Calendar
from kagkit.domain.filters import REVIEWED, STATES, FilterError, Page, Where, read_page, read_where
from kagkit.domain.model import CONFIDENCE_VALUES
from kagkit.domain.pack_schema import Pack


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
    group.add_argument("--tz", metavar="ZONE", default=None, help="Whose days are meant, such as Asia/Seoul or +09:00 (default: timezone under [kb] in kb.toml, else this computer's)")
    group.add_argument("--include-unknown", action="store_true", help="List rows without a value for a field or date that is asked for too, marked")
    group.add_argument("--sort", metavar="FIELD", default=None, help="rank (for a question), created, updated or an attribute of the pack; rows without a value come last. Without a question: updated")
    direction = group.add_mutually_exclusive_group()
    direction.add_argument("--desc", action="store_true", help="Highest first")
    direction.add_argument("--asc", action="store_true", help="Lowest first, which is the default for an attribute; created and updated start with the newest")
    group.add_argument("--limit", type=int, default=None, help="Rows on a page (default 20 with a filter)")
    group.add_argument("--after", metavar="ID", default=None, help="The next page: what comes behind this row")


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
