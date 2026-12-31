"""Search one name or value through all registered originals to the end, and say what was searched.

"There is none" is said only when every source was read whole and, in each, the search found what a row of the wiki
is known to stand on (the control). A control that is missed means the way of searching is wrong: nothing it says
counts then. What was not read is never counted as "none".
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.model import Anchor, Locator
from gungye_wiki.ports.originals import NOT_TEXT, Listing, Originals

FOUND, NONE, NOT_PROVED, BROKEN = "found", "none", "not-proved", "broken"
MOST_FILES = 100_000  # of one source; the rest is cut off and said so
_MOST_TRIED, _CONTROLS, _LEAST = 60, 3, 4
Cited = Mapping[str, Sequence[tuple[int, int]]]  # path -> the lines that rows point at; (0, 0): the whole file
Stands = Callable[[Mapping[str, Any]], tuple[int, int] | None]  # evidence row -> its lines as they stand now, None: they do not


@dataclass(frozen=True)
class Control:
    path: str
    text: str
    row: str  # key of the row that cites it


@dataclass
class SourceSearched:
    name: str
    commit: str = ""
    listed: int = 0
    read: int = 0
    found: list[tuple[str, int]] = field(default_factory=list)  # (path, line) that a row points at
    new: list[tuple[str, int]] = field(default_factory=list)  # (path, line) that no row points at
    unread: list[tuple[str, str]] = field(default_factory=list)  # (path, why): could hold the words
    not_text: int = 0
    control: Control | None = None  # the one that was found
    missed: Control | None = None
    problem: str = ""  # why the source as a whole was not read

    @property
    def whole(self) -> bool:
        return not self.problem and not self.unread


def _plain(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def lines_with(text: str, needle: str) -> list[int]:
    """The numbers of the lines that hold the words, in any letters."""
    wanted, plain = _plain(needle), _plain(text)
    if wanted not in plain:
        return []
    return [number for number, line in enumerate(plain.split("\n"), 1) if wanted in line]


def proof_of(item: Mapping[str, Any]) -> tuple[Locator, Anchor]:
    """An evidence row as its two parts. The one place here that knows how they are stored."""
    kind = str(item["kind"])
    return Locator(kind, json.loads(str(item["locator_json"]))), Anchor(kind, json.loads(str(item["anchor_json"])))


def cited_places(evidence: Iterable[Mapping[str, Any]]) -> Cited:
    found: dict[str, list[tuple[int, int]]] = {}
    for item in evidence:
        at = proof_of(item)[0].data
        if path := at.get("path") or at.get("file"):
            line = at.get("line") or 0
            found.setdefault(str(path), []).append((line, at.get("line_end") or line))
    return found


def controls_of(
    name: str, commit: str, evidence: Sequence[Mapping[str, Any]], stands: Stands, originals: Originals,
) -> list[Control]:
    """Words that rows of this source stand on now, read one file at a time."""
    found: dict[str, Control] = {}
    for item in sorted(evidence, key=lambda e: (str(e["row_key"]), e["seq"]))[:_MOST_TRIED]:
        path = str(proof_of(item)[0].data.get("path") or "")
        if not path or path in found or (at := stands(item)) is None:
            continue
        try:
            lines = originals.lines(name, commit, path)
        except (OSError, ValueError, RuntimeError):
            continue
        words = max((line.strip("\ufeff \t") for line in lines[max(at[0], 1) - 1: at[1] or None]), key=len, default="")
        if len(words) >= _LEAST:
            found[path] = Control(path, words, str(item["row_key"]))
        if len(found) == _CONTROLS:
            break
    return list(found.values())


def search_source(
    originals: Originals, name: str, listing: Listing, term: str, controls: Sequence[Control], cited: Cited,
) -> SourceSearched:
    out = SourceSearched(name, listing.commit, len(listing.paths))
    out.unread += list(listing.parts_not_read)
    if len(listing.paths) > MOST_FILES:
        out.unread.append(("*", f"cut off after {MOST_FILES} of {len(listing.paths)} files"))
    asked = {c.path: c for c in controls}
    holds: dict[str, bool] = {}  # path of a control -> whether the search saw its words there
    unseen = set(listing.paths[MOST_FILES:])  # read by nobody, so it says nothing about the way of searching
    for one in originals.texts(name, listing.commit, listing.paths[:MOST_FILES]):
        if one.text is None:
            unseen.add(one.path)
            if one.why == NOT_TEXT:
                out.not_text += 1
            else:
                out.unread.append((one.path, one.why))
            continue
        if one.why:  # read in part: searched, and still counted as not read
            out.unread.append((one.path, one.why))
            unseen.add(one.path)
        else:
            out.read += 1
        numbers = lines_with(one.text, term) or ([0] if lines_with(one.beside, term) else [])  # 0: on no line
        for number in numbers:
            known = any(start == 0 or start <= number <= end for start, end in cited.get(one.path, ()))
            (out.found if known else out.new).append((one.path, number))
        if control := asked.get(one.path):
            holds[one.path] = bool(lines_with(one.text, control.text))
    for path, control in asked.items():
        if holds.get(path):
            out.control = out.control or control
        elif path not in unseen:
            out.missed = control  # also a file that the listing does not have
    return out


def verdict(sources: Sequence[SourceSearched]) -> str:
    if any(s.missed for s in sources):
        return BROKEN
    if any(s.found or s.new for s in sources):
        return FOUND
    return NONE if sources and all(s.whole and s.control for s in sources) else NOT_PROVED


def build_negative_proof(term: str, sources: Sequence[SourceSearched]) -> dict[str, Any]:
    """A record of what was searched when nothing was found, for a later check of whether it still holds."""
    if (said := verdict(sources)) != NONE:
        raise ValueError(f"only a proved 'none' is recorded, and this search says {said!r}")
    return {
        "term": term, "verdict": NONE,
        "sources": {s.name: s.commit for s in sources},
        "controls": {s.name: [s.control.path, s.control.row] for s in sources if s.control},
    }


def is_negative_proof_stale(proof: Mapping[str, Any], current_commits: Mapping[str, str]) -> bool:
    """True when any source searched for `proof` changed commit or disappeared, or there is one that was not searched."""
    recorded = proof.get("sources")
    if not isinstance(recorded, Mapping) or not recorded:
        return True
    return dict(recorded) != {name: current_commits.get(name) for name in recorded} or bool(set(current_commits) - set(recorded))


def verify_cleanup_canary(
    present_samples: Sequence[str],
    finder: Callable[[str], bool],
) -> tuple[bool, list[str]]:
    """Verify definitely-present items are found before cleaning up vanished originals."""
    if not present_samples:
        return False, []
    missed = [item for item in present_samples if not finder(item)]
    return not missed, missed
