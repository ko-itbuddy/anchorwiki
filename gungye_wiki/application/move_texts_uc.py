"""The texts of passages while a wiki moves to the format whose files hold none.

First all of them go into the database of this computer. Then the new files are looked at as another computer would get them: each text is
read from its original and compared with the one that the old files hold. A text that does not come back equal stops the move, unless the
user named its source: it stays on this computer alone then, and only where the database keeps it after the command has ended."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any, Protocol

from gungye_wiki.domain.not_seen import OTHER_TEXT, closed_passage, counted
from gungye_wiki.domain.redaction import mask_values

NOTE = "texts.json"  # in `.state/move/`: what to say of the texts, for the run after one that was stopped before kb.toml was written
FILES_SHOWN = 20
HISTORY = "the old text is still in the git history of this wiki; Gungye Wiki does not change history"
_NAMES_A_FILE = ("path", "doc_id", "file", "url")
_NOT_READ = "it was not read from its original"
_BY_NAME = "files of these names are not opened"
Row = Mapping[str, Any]
Files = Mapping[str, bytes]  # table -> its file


class Originals(Protocol):
    def keep_here(self, files: Files, passages: Collection[str]) -> dict[str, str]:
        """Puts the rows of these files, which hold the texts, into the database of this computer. Passage -> its text as it stands there
        afterwards; nothing where no database outlives the command."""

    def read_again(self, files: Files, named: Collection[str]) -> tuple[dict[str, str | None], dict[str, str]]:
        """(passage -> its text, read from the original and proved, passage -> why its text is not there). `files` hold no text.
        A source in `named` that the user has not accepted stays closed; any other such one stops everything."""


@dataclass(frozen=True)
class Left:
    """What did not come back of one source."""

    source: str
    count: int
    total: int  # the passages of this source
    reason: str


@dataclass(frozen=True)
class Texts:
    equal: int = 0
    left: tuple[Left, ...] = ()


class TextsLeft(Exception):
    """Some texts did not come back and nobody named their sources. Nothing was changed. `said` lists them, `closed` those of files that
    are never opened because of their names: such an original may stand there as it was."""

    def __init__(self, said: list[str], closed: list[str], sources: list[str]) -> None:
        super().__init__(f"the texts of {len(sources)} source(s) did not come back")
        self.said, self.closed, self.sources = said, closed, sources


def settle_texts(originals: Originals, passages: Sequence[Row], old: Files, new: Files, named: Collection[str]) -> Texts:
    """`passages`: the rows of `chunk` with their texts; `old` and `new`: the files with and without them. TextsLeft, or ValueError, where
    the new files may not be written."""
    of = Counter(str(row["source"]) for row in passages)
    if unknown := sorted(set(named) - of.keys()):
        there = f"; sources with passages: {', '.join(map(repr, sorted(of)))}" if of else ""
        raise ValueError(f"nothing was changed: no passage is of a source named {', '.join(map(repr, unknown))}{there}")
    if not passages:
        return Texts()
    here = originals.keep_here(old, [str(row["chunk_id"]) for row in passages])
    found, why = originals.read_again(new, named)
    rows: dict[str, list[Row]] = {}
    for row in passages:
        if found.get(str(row["chunk_id"])) != row["text"]:
            rows.setdefault(str(row["source"]), []).append(row)
    left = [Left(source, len(rows[source]), of[source], _why(rows[source], found, why)) for source in sorted(rows)]
    if missed := [one for one in left if one.source not in named]:
        shut = {one.source: [row for row in rows[one.source] if closed_passage(row)] for one in missed}
        others = {one.source: [row for row in rows[one.source] if not closed_passage(row)] for one in missed}
        raise TextsLeft(
            [line for one in missed if (away := others[one.source]) for line in _listed(replace(one, reason=_why(away, found, why)), away)],
            [line for one in missed if shut[one.source] for line in _listed(replace(one, reason=_BY_NAME), shut[one.source])],
            [one.source for one in missed])
    if any(here.get(str(row["chunk_id"])) != row["text"] for one in left for row in rows[one.source]):
        raise ValueError(
            f"nothing was changed: texts of {', '.join(repr(one.source) for one in left)} do not come back, and no database of this computer "
            'keeps them, so they would be lost. Let this wiki have one first: cache = "sqlite-cache" in its kb.toml, and a cache folder '
            "that can be written")
    return Texts(len(passages) - sum(one.count for one in left), tuple(left))


def _why(rows: Sequence[Row], found: Mapping[str, str | None], why: Mapping[str, str]) -> str:
    def of(row: Row) -> str:
        key = str(row["chunk_id"])
        return _BY_NAME if closed_passage(row) else OTHER_TEXT if found.get(key) is not None else why.get(key, _NOT_READ)

    return counted(Counter(map(of, rows)))


def _listed(left: Left, rows: Sequence[Row]) -> list[str]:
    """The source, then its passages by file; never a word of a text."""
    files = Counter(_file(row) for row in rows)
    said = [f"source {left.source!r}: {len(rows)} of {left.total} did not come back: {left.reason}"]
    said += [f"  {file}: {count}" for file, count in sorted(files.items())[:FILES_SHOWN]]
    return [mask_values(line) for line in said] + ([f"  and {len(files) - FILES_SHOWN} more files"] if len(files) > FILES_SHOWN else [])


def _file(row: Row) -> str:
    place = json.loads(str(row["locator_json"]))
    file = next((str(place[part]) for part in _NAMES_A_FILE if place.get(part)), "a place that names no file")
    part = closed_passage(row)
    return f"{file} (because of {part!r})" if part and part != file.rpartition("/")[2] else file


def texts_said(texts: Texts) -> list[str]:
    """What the user is told after the move."""
    said = [f"texts: {texts.equal} passage(s) read again from their originals, each equal to the old one"]
    said += [mask_values(
        f"texts of source {one.source!r}: {one.count} of {one.total} did not come back ({one.reason}). They are now only in the database of "
        "this computer and in the backup: other computers will not have them, and will not find by words that stand only there. To give them an "
        "original again, put them from the backup into a document and register it as a source") for one in texts.left]
    return [*said, HISTORY]


def as_note(texts: Texts) -> dict[str, Any]:
    return asdict(texts)


def from_note(held: Mapping[str, Any]) -> Texts:
    return Texts(int(held["equal"]), tuple(Left(**one) for one in held["left"])) if held else Texts()
