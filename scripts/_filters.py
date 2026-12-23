"""The options that filter a search, the same for query.py and answer.py."""

from __future__ import annotations

import argparse

from kagkit.domain.filters import REVIEWED, STATES, Page, Where, read_page, read_where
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
    group.add_argument("--include-unknown", action="store_true", help="List rows without a value for a field of --where too, marked")
    group.add_argument("--sort", metavar="FIELD", default=None, help="rank (for a question) or an attribute of the pack; rows without a value come last")
    direction = group.add_mutually_exclusive_group()
    direction.add_argument("--desc", action="store_true", help="Highest first")
    direction.add_argument("--asc", action="store_true", help="Lowest first, which is the default for an attribute")
    group.add_argument("--limit", type=int, default=None, help="Rows on a page (default 20 with a filter)")
    group.add_argument("--after", metavar="ID", default=None, help="The next page: what comes behind this row")


def page_of(args: argparse.Namespace, pack: Pack, where: Where) -> Page | None:
    if args.sort is None and args.limit is None and args.after is None and not args.desc:
        return None
    return read_page(pack, where, sort=args.sort, desc=args.desc, limit=args.limit, after=args.after)


def where_of(args: argparse.Namespace, pack: Pack) -> Where:
    return read_where(
        pack, types=args.type, sources=args.source, confidence=args.confidence, reviewed=args.reviewed,
        state=args.state, in_force=args.in_force, conditions=args.where, include_unknown=args.include_unknown,
    )
