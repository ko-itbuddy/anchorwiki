"""Take lines out of the days of a work log, text and all. Whoever calls this has the yes of a person, and what the lines say stands elsewhere."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import count

from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.log_index_uc import CannotIndex, read_log, source_of
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.domain.log_lines import Line, fitting, read_day, without
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.ports.protocols import DumpCodec, WorkspaceFS


@dataclass(frozen=True)
class TakenOut:
    lines: tuple[Line, ...] = ()
    kept_in: str = ""  # the folder with the days as they were
    changed: tuple[str, ...] = ()  # days that somebody else wrote into meanwhile; nothing went from them


@locks_dumps
def take_lines_out(fs: WorkspaceFS, codec: DumpCodec, pack: Pack, *, kb_dir: str, dump_dir: str, going: Mapping[str, str]) -> TakenOut:
    """`going`: row of a line -> its text as the person saw it. One that says something else by now stays, and so does any line that another one
    leans on. Each day is kept as it was before it is written. The rows are not touched. Raises `CannotIndex`.
    """
    with codec.look(dump_dir) as unit:
        folder = resolve_source(source_of(unit.everything(), pack), kb_dir, fs).location
    texts = read_log(fs, folder, may_be_empty=True).texts
    days = {doc: read_day(doc, texts[doc]) for doc in sorted(texts)}
    chosen: dict[str, list[Line]] = defaultdict(list)
    for line in (x for day in days.values() for x in day.lines):
        if going.get(line.node) == line.text:
            chosen[line.doc].append(line)
    if not chosen:
        return TakenOut()
    after = {doc: without(texts[doc], lines) for doc, lines in chosen.items()}
    ids = {x.line_id for lines in chosen.values() for x in lines}
    before = {x.line_id for x in fitting(list(days.values()))[0]} - ids
    if lost := sorted(before - {x.line_id for x in fitting([read_day(doc, after.get(doc, texts[doc])) for doc in sorted(texts)])[0]}):
        raise CannotIndex(f"^{lost[0]} could not be read any more without them; no line was taken out")
    kept_in = next(place for n in count(1) if not fs.is_dir(place := fs.join_path(kb_dir, ".state", f"log-before-{n}")))
    taken, changed = list[Line](), []
    for doc, lines in chosen.items():
        old = texts[doc].encode("utf-8")
        if fs.create_private(fs.join_path(kept_in, doc), old) and fs.exchange_bytes(fs.join_path(folder, doc), old, after[doc].encode("utf-8")):
            taken += lines
        else:
            changed.append(doc)
    return TakenOut(tuple(taken), kept_in, tuple(changed))
