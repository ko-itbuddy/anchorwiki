"""The options that filter a search, the same for query.py and answer.py."""

from __future__ import annotations

import argparse

from kagkit.domain.filters import REVIEWED, STATES, Where, read_where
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


def where_of(args: argparse.Namespace, pack: Pack) -> Where:
    return read_where(
        pack, types=args.type, sources=args.source, confidence=args.confidence, reviewed=args.reviewed,
        state=args.state, in_force=args.in_force, conditions=args.where,
    )
