"""When passages were put into the wiki and when their text last changed there. The day of their original is in `source_dates_uc`."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from gungye_wiki.domain.passage_time import keys_of, times_of_passage
from gungye_wiki.domain.record_date import RecordDate, RowTimes
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.ports.protocols import DumpCodec


def passage_dates(codec: DumpCodec, dump_dir: str, ids: Collection[str], now: datetime) -> dict[str, RecordDate]:
    """Row key of each of these passages -> its dates. All are looked up by key, and one that is not stored has none."""
    if not ids:
        return {}
    with codec.look(dump_dir) as look:
        stored = {str(p["chunk_id"]): p for p in look.find("chunk", chunk_id=set(ids))}
        lines = look.times(keys_of(stored.values()))
    known = {format_row_key("chunk", (one,)): times_of_passage(p, lines) for one, p in stored.items()}
    held = {key: (put_in, changed, False) for key, (put_in, changed) in known.items() if put_in or changed}
    return RowTimes(None, held).of([format_row_key("chunk", (one,)) for one in ids], now)
