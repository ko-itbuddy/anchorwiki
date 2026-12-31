"""When a passage was first put in, when its text last changed, and when it went: lines of `row_time` that are few.

A document has one line with the day it was put in. A passage has one of its own only where that day is not true of it. A passage
that has neither was stored before its times were: they are unknown and stay so until its text changes.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from gungye_wiki.domain.passages import document_of

Row = dict[str, Any]
Line = dict[str, Any]
Document = tuple[str, str]  # source, document
Times = tuple[str | None, str | None]  # first put in, text last changed

DATES_OF_PASSAGES = frozenset({"sqldump-5", "sqldump-6"})  # the formats whose files tell when a passage was put in
GONE = "gone:"  # the document, and the passage when it did not go with all of it; `updated_at` is when it went
UNKNOWN: Times = (None, None)
_MOVES = ("line", "line_end", "said")  # of a place: they change with the text above it


def document_key(document: Document) -> str:
    return f"passages:{'|'.join(document)}"


def _own_key(passage: Mapping[str, Any]) -> str:
    return f"chunk:{passage['chunk_id']}"


def document_of_passage(passage: Mapping[str, Any]) -> Document:
    return str(passage["source"]), document_of(str(passage["locator_json"]))


def keys_of(passages: Iterable[Mapping[str, Any]]) -> set[str]:
    """The keys of all lines that tell of these passages."""
    return {key for passage in passages for key in (_own_key(passage), document_key(document_of_passage(passage)))}


def _put_in(lines: Iterable[Line]) -> str | None:
    """Two people may have put in one document, each in a branch: the first one counts."""
    return min((line["created_at"] for line in lines if line["created_at"] is not None), default=None)


def _changed(lines: Iterable[Line]) -> str | None:
    return max((line["updated_at"] for line in lines if line["updated_at"] is not None), default=None)


def times_of_passage(passage: Mapping[str, Any], lines: Mapping[str, Sequence[Line]]) -> Times:
    """`lines`: those of `keys_of`, by key."""
    if own := lines.get(_own_key(passage)):
        return _put_in(own), _changed(own)
    day = _put_in(lines.get(document_key(document_of_passage(passage)), ()))
    return day, day


def _line(key: str, times: Times) -> Line:
    return {"row_key": key, "created_at": times[0], "updated_at": times[1], "said": None}


def _place(passage: Row) -> str:
    where = json.loads(str(passage["locator_json"]))
    return json.dumps([passage["source"], {k: v for k, v in where.items() if k not in _MOVES}], sort_keys=True)


def _hashes(passages: Sequence[Row]) -> dict[str, str]:
    """Id -> the hash of its text. Where the text is not here the anchor may have it; an anchor that several share is that of a page."""
    said = {str(p["chunk_id"]): str(json.loads(str(p["anchor_json"])).get("sha256") or "") for p in passages if p["text"] is None}
    often = Counter(said.values())
    held = {one: digest for one, digest in said.items() if digest and often[digest] == 1}
    return held | {str(p["chunk_id"]): hashlib.sha256(str(p["text"]).strip().encode("utf-8")).hexdigest() for p in passages if p["text"] is not None}


class _Followed:
    """Which stored passage each new one was before."""

    def __init__(self, before: Iterable[Row], now: Iterable[Row]) -> None:
        there, here = {str(p["chunk_id"]): p for p in before}, {str(p["chunk_id"]): p for p in now}
        self.was: dict[str, Row] = {i: there[i] for i in here if i in there}
        self.changed: set[str] = set()  # of the new ones: at the same place with another text
        self.old, self.new = [p for i, p in there.items() if i not in here], [p for i, p in here.items() if i not in there]
        if self.old and self.new:
            digests = _hashes(self.old) | _hashes(self.new)
            self._pair(lambda p: (document_of_passage(p), digest) if (digest := digests.get(str(p["chunk_id"]))) else None)
            self._pair(lambda p: (p["source"], digest) if (digest := digests.get(str(p["chunk_id"]))) else None)
            self.changed = self._pair(_place)

    def _pair(self, name: Any) -> set[str]:
        """Joins what has the same name, the first with the first. The ids of the new ones that found theirs."""
        waiting: dict[Any, list[Row]] = {}
        for passage in reversed(self.old):
            if (key := name(passage)) is not None:
                waiting.setdefault(key, []).append(passage)
        found = {str(p["chunk_id"]): waiting[key].pop() for p in self.new if waiting.get(key := name(p))}
        self.was |= found
        gone = {p["chunk_id"] for p in found.values()}
        self.old = [p for p in self.old if p["chunk_id"] not in gone]
        self.new = [p for p in self.new if p["chunk_id"] not in found]
        return set(found)


def _by_document(passages: Iterable[Row]) -> dict[Document, list[Row]]:
    found: dict[Document, list[Row]] = {}
    for passage in passages:
        found.setdefault(document_of_passage(passage), []).append(passage)
    return found


def _lines_of_gone(old: Sequence[Row], had: Mapping[Document, list[Row]], has: Mapping[Document, Any], times: Mapping[str, Sequence[Line]], at: str) -> list[Line]:
    lines = []
    for document, went in _by_document(old).items():
        key, day = GONE + "|".join(document), _put_in(times.get(document_key(document), ()))
        whole = document not in has and len(went) == len(had[document])
        if whole:
            lines.append(_line(key, (day, at)))
        for passage in went:
            put_in, changed = times_of_passage(passage, times)
            if not whole or (put_in, changed) != (day, day):
                lines.append(_line(f"{key}|{passage['chunk_id']}", (put_in, at)))
    return lines


def passage_lines(before: Sequence[Row], now: Sequence[Row], times: Mapping[str, Sequence[Line]], at: str) -> dict[str, Line]:
    """The lines beside the passages `now`, which take the place of `before`. Of a document with a change all passages have to be here.

    A text that only stands elsewhere keeps its times; another text at the same place keeps the day it was put in. A document gets a
    line only when the times of all its passages are known, so that no day is made up for one that has none.
    """
    followed = _Followed(before, now)
    came = {str(p["chunk_id"]) for p in followed.new}

    def told(passage: Row) -> Times:
        one = str(passage["chunk_id"])
        if one in came:
            return at, at
        put_in, changed = times_of_passage(followed.was[one], times)
        return (put_in, max(at, put_in or at)) if one in followed.changed else (put_in, changed)

    had, has = _by_document(before), _by_document(now)
    lines = {key: _line(key, (_put_in(those), _changed(those))) for key, those in times.items() if key.startswith(GONE)}
    for document, passages in has.items():
        known = {_own_key(p): told(p) for p in passages}
        day = _put_in(times.get(document_key(document), ()))
        touched = {p["chunk_id"] for p in passages} != {p["chunk_id"] for p in had.get(document, ())}
        if day is None and touched and all(None not in one for one in known.values()):
            days = Counter(put_in for put_in, changed in known.values() if put_in == changed)
            day = min(days, key=lambda one: (-days[one], one or ""), default=None)
        if day is not None:
            lines[document_key(document)] = _line(document_key(document), (day, None))
        lines |= {key: _line(key, one) for key, one in known.items() if one != (day, day)}
    return lines | {line["row_key"]: line for line in _lines_of_gone(followed.old, had, has, times, at)}
