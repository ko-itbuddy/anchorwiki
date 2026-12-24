"""The relations of a pack that may join two things, each with the row to write."""

from __future__ import annotations

import json

from kagkit.domain.disclosure import RESERVED
from kagkit.domain.pack_schema import TWO_WAY, Pack


def fitting(pack: Pack, one: tuple[str, str], other: tuple[str, str]) -> list[str]:
    """A line for each relation and direction. Both ends are (type, id or type to write in the row)."""
    lines = []
    for name, rel in sorted(pack.rels.items()):
        if name.startswith(RESERVED):
            continue
        ways = [(one, other), (other, one)] if one != other else [(one, other)]
        for (src_type, src), (dst_type, dst) in ways:
            if not rel.allows(src_type, dst_type):
                continue
            meant = pack.meaning(name, src_type, dst_type)
            means = meant.means if meant and meant.means else rel.label_ko
            writer = rel.writer if rel.pairs is None else rel.pairs[src_type, dst_type]
            only = {"tool": " Tools write it; by hand only with --gap.", "tool-only": " Only tools write it."}.get(writer, "")
            two_way = meant is not None and meant.way == TWO_WAY
            row = json.dumps({"src": src, "rel": name, "dst": dst}, ensure_ascii=False)
            lines.append(f"{name}: {means}{', and the other way round' if two_way else ''}.{only} {row}")
            if two_way:
                break
    return lines
