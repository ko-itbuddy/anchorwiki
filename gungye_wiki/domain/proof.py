"""What the cited lines of a hand-written relation must show (pure text rules, no reading).

They do not decide whether a claim is true, a reviewer does. They make sure that the line it rests
on is cited, so that the reviewer reads it and the row goes stale when it changes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from gungye_wiki.domain.qualified_name import without_types

_URL = re.compile(r"[A-Za-z][\w+.-]*://(?:[^/@\s]*@)?(\[[^\]]*\]|[^:/?#\s]*)(?::(\d+))?")
_THIS_MACHINE = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "[::1]", "::1", "host.docker.internal"})
_USUAL_PORT = {"http": "80", "https": "443"}
_COMMENT = re.compile(r"\s*(?:#|//|/\*|\*|--|<!--|;)")
_IDENTIFIER = r"[A-Za-z_$][\w$]*"
_ACCESS = r"(?:\?\.|(?<!\.)\.|\?->|->|::)"
_ACCESS_BEFORE = re.compile(rf"{_ACCESS}\s*\Z")
_OWN = frozenset({"this", "self", "static", "super", "parent", "cls"})


@dataclass(frozen=True)
class Host:
    name: str
    port: str  # only for this machine, where the name says nothing

    @property
    def said(self) -> str:
        return f"the port {self.port} of this machine" if self.port else f"the host {self.name!r}"


def host_of(base: str) -> Host | None:
    """The host that an absolute base address names; None when it names none or a variable part."""
    found = _URL.search(base)
    if found is None or not found[1] or any(c in found[1] for c in "{}$<>%"):
        return None
    name = found[1].lower()
    if name in _THIS_MACHINE:
        return Host(name, found[2] or _USUAL_PORT.get(base[found.start():].partition(":")[0].lower(), "?"))
    return Host(name, "")


def names_host(host: Host, text: str) -> bool:
    """A line that is no comment has the whole host name, or sets the port of this machine."""
    for line in text.splitlines():
        if _COMMENT.match(line):
            continue
        if not host.port:
            if re.search(rf"(?<![\w.-]){re.escape(host.name)}(?![\w-]|\.\w)", line, re.IGNORECASE):
                return True
        elif re.search(rf"(?<!\d){host.port}(?!\d)", line) and re.search(
            rf"port|listen|expose|bind|:{host.port}(?!\d)", line, re.IGNORECASE
        ):
            return True
    return False


def receivers_of(name: str, statement: str) -> list[str] | None:
    """What stands before the called name wherever the statement has it; [] = it is called alone.

    None when the statement does not show the name. A receiver without a name of its own is "".
    """
    found, seen = [], False
    for match in re.finditer(rf"(?<![\w$]){re.escape(name)}(?![\w$])", statement):
        seen = True
        before = statement[max(0, match.start() - 2000) : match.start()].rstrip()  # a long literal before it costs no time
        if re.search(rf"(?:{_ACCESS}|\[['\"])$", before):
            word = re.search(rf"({_IDENTIFIER})\s*(?:\([^()]*\))?\s*(?:{_ACCESS}|\[['\"])$", before)
            found.append(word[1] if word else "")
    return found if seen else None


def _before_brackets(text: str, at: int) -> int:
    """Where the name ends that `(...)` and `[...]` before `at` belong to: they hold arguments or an index."""
    while True:
        while at and (text[at - 1].isspace() or text[at - 1] == "!"):
            at -= 1
        if not at or text[at - 1] not in ")]":
            return at
        depth = 0
        while at:
            at -= 1
            depth += (text[at] in ")]") - (text[at] in "([")
            if not depth:
                break


def chain_of(name: str, statement: str) -> set[str]:
    """Every name in what the called name hangs on: `a.b(x).c()` -> a and b for `c`. Not `this` and the like."""
    found: set[str] = set()
    for match in re.finditer(rf"(?<![\w$]){re.escape(name)}(?![\w$])", statement):
        at = match.start()
        while access := _ACCESS_BEFORE.search(statement, max(0, at - 40), at):
            at = _before_brackets(statement, access.start())
            end = at
            while at and (statement[at - 1].isalnum() or statement[at - 1] in "_$"):
                at -= 1
            if at == end:
                break
            found.add(statement[at:end])
    return {w for w in found if w.lstrip("$") not in _OWN}


@dataclass(frozen=True)
class Lines:
    source: str
    path: str
    first: int
    last: int

    def within(self, other: Lines) -> bool:
        return (self.source, self.path) == (other.source, other.path) and other.first <= self.first and self.last <= other.last


def _without(lines: Lines, text: str, *others: Lines) -> str:
    """The cited text without the lines that belong to `others`: a wider range must not bring them back in."""
    kept = [
        line for n, line in enumerate(text.split("\n"), lines.first)
        if not any(replace(lines, first=n, last=n).within(other) for other in others)]
    return "\n".join(kept)


def missing_receiver(
    name: str, statement: str, at: Lines, target: Lines, target_name: str, cited: Iterable[tuple[Lines, str]]
) -> str:
    """Why the cited lines do not show whose `name` is called; "" when one does or none is needed."""
    receivers = receivers_of(name, statement)
    if receivers == [] and (at.source, at.path) == (target.source, target.path):
        return ""
    words = {w for w in receivers or () if w and w not in _OWN} | set(without_types(target_name).split(".")[:-1])
    words.add(target.path.rpartition("/")[2].partition(".")[0])
    if not receivers:
        words.add(name)
    for lines, text in cited:
        text = _without(lines, text, at, target)  # both are always cited, and do not say how they belong together
        if any(re.search(rf"(?<![\w$]){re.escape(w)}(?![\w$])", text, re.IGNORECASE) for w in words):
            return ""
    called = f"{next((w for w in receivers or () if w), 'something')}.{name}" if receivers else name
    return (
        f"no cited line shows that {called!r} at {at.path}:{at.first} is {target_name!r} of {target.path}; add --evidence with the"
        " line of code that decides it, no comment or string (the declaration, assignment, import or setting that names"
        f" {' or '.join(repr(w) for w in sorted(words))}), or leave the gap open"
    )


def missing_none_line(name: str, statement: str, at: Lines, cited: Iterable[tuple[Lines, str]], rest: str) -> str:
    """Why the cited lines do not show that the call means none of the candidates; "" when one does.

    `rest`: the other code lines of the file. When none of them names what the call hangs on, as for a
    global of the language, the call itself says all there is, and it is cited anyway.
    """
    words = chain_of(name, statement) or {name, "extends", "use"}  # called alone or on the object itself: imported or inherited

    def names_one(text: str) -> bool:
        return any(re.search(rf"(?<![\w$]){re.escape(w)}(?![\w$])", text) for w in words)

    if not names_one(rest) or any(names_one(_without(lines, text, at)) for lines, text in cited):
        return ""
    return (
        f"no cited line shows what {name!r} at {at.path}:{at.first} belongs to; add --evidence with the line of code that decides it,"
        f" no comment or string (the declaration, assignment, parameter or import that names {' or '.join(repr(w) for w in sorted(words))}),"
        " or leave the gap open"
    )


_CONSTRUCTORS = frozenset({"constructor", "__init__", "__construct", "<init>"})


def plain_path(path: str) -> str:
    """One spelling for a path inside a source: `./a//b.ts` and `a\\b.ts` are `a/b.ts`."""
    parts: list[str] = []
    for part in path.replace("\\", "/").split("/"):
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return ("/" if path.startswith("/") else "") + "/".join(parts)


def called_as(target: str) -> list[str]:
    """What a call of this node says; a constructor is called by the name of its class."""
    names = without_types(target.rpartition("::")[2]).rpartition("/")[2].split(".")
    return [*names[-2:-1], names[-1]] if names[-1] in _CONSTRUCTORS else names[-1:]


def times_named(words: Iterable[str], text: str) -> int:
    return sum(len(re.findall(rf"(?<![\w$]){re.escape(w)}(?![\w$])", text)) for w in words)


def calls_constructor(target: str, text: str) -> bool:
    """`super(x)`, `new self`: a constructor that is called without its name."""
    names = without_types(target.rpartition("::")[2]).split(".")
    built = names[-1] in _CONSTRUCTORS or len(names) > 1 and names[-1] == names[-2]
    return built and re.search(r"(?<![\w$.])(?:super\s*\(|new\s+(?:self|static)(?![\w$]))", text) is not None


def body_of(name: str, line: str) -> str:
    """What stands behind the head of a definition on its own line: `run(self): go()` -> ` go()`."""
    found = re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", line)
    if found is None:
        return line
    at = found.end()
    if (opened := re.compile(r"[^({]*\(").match(line, at)) and "=>" not in opened[0]:
        at, depth = opened.end(), 1
        while at < len(line) and depth:
            depth += (line[at] == "(") - (line[at] == ")")
            at += 1
    start = re.compile(r"\{|=>").search(line, at) or re.compile(r":(?!:)").search(line, at)
    return line[start.end():] if start else ""


def first_naming(words: Iterable[str], text: str) -> int | None:
    words = list(words)
    return next((n for n, line in enumerate(text.split("\n")) if times_named(words, line)), None)


def gives_other_name(words: Iterable[str], line: str, call: str) -> bool:
    """`import {send as deliver}` for `deliver()`: the line names both, and does not call or define `deliver` itself."""
    words = set(words)
    called = set(re.findall(rf"({_IDENTIFIER})\s*\(", call)) - words
    return bool(times_named(words, line)) and any(re.search(rf"(?<![\w$]){re.escape(c)}(?![\w$]|\s*\()", line) for c in called)
