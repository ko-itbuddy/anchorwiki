"""Moving a wiki: write the new places of its sources, and whether the copy says the same as the original."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from gungye_wiki.domain.disclosure import own_sources
from gungye_wiki.domain.model import TABLE_ORDER, canonical_json
from gungye_wiki.ports.protocols import DumpCodec
from gungye_wiki.ports.rows import Look

# what every wiki is made of; the kept questions and the line by which git joins them travel with it
PARTS = ("kb.toml", ".gitignore", ".gitattributes", "questions.jsonl", "dumps", "snapshots")


def point_sources(codec: DumpCodec, dump_dir: str, places: Mapping[str, str]) -> str:
    """Write the new places of these sources; why it was refused, "" when it was done."""
    if not places:
        return ""
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        for row in own_sources(rows.table("source")):
            if (name := str(row["name"])) in places:
                rows.upsert("source", {**row, "location": places[name]})
        unit.become(rows, of=unit.mark())
        refused = unit.keep()
    return "; ".join(one.format() for one in refused)


def differences(old: Look, new: Look, places: Mapping[str, str]) -> list[str]:
    """What the copy says differently; `places`: the sources whose place was written anew, and nothing else may differ."""
    before, after = old.everything(), new.everything()
    said = []
    for table in TABLE_ORDER:
        rows = before.table(table)
        if table == "source":
            rows = [{**row, "location": places.get(str(row["name"]), row["location"])} for row in rows]
        if sorted(map(canonical_json, rows)) != sorted(map(canonical_json, after.table(table))):
            said.append(f"the rows of {table}")
    if _deleted(old) != _deleted(new):
        said.append("the deletions")
    if old.uids() != new.uids():
        said.append("the ids")
    old_times = _times(old, places)
    added_times = {f"source:{name}" for name in places} - set(old_times)
    if old_times != _times(new, places, ignore=added_times):
        said.append("the times")
    if old.format_errors() != new.format_errors():
        said.append("the format of the files")
    return said


def _deleted(look: Look) -> tuple:
    deletions = look.deletions()
    lines = sorted(canonical_json(entry.line) for entries in deletions.entries.values() for entry in entries)
    return lines, list(deletions.moves)


def _times(look: Look, places: Mapping[str, str], ignore: Collection[str] = ()) -> dict[str, list[str]]:
    """A source that was written anew has another time of its last change; when it was made stays."""
    anew = {f"source:{name}" for name in places}
    return {
        key: sorted({str(line["created_at"]) for line in lines} if key in anew else map(canonical_json, lines))
        for key, lines in look.times().items()
        if key not in ignore
    }
