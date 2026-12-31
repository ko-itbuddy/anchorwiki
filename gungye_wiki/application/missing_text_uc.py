"""Which passages have no text on this computer, for the sentence that says so (`domain/not_seen.py`)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection

from gungye_wiki.domain.not_seen import MissingTexts, WithoutText
from gungye_wiki.ports.protocols import DumpCodec
from gungye_wiki.ports.rows import Look


def missing_texts(codec: DumpCodec, dump_dir: str, sources: Collection[str] = ()) -> MissingTexts:
    """`sources`: those that a question may find anything of; none given means all."""
    with codec.look(dump_dir, "chunk") as unit:
        return missing_in(unit, sources)


def missing_in(unit: Look, sources: Collection[str] = ()) -> MissingTexts:
    """The store finds them by their index, so a wiki that lacks none pays for one look into an empty one."""
    counts = Counter(str(row["source"]) for row in unit.missing_texts() if not sources or row["source"] in sources)
    why = {tried.source: tried.reason for tried in unit.texts_tried()} if counts else {}
    return MissingTexts(tuple(WithoutText(name, count, why.get(name, "")) for name, count in sorted(counts.items())))
