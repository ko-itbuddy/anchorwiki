"""The lines of a work log: what one line of a day's file says, and the rows it becomes.

    - [project] text (key: value, key: value) ^id

A day's file is the source, so nothing here guesses: a line that cannot be read is named by its number,
without its text, and gives no row.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from kagkit.domain.chunking import chunk_list_lines
from kagkit.domain.decision import NOT_RECORDED, OPEN, VALID
from kagkit.domain.markdown import outline_of
from kagkit.domain.model import TOOL_CHECKED, canonical_json
from kagkit.domain.redaction import find_values
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.signs import is_date

DONE, DECISION, TODO, WAITING, LESSON = "done", "decision", "todo", "waiting", "lesson"
SECTIONS = {
    "한 일": DONE, "done": DONE, "결정": DECISION, "decision": DECISION, "decisions": DECISION,
    "미룬 일": TODO, "todo": TODO, "to do": TODO, "답 대기": WAITING, "waiting": WAITING,
    "교훈": LESSON, "lesson": LESSON, "lessons": LESSON,
}
HEADINGS = {DONE: "한 일", DECISION: "결정", TODO: "미룬 일", WAITING: "답 대기", LESSON: "교훈"}
TYPES = (DONE, DECISION, TODO, WAITING, LESSON)
RELATIONS = ("in_project", "follows", "learned_from", "replaces", "corrects", "option_of")
PERSON, AGENT, GIT = "person", "agent", "git"

_COMMON = ("by", "on", "ticket", "link", "repo", "commits", "files", "sessions", "from")
_OWN = {
    DONE: ("result", "ends"),
    DECISION: ("decided_by", "why", "rejected", "replaces", "state", "question", "owner", "default"),
    TODO: ("due", "remind_on"),
    WAITING: ("whom", "default"),
    LESSON: ("when", "check_on", "corrects"),
}
_ALIAS = {"commit": "commits", "file": "files", "session": "sessions"}
_KNOWN = {*_COMMON, *_ALIAS, *(k for keys in _OWN.values() for k in keys)}
_DATES = ("on", "due", "remind_on", "check_on")
_REFS = {"from": TYPES, "ends": (TODO, WAITING), "replaces": (DECISION,), "corrects": (LESSON,)}
_MANY = {"rejected", "commits", "files", "sessions", *_REFS}
_DAY = {DONE: "done_on", DECISION: "decided_on", TODO: "noted_on", WAITING: "noted_on", LESSON: "learned_on"}
_FIELD = {"when": "applies_when"}

_ITEM = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+")
_BELOW = re.compile(r"^\s+(?:[-*+]|\d{1,9}[.)])[ \t]+|^\s*(?:`{3}|~{3})")
_LOOKS = re.compile(r"^\s*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?\[[^\]\s][^\]]*\](?![(\[:])[ \t]+\S")
_TICKED = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])[ \t]+\[[xX]\]")  # a list to tick off, in notes of any kind
_PROJECT = re.compile(r"^\[([^\]]*)\](?![(\[])\s*")
_ID = re.compile(r"(?:^|\s)\^([a-z0-9]{2,12})$")
_NO_ID = re.compile(r"(?:^|\s)\^[^\s()]+$")
_KEY = re.compile(r"([a-z][a-z_]*)[ \t]*:(?!//)[ \t]*")
_REFS_ONLY = re.compile(r"\^[a-z0-9]{2,12}(?:\s*,?\s*\^[a-z0-9]{2,12})*")
_COMMITS = re.compile(r"[0-9a-f]{7,40}(?:(?:\s*,\s*|\s+)[0-9a-f]{7,40})*")  # without a sign between two of them a long row of digits is tried in every way
_CONFLICT = re.compile(r"^(?:<{7}|>{7})(?: |$)", re.M)


@dataclass(frozen=True)
class Wrong:
    doc: str
    line: int
    why: str  # never a word of the line
    hidden: bool = False  # a value that belongs in no knowledge base


@dataclass(frozen=True)
class Line:
    doc: str
    number: int
    type: str
    place: Mapping[str, Any]
    text: str  # the block as it stands in the file
    project: str = ""
    said: str = ""
    below: str = ""
    keys: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    line_id: str = ""
    id_line: int = 0  # where an id belongs

    @property
    def day(self) -> str:
        return self.keys["on"][0] if "on" in self.keys else self.doc[:10]

    @property
    def node(self) -> str:
        return f"log.{self.doc[:10]}.{self.line_id}"

    @property
    def by(self) -> str:
        return self.keys.get("by", ("",))[0]

    def refs(self, key: str) -> list[str]:
        return list(dict.fromkeys(i for value in self.keys.get(key, ()) for i in re.findall(r"\^([a-z0-9]+)", value)))


class WrongLine(ValueError):
    """Says why, and never what stands in the line."""


def is_day(name: str) -> bool:
    return name.endswith(".md") and is_date(name[:-3])


def conflict_line(text: str) -> int:
    """The line where a merge left its mark; 0 = none."""
    found = _CONFLICT.search(text)
    return text.count("\n", 0, found.start()) + 1 if found else 0


# ---- one line -----------------------------------------------------------------------------------


def type_named(heading: str) -> str:
    """The type of the lines below a heading; "" when it is none of the log."""
    return SECTIONS.get(unicodedata.normalize("NFC", heading).strip().rstrip(":").casefold(), "")


def _section(place: Mapping[str, Any]) -> str:
    return next((found for part in reversed(str(place["section"]).split(" > ")) if (found := type_named(part))), "")


def _split_group(text: str) -> tuple[str, str] | None:
    """The text before a last pair of parentheses, and what stands in it."""
    depth = 0
    for at in range(len(text) - 1, -1, -1):
        depth += (text[at] == ")") - (text[at] == "(")
        if depth == 0:
            return text[:at].rstrip(), text[at + 1:-1].strip()
    return None


def _pairs(group: str) -> list[tuple[str, str]]:
    """Cut only where a comma outside of parentheses is followed by a key, so a value may hold commas."""
    cuts, depth = [-1], 0
    for at, char in enumerate(group):
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0 and _KEY.match(group[at + 1:].lstrip()):
            cuts.append(at)
    found = []
    for start, end in zip(cuts, [*cuts[1:], len(group)], strict=True):
        part = group[start + 1:end].strip()
        key = _KEY.match(part)
        if key is None:
            raise WrongLine("a key and a colon belong before each value in the parentheses")
        found.append((key[1], part[key.end():].strip()))
    return found


def _keys(text: str, kind: str) -> tuple[str, dict[str, tuple[str, ...]]]:
    pairs: list[tuple[str, str]] = []
    while text.endswith(")") and (cut := _split_group(text)) and _KEY.match(cut[1]):
        text, pairs = cut[0], [*_pairs(cut[1]), *pairs]
    if any(key in _KNOWN for key in re.findall(r"\(\s*([a-z][a-z_]*)\s*:(?!//)", text)):
        raise WrongLine("the parentheses with keys are not closed, or do not stand at the end of the line")
    allowed = (*_OWN[kind], *_COMMON)
    keys: dict[str, tuple[str, ...]] = {}
    for given, value in pairs:
        key = _ALIAS.get(given, given)
        if key not in allowed:
            raise WrongLine(f"a line of this section has no key {given!r}; it can have: {', '.join(allowed)}")
        if not value:
            raise WrongLine(f"{given!r} has no value")
        if key in keys and key not in _MANY:
            raise WrongLine(f"{given!r} stands there twice")
        keys[key] = (*keys.get(key, ()), value)
    return text, keys


def lesson_parts(said: str) -> tuple[str, str] | None:
    """What happened, and what to do next time."""
    parts = re.split(r"\s+(?:->|→)(?:\s+|$)", said)
    return (parts[0], parts[1]) if len(parts) == 2 and all(p.strip() for p in parts) else None


def _check(kind: str, said: str, keys: Mapping[str, tuple[str, ...]]) -> None:
    for key in _DATES:
        if key in keys and not is_date(keys[key][0]):
            raise WrongLine(f"{key!r} is no date like 2026-12-18")
    for key in _REFS:
        if any(not _REFS_ONLY.fullmatch(value) for value in keys.get(key, ())):
            raise WrongLine(f"{key!r} takes the id of another line, like ^k3f9")
    by = keys.get("by", ("",))[0]
    if by not in ("", PERSON, AGENT, GIT):
        raise WrongLine(f"'by' is {PERSON}, {AGENT} or {GIT}")
    if by == GIT and not ("repo" in keys and "commits" in keys and all(_COMMITS.fullmatch(c) for c in keys["commits"])):
        raise WrongLine("a line by git names its repo and its commit (7 to 40 of 0-9 and a-f)")
    if kind == DECISION:
        state = keys.get("state", (VALID,))[0]
        if state not in (OPEN, VALID):
            raise WrongLine(f"the state of a decision is {OPEN} or {VALID}")
        if state == OPEN and (missing := [k for k in ("owner", "default") if k not in keys]):
            raise WrongLine(f"an open decision needs: {', '.join(missing)}")
        if state == OPEN and "replaces" in keys:
            raise WrongLine("an open decision replaces nothing")
    if kind == LESSON and lesson_parts(said) is None:
        raise WrongLine("a lesson says what happened -> what to do next time, with one arrow and both sides")


def _read(line: Line) -> Line:
    rows = line.text.split("\n")
    end = next((n for n, row in enumerate(rows[1:], start=1) if _BELOW.match(row)), len(rows))
    said = unicodedata.normalize("NFC", " ".join(row.strip() for row in [_ITEM.sub("", rows[0]), *rows[1:end]]).strip())
    name = _PROJECT.match(said)
    project = " ".join(name[1].split()) if name else ""
    if name is None or project in ("", "x", "X"):
        raise WrongLine("a line starts with its project: - [project] text")
    if len(project) > 60 or "|" in project:
        raise WrongLine("the name of a project has at most 60 characters and no |")
    said = said[name.end():].strip()
    found = _ID.search(said)
    if found:
        said = said[: found.start()].rstrip()
    elif _NO_ID.search(said):
        raise WrongLine("an id is ^ and 2 to 12 small letters and digits")
    said, keys = _keys(said, line.type)
    if not said:
        raise WrongLine("the line says nothing after its project")
    _check(line.type, said, keys)
    below = " ".join(" ".join(row.split()) for row in rows[end:])
    return replace(
        line, project=project, said=said, below=below, keys=keys, line_id=found[1] if found else "", id_line=line.number + end - 1)


def _id_of(text: str) -> str:
    """The id in a line that is wrong otherwise."""
    found = next((m for row in text.split("\n") if (m := _ID.search(row.rstrip()))), None)
    return found[1] if found else ""


@dataclass(frozen=True)
class Day:
    lines: tuple[Line, ...] = ()
    wrong: tuple[Wrong, ...] = ()
    left_out: tuple[str, ...] = ()  # ids of wrong lines: they stand there, only not understood


def _strays(kind: str, block: str) -> Iterable[tuple[int, str]]:
    """Rows of a block that is no line of the log, but that look like one: somebody meant them. An example in a fence is none."""
    fenced = outline_of(block).fenced
    for more, row in enumerate(block.split("\n")):
        if more + 1 not in fenced and _LOOKS.match(row) and (more == 0 or _BELOW.match(row)):
            if kind:
                yield more, "a line of its own is not indented" if more else "a line starts with '- '"
            elif not _TICKED.match(row) or _id_of(row):
                yield more, f"it stands below no heading of the log; there are: {', '.join(HEADINGS.values())}"


def read_day(doc: str, text: str) -> Day:
    lines: list[Line] = []
    wrong: list[Wrong] = []
    left_out: list[str] = []
    for chunk in chunk_list_lines("", doc, text):
        number, block = int(chunk.locator["line"]), chunk.text
        kind = _section(chunk.locator)
        joined = " ".join(row.strip() for row in block.split("\n"))
        if values := find_values(block) or find_values(joined) or find_values(str(chunk.locator["section"])):
            wrong.append(Wrong(doc, number, f"it looks like a value that must not be stored ({values[0].kind})", hidden=True))
            left_out.append(_id_of(block))
            continue
        if not (kind and _ITEM.match(block)):
            rows = block.split("\n")
            for more, why in _strays(kind, block):
                wrong.append(Wrong(doc, number + more, why))
                left_out.append(_id_of(rows[more]))
            continue
        try:
            lines.append(_read(Line(doc, number, kind, chunk.locator, block)))
        except WrongLine as exc:
            wrong.append(Wrong(doc, number, str(exc)))
            left_out.append(_id_of(block))
            continue
        for more, row in enumerate(block.split("\n")[1:], start=1):
            if _LOOKS.match(row) and _BELOW.match(row) and _ID.search(row.rstrip()):
                wrong.append(Wrong(doc, number + more, "a line of its own is not indented"))
                left_out.append(_id_of(row))
    return Day(tuple(lines), tuple(wrong), tuple(i for i in left_out if i))


# ---- the lines of all days ----------------------------------------------------------------------


def fitting(days: Sequence[Day]) -> tuple[list[Line], list[Wrong]]:
    """The lines whose ids and references hold together. What leans on a wrong line is wrong too."""
    lines: list[Line] = []
    wrong = [w for day in days for w in day.wrong]
    first: dict[str, Line] = {}
    for line in (x for day in days for x in day.lines):
        if line.line_id and line.line_id in first:
            there = first[line.line_id]
            wrong.append(Wrong(
                line.doc, line.number, f"its id stands already in {there.doc}, line {there.number}; each line has an id of its own"))
            continue
        if line.line_id:
            first[line.line_id] = line
        lines.append(line)
    while True:
        known = {x.line_id: (n, x) for n, x in enumerate(lines) if x.line_id}
        bad = {n: why for n, line in enumerate(lines) if (why := _reference_problem(n, line, known))}
        if not bad:
            return lines, sorted(wrong, key=lambda w: (w.doc, w.line))
        wrong += [Wrong(lines[n].doc, lines[n].number, why) for n, why in bad.items()]
        lines = [x for n, x in enumerate(lines) if n not in bad]


def _reference_problem(at: int, line: Line, known: Mapping[str, tuple[int, Line]]) -> str:
    for key, types in _REFS.items():
        for other in line.refs(key):
            if other == line.line_id:
                return f"{key!r} names the line itself"
            if other not in known:
                return f"{key!r} names ^{other}, which is no readable line of this log"
            there, target = known[other]
            if target.type not in types:
                return f"{key!r} is for a line of: {', '.join(types)}; ^{other} is: {target.type}"
            if key in ("replaces", "corrects") and there > at:
                return f"{key!r} names ^{other}, which is written later"
            if key == "ends" and line.day < target.day:
                return f"it ends ^{other} before that was noted"
    return ""


# ---- writing a line ------------------------------------------------------------------------------


def given_line(kind: str, given: str) -> Line:
    """A line that somebody wants to add, with or without its dash. Raises `WrongLine`."""
    if "\n" in given.strip() or "\r" in given.strip():
        raise WrongLine("one line at a time")
    text = " ".join(given.split())
    if not text.isprintable():
        raise WrongLine("it has characters that cannot be shown")
    if values := find_values(text):
        raise WrongLine(f"it looks like a value that must not be stored ({values[0].kind})")
    return _read(Line("", 1, kind, {}, text if _ITEM.match(text) else f"- {text}"))


def shared(line: Line) -> str:
    """A lesson as another knowledge base gets it: without who wrote it, its ties, tickets, commits and sessions."""
    keys = [f"{key}: {', '.join(line.keys[key])}" for key in ("when", "files") if key in line.keys]
    return f"[{line.project}] {line.said}" + (f" ({', '.join(keys)})" if keys else "")


def completed(line: Line, by: str, line_id: str, session: str = "") -> str:
    """The line as it goes into the file: with who wrote it, if that is known, and with its id. `session`: of the AI that writes it."""
    found = _ID.search(line.text)
    text = line.text[: found.start()].rstrip() if found else line.text
    who = [f"by: {by}"] if by and not line.by else []
    who += [f"session: {session}"] if session and (line.by or by) == AGENT else []
    if who:
        text = f"{text[:-1].rstrip()}, {', '.join(who)})" if line.keys else f"{text} ({', '.join(who)})"
    return f"{text} ^{line_id}"


def placed(text: str, doc: str, kind: str, rows: Sequence[str]) -> str:
    """The text of a day with these rows as the last below their heading, and every other byte as it was."""
    text = text or f"# {doc[:10]}\n"
    end = "\r\n" if "\r\n" in text else "\n"
    text += "" if text.endswith("\n") else end
    lines = text.split("\n")
    headings, spot, inside = outline_of(text).headings, 0, False
    for number, line in enumerate(lines, start=1):
        if heading := headings.get(number):
            inside = type_named(heading.title) == kind
        if inside and line.strip():
            spot = number
    if not spot:
        return text + ("" if not lines[-2].strip() else end) + end.join([f"## {HEADINGS[kind]}", *rows, ""])
    return "\n".join([*lines[:spot], *(row + end[:-1] for row in rows), *lines[spot:]])


def without(text: str, lines: Iterable[Line]) -> str:
    """The text of a day without these lines, and every other byte as it was."""
    gone = {row for line in lines for row in range(line.number, line.number + line.text.count("\n") + 1)}
    return "\n".join(row for number, row in enumerate(text.split("\n"), start=1) if number not in gone)


def with_ids(text: str, new: Mapping[int, str]) -> str:
    """The text of a file with an id at the end of these lines, and every other byte as it was."""
    rows = text.split("\n")
    for number, line_id in new.items():
        row = rows[number - 1]
        bare = row.rstrip()
        rows[number - 1] = f"{bare} ^{line_id}{row[len(bare):]}"
    return "\n".join(rows)


# ---- the rows -----------------------------------------------------------------------------------

Row = dict[str, Any]
Cited = tuple[str, str, str]  # file, heading, hash of the text


@dataclass(frozen=True)
class Drawn:
    table: str
    row: Row
    evidence: tuple[Row, ...]

    @property
    def key(self) -> str:
        return row_key_for_row(self.table, self.row)


def _cites(line: Line) -> Cited:
    return line.doc, str(line.place["section"]), hashlib.sha256(line.text.strip().encode("utf-8")).hexdigest()


def cited_by(where: Mapping[str, Any], anchor: Mapping[str, Any]) -> Cited:
    """The same for a stored piece of evidence."""
    return str(where.get("doc_id")), str(where.get("section")), str(anchor.get("sha256"))


def draw(
    lines: Sequence[Line],
    source: str,
    kind: str,
    *,
    lifted: Collection[str] = (),
    refuted: Collection[str] = (),
    cited: Mapping[str, Collection[Cited]] | None = None,
    marks: Mapping[str, Row] | None = None,
    alone: bool = False,
) -> list[Drawn]:
    """The rows of these lines. A line without a person or a commit behind it gives `heuristic` rows only.

    `lifted` and `refuted`: nodes that a person passed, or a review refuted, as they are now. `cited`: what proves
    a project so far; that stays while the line is there. `marks`: what looking for the commit of a line gave.
    `alone`: only the nodes of these lines, whatever they name.
    """
    by_id = {line.line_id: line for line in lines}
    drawn: list[Drawn] = []

    def good(line: Line) -> bool:
        return line.by == PERSON or line.node in lifted or "commit_seen" in (marks or {}).get(line.node, ())

    def add(table: str, row: Row, proof: Iterable[Line], sure: bool) -> None:
        row = {**row, "origin": "extract", "confidence": TOOL_CHECKED if sure else "heuristic"}
        key = row_key_for_row(table, row)
        drawn.append(Drawn(table, row, tuple(
            {"row_key": key, "seq": n, "kind": kind, "source": source, "locator_json": canonical_json(dict(line.place)),
             "anchor_json": canonical_json({"sha256": _cites(line)[2]})}
            for n, line in enumerate(proof, start=1))))

    def tie(line: Line, rel: str, dst: str) -> None:
        add("edge", {"src": line.node, "rel": rel, "dst": dst}, [line], good(line))

    ended: dict[str, Line] = {}
    for line in sorted(lines, key=lambda x: x.day):
        if line.node not in refuted:
            for target in line.refs("ends"):
                ended.setdefault(target, line)
    # A proposal can supersede an unconfirmed lesson. A confirmed lesson needs a confirmed correction.
    corrected = {target: line for line in lines if line.node not in refuted for target in line.refs("corrects")
                 if target in by_id and (good(line) or not good(by_id[target]))}

    projects: dict[str, list[Line]] = {}
    for line in lines:
        projects.setdefault(line.project, []).append(line)
        end = ended.get(line.line_id) or corrected.get(line.line_id)
        label, summary, attrs = said_by(line, end, (marks or {}).get(line.node))
        add("node", {"id": line.node, "type": line.type, "label": label, "summary": summary, "attrs_json": canonical_json(attrs)},
            [line, *([end] if end else [])], good(line) and (end is None or good(end)))
    if alone:
        return drawn
    for name, of_it in projects.items():
        best = [x for x in of_it if good(x)] or of_it
        before = (cited or {}).get(f"project.{name}", ())
        proof = next((x for x in best if _cites(x) in before), best[0])
        add("node", {"id": f"project.{name}", "type": "project", "label": name, "summary": "", "attrs_json": "{}"}, [proof], good(proof))
    for line in lines:
        tie(line, "in_project", f"project.{line.project}")
        for other in dict.fromkeys(line.refs("from") + line.refs("ends")):
            tie(line, "learned_from" if line.type == LESSON else "follows", by_id[other].node)
        for rel in ("replaces", "corrects"):
            for other in line.refs(rel):
                if rel == "replaces" and good(by_id[other]) and not good(line):
                    continue  # nobody confirmed it, so what a person decided stays in force
                tie(line, rel, by_id[other].node)
        for number, given in enumerate(line.keys.get("rejected", ()), start=1):
            cut = _split_group(given) if given.endswith(")") else None
            name, why = cut if cut and cut[0] and cut[1] else (given, "")
            option = f"option.{line.doc[:10]}.{line.line_id}.{number}"
            attrs = {"rejected_because": why} if why else {}
            add("node", {"id": option, "type": "option", "label": name, "summary": "", "attrs_json": canonical_json(attrs)}, [line], good(line))
            add("edge", {"src": option, "rel": "option_of", "dst": line.node}, [line], good(line))
    return drawn


def said_by(line: Line, end: Line | None = None, mark: Row | None = None) -> tuple[str, str, Row]:
    """Label, summary and attributes. `end`: the line that ended this one, or that corrects it."""
    attrs: Row = {"day": line.day, "line_id": line.line_id, "project": line.project}
    for key, values in line.keys.items():
        if key not in ("on", "rejected", *_REFS):
            attrs[_FIELD.get(key, key)] = ", ".join(values)
    label, more = line.said, [line.keys.get(k, ("",))[0] for k in ("result", "why")]
    is_open = line.type == DECISION and line.keys.get("state") == (OPEN,)
    if line.type == DECISION:
        attrs["state"] = OPEN if is_open else VALID
        attrs = {"question": line.said, **attrs} if is_open else {"decided_by": NOT_RECORDED, **attrs}
    if not is_open:
        attrs[_DAY[line.type]] = line.day
    if line.type in (TODO, WAITING):
        attrs["status"] = "ended" if end else "open"
        if end:
            attrs["ended_on"] = end.day
    if line.type == LESSON and (both := lesson_parts(line.said)):
        attrs["happened"], attrs["next_time"] = both
        if end:
            attrs["corrected_by"] = end.node
        corrected = f"[corrected by {end.node}] " if end else ""
        when = line.keys.get("when", ("",))[0]
        if when and any(when in part for part in both):
            when = ""
        label, more = both[1], [f"{corrected}{both[0]} -> {both[1]}", when]
    if line.type == DECISION and line.by != PERSON and line.refs("replaces"):
        # The same before and after a person confirms it: their yes is to these words.
        more.append(f"[says that it replaces {', '.join('^' + x for x in line.refs('replaces'))}]")
    more = [x for x in [*more, line.below] if x]
    if mark:
        attrs |= mark
        more.append(f"[commit found {mark['commit_seen']}]" if "commit_seen" in mark else f"[commit not proven: {mark['commit_note']}]")
    # An answer shows the summary in place of the label, so it says both.
    return label, "; ".join(more if line.type == LESSON or not more else [label, *more]), attrs
