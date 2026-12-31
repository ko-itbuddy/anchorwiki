"""Ports of the route map: one reader per client or server technology."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Collection, Mapping, Protocol

from gungye_wiki.domain.libraries import Libraries
from gungye_wiki.domain.route_map import Call, Gap, MapConfig, Nameless, Prefix, Registration, Route, Screen, Unread, Use


@dataclass
class ReadResult:
    calls: list[Call] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    unread: list[Unread] = field(default_factory=list)  # wanted files that could not be parsed
    uses: list[Use] = field(default_factory=list)  # any reader may add these; an unsure one is a gap
    prefixes: list[Prefix] = field(default_factory=list)  # settings of a server that its routes already include
    registered: list[Registration] = field(default_factory=list)  # also those that gave no route
    screens: list[Screen] = field(default_factory=list)
    nameless: list[Nameless] = field(default_factory=list)  # also those of a route whose address is not known
    excluded: list[tuple[str, str, int]] = field(default_factory=list)  # reason, file, line

    def request(self, found: Call | Gap) -> None:
        """What was made of one request: a call, or why it is none."""
        if isinstance(found, Call):
            self.calls.append(found)
        else:
            self.gaps.append(found)


class RouteMapReader(Protocol):
    """Reads facts from the files of one repository; `files` maps relative path to text."""

    name: str
    version: str  # changes when the same files would give different facts
    side: str  # "call" or "route": which facts this reader finds
    servers: tuple[str, ...]  # languages of the servers it asks (`ServerUse.language`); () = it only parses

    def language(self, rel_path: str) -> str | None:
        """Language name when this reader wants the file, else None."""
        ...

    def count_sites(self, files: dict[str, str]) -> int:
        """Places that look like a call or route in a plain text search, parser-free."""
        ...

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult: ...


@dataclass
class SourceFiles:
    files: dict[str, str] = field(default_factory=dict)
    languages: dict[str, str] = field(default_factory=dict)  # file -> language
    unread: list[Unread] = field(default_factory=list)


class Wants(Protocol):
    def language(self, rel_path: str) -> str | None: ...


NOIR = "noir"  # its name among the analyzers of a source
NOIR_TITLE = "OWASP Noir"  # for people, with the version behind it


@dataclass
class ProgramRead:
    """What a program that is not ours read of one source. Its routes are never certain, and that it found none proves nothing."""

    program: str  # name and version, for people
    version: str
    routes: list[Route] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    problem: str = ""  # why it did not run whole
    not_given: tuple[str, ...] = ()  # code files that it could not be handed
    file: str = ""  # one file that it was given
    left_out: int = 0  # what it found besides, and what is no address of a request or has no place in the code
    known: int = 0  # routes that a reader of ours found as well; they stay out

    @property
    def not_read(self) -> str:
        """Why it did not read everything, "" when it did."""
        n = len(self.not_given)
        return "; ".join(filter(None, (self.problem, f"{n} code file{'s' * (n != 1)} could not be handed to it" if n else "")))


class RouteProgram(Wants, Protocol):
    """A program on this machine that lists the routes of frameworks no reader reads."""

    name: str
    version: str

    def read(self, repo: str, files: dict[str, str]) -> ProgramRead: ...


class LibraryScan(Wants, Protocol):
    """What a source uses that no reader reads. `language` names the manifests it wants besides the code."""

    version: str  # changes with the list of libraries and with what the readers declare

    def read(self, files: dict[str, str]) -> Libraries: ...


class SourceTree(Protocol):
    def load(self, repo: str, root: str, readers: tuple[Wants, ...]) -> SourceFiles:
        """The files that at least one reader wants."""
        ...


class NamingTree(SourceTree, Protocol):
    def naming(self, repo: str, words: Collection[str]) -> Mapping[str, str]:
        """Path -> text of every committed file that something may run and in which one of these texts stands, whether or not a reader takes it;
        "" when it is not opened."""
        ...


class Readings(Protocol):
    """Keeps on this machine what a reader found in a source; one reading for each pair."""

    program: str  # changes with the code of this program

    def get(self, source: str, reader: str, key: str) -> dict[str, Any] | None:
        """What was kept under exactly this key, else None."""
        ...

    def put(self, source: str, reader: str, key: str, data: dict[str, Any]) -> None: ...
