"""What drawing the map found, as plain data: the input of `write_map`.

Lines are 1-based and inclusive, paths are relative to the source, an empty qualified name is
the file itself. `exact` means the analyzer is certain; otherwise the row is only `heuristic`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

from gungye_wiki.domain.node_id import new_id


def exclusion_entries(places: Iterable[tuple[str, str, int]]) -> dict[str, str]:
    """One index entry per excluded site. The ordinal distinguishes calls on the same line."""
    return {f"excluded.{kind}.{i}.{quote(path)}": str(line) for i, (kind, path, line) in enumerate(places)}


def excluded_places(inputs: Mapping[str, str]) -> dict[str, list[str]]:
    places: dict[str, list[str]] = {}
    for key, line in inputs.items():
        if key.startswith("excluded.") and line.isdecimal():
            parts = key.split(".", 3)
            if len(parts) == 4:
                places.setdefault(parts[1], []).append(f"{unquote(parts[3])}:{line}")
    return places


@dataclass(frozen=True)
class CodePlace:
    """A definition: a function, or the whole file when `qualname` is empty."""

    source: str
    path: str
    qualname: str
    line: int
    line_end: int
    kind: str = "function"  # function | class; a place without a name is a module
    comment: str = field(default="", compare=False)  # what the comment above it says
    signature: str = field(default="", compare=False)  # as `signatures.encode` writes it; "" when not read

    @property
    def node_id(self) -> str:
        return new_id(self.kind if self.qualname else "module", self.source, self.path, self.qualname)


@dataclass(frozen=True)
class MapCall:
    """A relation inside one source: `calls`, or `overrides` (a method and the interface
    method it stands for). `line` is the statement that shows it."""

    rel: str
    src: CodePlace
    dst: CodePlace
    line: int
    line_end: int
    name: str = ""  # the called name as written
    exact: bool = True
    copy: tuple[str, int] | None = None
    candidates: tuple[str, ...] = ()  # node IDs of the possible targets


_TEST_FOLDERS = frozenset("test tests testing __tests__ __mocks__ mocks stubs e2e cypress".split())
_TEST_FILE = re.compile(
    r"(?:^|[-_.])(?:test|tests|spec|stub|stubs|mock|mocks|fake|fakes)[-_.]|^conftest\.py$"
    r"|(?:Test|Tests|TestCase|IT|Stub|Mock)\.\w+$|^(?:Mock|Stub|Fake)[A-Z]")


def is_test_file(path: str) -> bool:
    """Tests, mocks and stubs by their usual names: production code never calls what they define."""
    *folders, name = path.split("/")
    return any(f.lower() in _TEST_FOLDERS for f in folders) or _TEST_FILE.search(name) is not None


@dataclass(frozen=True)
class OpenCall:
    """A call that means one of `candidates`, and no tool could say which. It becomes a gap row
    only when it is filled."""

    at: CodePlace
    line: int
    line_end: int
    name: str
    candidates: tuple[CodePlace, ...]
    waits: int = 1  # the same statement written several times in one function
    tool: str = ""


@dataclass(frozen=True)
class CallKey:
    """What a call asks for. Leave a part empty when it could not be read from the code."""

    method: str = ""
    path: str = ""
    base: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"method": self.method, "path": self.path, "base": self.base}


@dataclass(frozen=True)
class MapRoute:
    source: str
    method: str
    template: str  # `/orders/{}`: one leading slash, `{}` for a variable, no query
    path: str
    line: int
    line_end: int
    handler: CodePlace | None = None
    exact: bool = True
    environment: str = ""  # where the path holds, when settings files give several
    settings: tuple[tuple[str, int], ...] = ()  # file and line of the settings in the path
    read_by: str = ""  # the program that is not ours and read it; such a route is never exact
    before: tuple[CodePlace, ...] = ()  # functions without a name that take the request before the handler


@dataclass(frozen=True)
class MapLink:
    """One call statement joined to exactly one route; the route must be in the same result."""

    caller: CodePlace
    line: int
    line_end: int
    server: str
    method: str
    template: str
    exact: bool = True
    said: tuple[tuple[str, str], ...] = ()  # (file, text) of the buttons that start this request and no other

    column: int | None = None
    waits: bool | str | None = None


@dataclass(frozen=True)
class MapScreen:
    """A file that shows titles or buttons; `line` is where the first of them stands."""

    source: str
    path: str
    line: int
    line_end: int
    titles: tuple[str, ...]
    buttons: tuple[str, ...] = ()


@dataclass(frozen=True)
class MapUse:
    """A place that certainly uses a named thing (a queue); the thing is drawn with it."""

    rel: str
    src: CodePlace
    line: int
    line_end: int
    type: str
    owner: str  # the source in the id of the thing
    name: str
    attrs: Mapping[str, str] = field(default_factory=dict)
    column: int | None = None
    waits: bool | str | None = None


@dataclass(frozen=True)
class MapGap:
    """One statement the tool could not join. `at` is the enclosing function.

    A gap of the whole source (`per_source`: a missing base address, files that could not be
    parsed) is one row however many places wait for it; its id does not name a file.
    `route` ("GET /orders/{}") makes a route of the same map the start of the missing relation.
    """

    at: CodePlace
    line: int
    line_end: int
    kind: str  # http | ...
    reason: str  # a code from the pack's [gap_reasons]
    rel: str  # the relation, or the node type, that would close it
    key: CallKey = CallKey()
    raw: str = ""  # a name; never a source line or a literal value
    candidates: tuple[str, ...] = ()
    waits: int = 1
    tool: str = ""
    per_source: bool = False
    route: str = ""
    places: tuple[tuple[str, int, int], ...] = ()  # path, first and last line, representative first


@dataclass(frozen=True)
class SourceIndex:
    """One source that was read. Leave out a source that failed: nothing of it is deleted."""

    source: str
    commit: str
    analyzers: Mapping[str, str] = field(default_factory=dict)  # name -> version
    coverage: Mapping[str, str] = field(default_factory=dict)  # kind -> full | partial | none
    methods: Mapping[str, str] = field(default_factory=dict)  # kind -> server | mixed | parse | none
    unread: frozenset[str] = frozenset()  # files that could not be read or parsed: their rows stay
    called: frozenset[str] | None = None  # files whose calls were read; None = not this time, their rows stay
    inputs: Mapping[str, str] = field(default_factory=dict)  # what was read -> hash of all it depends on
    unaccounted: Mapping[str, int] | None = None  # file -> calls read that are nowhere; None = not counted this time


@dataclass(frozen=True)
class CodeMap:
    indexes: tuple[SourceIndex, ...]
    routes: tuple[MapRoute, ...] = ()
    links: tuple[MapLink, ...] = ()
    gaps: tuple[MapGap, ...] = ()
    calls: tuple[MapCall, ...] = ()
    uses: tuple[MapUse, ...] = ()
    open_calls: tuple[OpenCall, ...] = ()
    screens: tuple[MapScreen, ...] = ()
    # (source, path) -> every definition of a file whose calls were read
    defined: Mapping[tuple[str, str], tuple[CodePlace, ...]] = field(default_factory=dict)
    unplaced: tuple[str, ...] = ()  # sentences: a name that several definitions have, and no line tells which is meant
    # The same for named files of a source whose calls are kept: for names and signatures, not for comments or renames.
    declared: Mapping[tuple[str, str], tuple[CodePlace, ...]] = field(default_factory=dict)
    # Source -> the files that Noir did not look at this time, None for all of them: its rows there stay as they are.
    left: Mapping[str, frozenset[str] | None] = field(default_factory=dict)
