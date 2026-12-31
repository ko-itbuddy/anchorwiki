"""The file of items and relations that `import_items.py` reads, and the table of names beside it (docs/guide/import-items.md)."""

from __future__ import annotations

import json
import tomllib
from bisect import bisect_right
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from gungye_wiki.domain.imported import ImportFile, Item, Names, Place, Relation, Review
from gungye_wiki.domain.told import one_line

_LISTS = ("items", "relations")


def _day(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def _a_line(text: str) -> str:
    if not text.strip() or len(text.splitlines()) > 1:
        raise ValueError("must be one line that is not empty")
    return text.strip()


_Line = Annotated[str, AfterValidator(_a_line)]


class _Part(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Review(_Part):
    """What is left out makes the review incomplete, and the item unconfirmed; it is no fault of the file."""

    by: str = ""
    on: Annotated[str, AfterValidator(_day)] = ""
    verdict: Literal["", "pass", "refuted", "unresolved"] = ""
    reason: str = ""
    saw: str = ""


class _Cited(_Part):
    repository: str = ""
    file: str = ""
    line: int = Field(default=0, ge=0)
    passage: str = ""
    review: _Review | None = None

    def at(self) -> Place:
        return Place(self.repository, self.file, self.line, self.passage)

    def judged(self) -> Review | None:
        return Review(**self.review.model_dump()) if self.review else None


class _Item(_Cited):
    ref: _Line
    kind: _Line
    name: _Line
    signature: list[str] | None = None
    title: str = ""
    summary: str = ""
    values: dict[str, Any] = Field(default_factory=dict)


class _Relation(_Cited):
    start: _Line = Field(alias="from")
    kind: _Line
    end: _Line = Field(alias="to")


class _Names(_Part):
    kinds: dict[str, _Line] = Field(default_factory=dict)
    relations: dict[str, _Line] = Field(default_factory=dict)
    repositories: dict[str, _Line] = Field(default_factory=dict)
    values: dict[str, _Line] = Field(default_factory=dict)


class _File(_Part):
    format: Literal[1]
    tool: _Line
    names: _Names = Field(default_factory=_Names)
    items: list[_Item]
    relations: list[_Relation] = Field(default_factory=list)


def _entries(text: str) -> dict[str, list[tuple[int, int]]]:
    """For each list at the top of a file that is known to be a JSON object: the first and the last line of its entries."""
    decoder, feeds = json.JSONDecoder(), [at for at, sign in enumerate(text) if sign == "\n"]

    def behind(at: int, signs: str = "") -> int:
        """The next sign that is no space, behind one of `signs` too."""
        while text[at] in " \t\r\n":
            at += 1
        return behind(at + 1) if signs and text[at] in signs else at

    found: dict[str, list[tuple[int, int]]] = {}
    at = behind(0, "{")
    while text[at] != "}":
        name, at = decoder.raw_decode(text, at)
        at = behind(at, ":")
        if text[at] != "[":
            _, at = decoder.raw_decode(text, at)
        else:
            entries, at = [], behind(at, "[")
            while text[at] != "]":
                _, end = decoder.raw_decode(text, at)
                entries.append((bisect_right(feeds, at) + 1, bisect_right(feeds, end - 1) + 1))
                at = behind(end, ",")
            found[name], at = entries, at + 1
        at = behind(at, ",")
    return found


def _wrong(fault: ValidationError, entries: Mapping[str, list[tuple[int, int]]]) -> str:
    """The first wrong field with its place, and how many there are. What was given is not repeated."""
    faults = fault.errors(include_input=False, include_url=False)
    where, said = faults[0]["loc"], one_line(faults[0]["msg"])
    path = "".join(f"[{part + 1}]" if isinstance(part, int) else f".{part}" for part in where).lstrip(".")
    line = f"line {entries[str(where[0])][where[1]][0]}, " if len(where) > 1 and isinstance(where[1], int) and where[0] in _LISTS else ""
    return f"{line}{path}: {said}" + (f" (and {len(faults) - 1} more)" if len(faults) > 1 else "")


def _names(path: Path) -> _Names:
    try:
        return _Names.model_validate(tomllib.loads(path.read_text(encoding="utf-8-sig")))
    except ValidationError as exc:
        raise ValueError(f"{path.name}: {_wrong(exc, {})}") from None
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name} cannot be read as TOML: {one_line(exc)}") from None


def read_import_file(path: Path, names: Path | None = None) -> tuple[ImportFile, str]:
    """What the file says, and its text. ValueError names the wrong field and its line."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        given = json.loads(text)
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"{path.name} cannot be read as JSON: {one_line(exc)}") from None
    if not isinstance(given, dict):
        raise ValueError(f"{path.name} must hold one JSON object with format, tool and items")
    entries = _entries(text)
    try:
        said = _File.model_validate(given)
    except ValidationError as exc:
        raise ValueError(f"{path.name}: {_wrong(exc, entries)}") from None
    table = said.names
    if names is not None:
        if table != _Names():
            raise ValueError(f"{path.name} has a table of names already; leave out --names")
        table = _names(names)
    items = tuple(
        Item(i.ref, i.kind, i.name, i.at(), at, None if i.signature is None else tuple(i.signature), i.title, i.summary, i.values, i.judged())
        for i, at in zip(said.items, entries["items"], strict=True))
    relations = tuple(
        Relation(r.start, r.kind, r.end, r.at(), at, r.judged()) for r, at in zip(said.relations, entries.get("relations", ()), strict=True))
    known: set[str] = set()
    for item in items:
        if item.ref in known:
            raise ValueError(f"{path.name}: line {item.lines[0]}, ref: an item before it has the same one")
        known.add(item.ref)
    return ImportFile(said.tool, Names(**table.model_dump()), items, relations), text
