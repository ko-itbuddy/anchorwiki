"""Stored rows that say a value in a text of an original, as an older version wrote them: written again without it.

A write masks only what it brings or changes. This one reads everything, so `update` and `migrate` call it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.redaction import Refusal, cleaned
from gungye_wiki.ports.protocols import DumpCodec
from gungye_wiki.ports.rows import Why

_PLACES = 20


@dataclass(frozen=True)
class Masked:
    rows: tuple[Refusal, ...] = ()
    lines: int = 0  # lines of deletions
    refused: tuple[Refusal, ...] = ()


def mask_stored(codec: DumpCodec, dump_dir: str) -> Masked:
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        told: dict[tuple[str, tuple[Any, ...]], Refusal] = {}
        made = cleaned(rows, kept=told)
        deletions, lines = unit.deletions().masked()
        if not told and not lines:
            return Masked()
        for table, key in told:
            unit.put(table, [made.by_key(table)[key]])
        refused = unit.keep(Why(deletions=deletions) if lines else Why())
    return Masked((), 0, refused) if refused else Masked(tuple(told.values()), lines)


def masked_said(written: dict[tuple[str, tuple[Any, ...]], Refusal], stored: Masked | None = None) -> list[str]:
    """What a command tells after it has masked: `written` by its own writes, `stored` rows of before. Places, never a value."""
    stored = stored or Masked()
    places = list(dict.fromkeys(one.format() for one in (*stored.rows, *written.values())))
    if not places and not stored.lines:
        return []
    more = [f"  +{len(places) - _PLACES} more"] if len(places) > _PLACES else []
    parts = ([f"{len(places)} row(s)"] if places else []) + ([f"{stored.lines} line(s) of deletions"] if stored.lines else [])
    note = (f"note {' and '.join(parts)} said a value in a text of an original and are written without it. A value that was "
            "committed before is in the history of git still: change it")
    return [*places[:_PLACES], *more, note]
