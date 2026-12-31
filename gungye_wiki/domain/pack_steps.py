"""Under which number a knowledge base records the changes of each of its packs.

Every pack begins with `0001`, and the number alone is the key of a recorded change. So one pack of a KB has the
plain numbers, and the changes of the others are `<pack>/<number>`. Which one has the plain numbers is said by
the column `pack` of what is recorded, never by the order in `kb.toml`: somebody may turn the list round.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.domain.model import Rows, row_pk_tuple
from gungye_wiki.domain.pack_schema import MigrationSpec, Pack


def _plain_owner(pack: Pack, recorded: Iterable[Mapping[str, Any]]) -> str:
    """The name of the pack that has the plain numbers, "" when none of the packs has them."""
    rows = list(recorded)
    parts, plain = pack.parts or (pack,), [r for r in rows if "/" not in str(r["version"])]
    if not plain:
        return "" if rows else parts[0].name
    if len(parts) == 1:  # it has them whatever it was called when they were recorded, unless it has other numbers here
        return "" if any(str(r["version"]).startswith(f"{parts[0].name}/") for r in rows) else parts[0].name
    said = {str(r["pack"]) for r in plain}
    if named := [p.name for p in parts if p.name in said]:
        return named[0]
    texts = {(str(r["version"]), str(r["sha256"])) for r in plain}  # a pack that has another name since
    same = [p.name for p in parts if texts <= {(m.version, m.sha256) for m in p.migrations}]
    return same[0] if len(same) == 1 else ""


def numbered(pack: Pack, recorded: Iterable[Mapping[str, Any]]) -> dict[str, tuple[Pack, MigrationSpec]]:
    """Every change of the packs under the number that this KB has, or will have, for it."""
    owner = _plain_owner(pack, recorded)
    return {
        m.version if part.name == owner else f"{part.name}/{m.version}": (part, m)
        for part in pack.parts or (pack,) for m in part.migrations
    }


def unknown_step(pack: Pack, row: Mapping[str, Any]) -> str:
    """What to do about a recorded change that no pack of `kb.toml` has."""
    said, name = f"recorded migration {row['version']} missing from pack", str(row["pack"])
    if name in {p.name for p in pack.parts or (pack,)}:
        return said
    return (
        f"{said}: kb.toml does not name the pack {name!r} that facts here were written with. They are still in dumps/; "
        "`pack.py add <folder of that pack>` brings it back")


def number_gaps(pack: Pack) -> list[str]:
    """The numbers of each pack go up by one from 1."""
    wrong = []
    for part in pack.parts or (pack,):
        versions = [m.version for m in part.migrations]
        if sorted(int(v) for v in versions if v.isdigit()) != list(range(1, len(versions) + 1)):
            of = f" of {part.name}" if pack.parts else ""
            wrong.append(f"migration numbering gap or invalid version{of}: {versions}")
    return wrong


def add_seed_words(rows: Rows, part: Pack) -> None:
    """The words that a pack begins with. What the KB says of a word already stays."""
    there = {(table, row_pk_tuple(table, row)) for table in ("concept", "term") for row in rows.table(table)}
    for seed in part.term_seeds:
        concept = {"key": seed.concept, "phrase": seed.phrase or seed.term, "confidence": "heuristic"}
        word = {
            "term": seed.term.lower(), "concept": seed.concept, "origin": "owner",
            "evidence": f"pack:{part.name}/terms.toml", "confidence": "heuristic"}
        for table, row in (("concept", concept), ("term", word)):
            if (table, row_pk_tuple(table, row)) not in there:
                rows.upsert(table, row)
