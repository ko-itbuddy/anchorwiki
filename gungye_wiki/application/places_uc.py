"""Places in the originals that somebody found by looking there, not by a search in the knowledge base.

Whoever looks gives back places and no sentences: the text comes from the state of the original that every answer reads,
so nothing can be quoted that does not stand there. Who looked saw the folder on this computer, which can be another
state. Then the lines are looked for again, and those that stand only in the folder are left out with that reason.

A place is no fact. Nobody reviewed it, and nothing is written into the knowledge base.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.model import Source
from gungye_wiki.domain.key_files import named
from gungye_wiki.domain.not_seen import ClosedByName, closed_because, why_unreadable
from gungye_wiki.domain.personal_data import find_personal, personal_notice
from gungye_wiki.domain.redaction import find_values, is_code_path
from gungye_wiki.domain.short_answer import PLACE_LINES
from gungye_wiki.ports.protocols import VersionControl

MOST_PLACES, MOST_LINES = 30, PLACE_LINES
_PLACE = re.compile(r"(?P<source>[^:]+):(?P<path>[^\0\n]+):(?P<line>[1-9]\d{0,6})(?:-(?P<end>[1-9]\d{0,6}))?")


@dataclass(frozen=True)
class Found:
    source: str
    path: str
    line: int
    end: int
    version: str
    text: str
    moved: bool = False  # it stands at other lines than in the folder


@dataclass(frozen=True)
class Dropped:
    place: str
    why: str


def look_up(
    places: Sequence[str], sources: Mapping[str, Source], vcs_by_kind: Mapping[str, VersionControl], in_folder: Callable[[str, str], str | None],
    personal: Callable[[str, str, str], Sequence[tuple[str, str, int, str]]] = lambda _s, _p, _t: (),
    patterns: tuple[tuple[str, str], ...] = (),
) -> tuple[list[Found], list[Dropped]]:
    """`in_folder` gives the text of a file as whoever looked saw it; None when there is none, ClosedByName when nobody may read it."""
    found: list[Found] = []
    dropped = [Dropped(place, f"more than {MOST_PLACES} places in one call") for place in places[MOST_PLACES:]]
    files: dict[str, tuple[str, frozenset[str]]] = {}
    for place in dict.fromkeys(places[:MOST_PLACES]):
        try:
            one = _one(place, sources, vcs_by_kind, in_folder, files, personal, patterns)
        except (OSError, ValueError) as exc:
            one = Dropped(place, f"the original cannot be read ({type(exc).__name__})")
        if isinstance(one, Dropped):
            dropped.append(one)
        elif one not in found:
            found.append(one)
    return found, [Dropped(_shown_place(d.place, patterns), d.why) for d in dropped]


def shown_file(name: str, path: str, patterns: tuple[tuple[str, str], ...] = ()) -> str:
    src = "<source not shown>" if find_personal(name, patterns) else name
    rel = "<path not shown>" if find_personal(path, patterns) else path
    return f"{src}:{rel}"


def read_whole(
    name: str, path: str, sources: Mapping[str, Source], vcs_by_kind: Mapping[str, VersionControl],
    personal: Callable[[str, str, str], Sequence[tuple[str, str, int, str]]], patterns: tuple[tuple[str, str], ...] = (),
    *, most_bytes: int | None = None,
) -> str | Dropped:
    """A whole file as answers read it, for a reader; the same files stay closed as for a place."""
    shown = shown_file(name, path, patterns)
    if name not in sources:
        return Dropped(shown, "this knowledge base has no such source")
    if part := named(path):
        return Dropped(shown, _closed_why(part, patterns))
    src, vcs = sources[name], vcs_by_kind[sources[name].kind]
    try:
        head = vcs.head(src)
        if path not in vcs.list_files(src, head):
            return Dropped(shown, "the original has no such file")
        if most_bytes is not None and hasattr(vcs, "show_limited"):
            loaded = vcs.show_limited(src, head, path, most_bytes)
            if loaded is None:
                return Dropped(shown, f"file is larger than {most_bytes} bytes")
            text = loaded.replace("\r\n", "\n")
        else:
            raw_text = vcs.show(src, head, path)
            if most_bytes is not None and len(raw_text.encode("utf-8", "replace")) > most_bytes:
                return Dropped(shown, f"file is larger than {most_bytes} bytes")
            text = raw_text.replace("\r\n", "\n")
    except ClosedByName as exc:
        return Dropped(shown, _closed_why(exc.part, patterns))
    except UnicodeDecodeError as exc:
        return Dropped(shown, why_unreadable(exc))
    except (OSError, ValueError) as exc:
        return Dropped(shown, f"the original cannot be read ({type(exc).__name__})")
    if find_values(text, code=True):
        return Dropped(shown, "it holds a value that looks like a key or a password")
    if held_back := personal(name, path, text):
        return Dropped(shown, personal_notice(held_back, patterns=patterns))
    return text


def _shown_place(place: str, patterns: tuple[tuple[str, str], ...]) -> str:
    if not (match := _PLACE.fullmatch(place.strip())):
        return "<path not shown>" if find_personal(place, patterns) else place
    source, path = match["source"], match["path"]
    if find_personal(source, patterns):
        source = "<source not shown>"
    if find_personal(path, patterns):
        path = "<path not shown>"
    if (source, path) == (match["source"], match["path"]):
        return place
    return f"{source}:{path}:{match['line']}-{match['end'] or match['line']}"


def _closed_why(part: str, patterns: tuple[tuple[str, str], ...]) -> str:
    return closed_because("<path not shown>" if find_personal(part, patterns) else part)


def _one(
    place: str, sources: Mapping[str, Source], vcs_by_kind: Mapping[str, VersionControl], in_folder: Callable[[str, str], str | None],
    files: dict[str, tuple[str, frozenset[str]]],
    personal: Callable[[str, str, str], Sequence[tuple[str, str, int, str]]] = lambda _s, _p, _t: (),
    patterns: tuple[tuple[str, str], ...] = (),
) -> Found | Dropped:
    if not (m := _PLACE.fullmatch(place.strip())):
        return Dropped(place, "no place: it is written as source:path:line or source:path:line-line")
    name, path, line, end = m["source"], m["path"], int(m["line"]), int(m["end"] or m["line"])
    if name not in sources:
        return Dropped(place, "this knowledge base has no such source")
    if not line <= end < line + MOST_LINES:
        return Dropped(place, f"a place has 1 to {MOST_LINES} lines")
    src, vcs = sources[name], vcs_by_kind[sources[name].kind]
    if name not in files:
        head = vcs.head(src)
        files[name] = head, frozenset(vcs.list_files(src, head))
    head, there = files[name]
    if path not in there:  # also a path that leads out of the source
        return Dropped(place, "the original has no such file; it may stand only in the folder on this computer")
    if part := named(path):  # nobody reviewed this place: a word in the name is enough here, also for code
        return Dropped(place, _closed_why(part, patterns))
    try:
        raw_file = vcs.show(src, head, path).replace("\r\n", "\n")
        lines, seen = raw_file.splitlines(), in_folder(name, path)
    except ClosedByName as exc:
        return Dropped(place, _closed_why(exc.part, patterns))
    except UnicodeDecodeError as exc:
        return Dropped(place, why_unreadable(exc))
    if seen is not None:
        seen = seen.replace("\r\n", "\n")
    moved = False
    if seen is not None and (wanted := seen.splitlines()[line - 1:end]) != lines[line - 1:end]:
        size = len(wanted)
        at = [n for n in range(len(lines) - size + 1) if lines[n:n + size] == wanted] if any(w.strip() for w in wanted) else []
        if len(at) != 1:
            return Dropped(place, "these lines stand only in the folder on this computer, not in the state that answers are read from")
        line, end, moved = at[0] + 1, at[0] + size, True
    text = "\n".join(lines[line - 1:end])
    if not text.strip():
        return Dropped(place, "there is no text at these lines")
    if find_values(text):
        return Dropped(place, "it holds a value that looks like a key or a password")
    if held_back := personal(name, path, raw_file):
        return Dropped(_shown_place(place, patterns), personal_notice(held_back, patterns=patterns))
    if src.kind != "code" and not is_code_path(path) and find_personal(path, patterns):
        if path_held := personal(name, path, path):
            return Dropped(_shown_place(place, patterns), personal_notice(path_held, patterns=patterns))
    shown_name = "<source not shown>" if find_personal(name, patterns) else name
    return Found(shown_name, path, line, min(end, len(lines)), ("git:" if src.kind == "code" else "rev:") + head[:12], text, moved)
