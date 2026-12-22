"""Since when the rows of an answer say what they say, from the history of the KB.

Nothing is stored in the KB. What was read of its history is kept on this machine, so that the
next question reads only the commits that are new since then.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.domain.model import TABLE_SPECS
from kagkit.domain.record_date import RecordDate, Seen, record_date
from kagkit.domain.row_hash import content_key, row_key_for_row
from kagkit.domain.source_date import NO_GIT, NOT_COMMITTED, UNREADABLE
from kagkit.ports.protocols import DumpCodec
from kagkit.ports.record_history import RecordHistory
from kagkit.ports.route_map import Readings

Said = tuple[str, Mapping[str, Any], list[dict[str, Any]]]
"""A row as it is now: its table, the row, its evidence."""
_TABLES = ("node", "edge", "evidence")


def _short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:24]


@dataclass
class _Known:
    """What the history showed first: short hash of a content or of a row key -> when."""

    seen: dict[str, Seen] = field(default_factory=dict)

    def read(self, codec: DumpCodec, history: RecordHistory, since: str, wanted: dict[str, set[str]] | None) -> None:
        for line in history.added_lines(since, wanted):
            if line.table not in _TABLES:
                continue
            when = Seen(line.at, line.or_earlier)
            try:
                row = codec.parse_table(line.table, line.text)[0]
                self.seen.setdefault(_short(content_key(line.table, row)), when)
                if line.table != "evidence":
                    self.seen.setdefault(_short(row_key_for_row(line.table, row)), when)
            except (ValueError, KeyError, IndexError):
                continue  # a line of an older format says nothing about the rows of today

    def dump(self, head: str) -> dict[str, Any]:
        whens = {when: n for n, when in enumerate(dict.fromkeys(self.seen.values()))}
        return {"head": head, "whens": [[w.at, w.or_earlier] for w in whens], "seen": {k: whens[w] for k, w in self.seen.items()}}

    @staticmethod
    def load(kept: dict[str, Any]) -> _Known:
        whens = [Seen(str(at), bool(or_earlier)) for at, or_earlier in kept["whens"]]
        return _Known({str(k): whens[n] for k, n in kept["seen"].items()})


def _known(codec: DumpCodec, history: RecordHistory, wanted: dict[str, set[str]], kept: Readings | None) -> _Known:
    head, complete = history.head()
    if kept is None or not complete:  # the history of a shallow clone may still grow backwards
        known = _Known()
        known.read(codec, history, "", wanted)
        return known
    known, since = _Known(), ""
    if (last := kept.get("", "records", kept.program)) is not None:
        try:
            if last["head"] == head or history.continues(str(last["head"])):
                known, since = _Known.load(last), str(last["head"])
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            known, since = _Known(), ""
    if since != head:
        known.read(codec, history, since, None)
        kept.put("", "records", kept.program, known.dump(head))
    return known


def date_records(
    said: Iterable[Said], codec: DumpCodec, history: RecordHistory | None, kept: Readings | None = None
) -> dict[str, RecordDate]:
    """Row key -> its dates. The first commit that has a content dates it, also when it was changed and put back."""
    now = {row_key_for_row(table, dict(row)): (table, dict(row), evidence) for table, row, evidence in said}
    if not now:
        return {}
    wanted: dict[str, set[str]] = {}
    for key, (table, row, evidence) in now.items():
        wanted.setdefault(table, set()).add(str(row[TABLE_SPECS[table][0][0]]))
        if evidence:
            wanted.setdefault("evidence", set()).add(key)
    seen: dict[str, Seen] = {}
    reason = NO_GIT
    if history is not None:
        try:
            seen = _known(codec, history, wanted, kept).seen
            reason = NOT_COMMITTED
        except RuntimeError:
            reason = NO_GIT
        except Exception:  # noqa: BLE001  # a date is an extra: failing to get it must not fail the answer
            reason = UNREADABLE
    return {
        key: record_date(
            seen.get(_short(content_key(table, row))),
            [seen.get(_short(content_key("evidence", e))) for e in evidence],
            seen.get(_short(key)),
            reason,
        )
        for key, (table, row, evidence) in now.items()
    }
