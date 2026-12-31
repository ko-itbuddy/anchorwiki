"""Client calls, server routes and the rule that joins them. Nothing is guessed.

A path is a tuple of segments; `PARAM` stands for one whole path parameter, and `{name}` for one
that is known by the setting that fills it. A call is
linked only when a configured binding ties its base URL to a server source and that
server has exactly one route for it; everything else becomes a gap with a reason code.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from gungye_wiki.domain.signs import is_word

PARAM = "{}"
ANY_VERB = "ANY"
SCREEN = "SCREEN"  # verb of a screen of an app, and of a statement that opens one; never a request to a server
DEFAULT_ENVIRONMENT = "기본"  # of a value in a settings file that names no environment
SAME_ORIGIN = "/"  # base of a call written as a bare absolute path
Path = tuple[str, ...]
Lines = tuple[int, int]  # first and last line, 1-based; (0, 0) = not known


def split_path(text: str) -> Path:
    return tuple(part for part in text.split("/") if part)


def show_path(path: Path) -> str:
    return "/" + "/".join(path)


def is_parameter(part: str) -> bool:
    """`:id`, `{id}`, `{id:int}`, `<id>`, `<int:id>`; not `<path:rest>`, which takes several parts."""
    if part.startswith(":"):
        return is_word(part[1:])
    inside = part[1:-1]
    if part.startswith("{") and part.endswith("}"):
        return is_word(inside.partition(":")[0])
    if part.startswith("<") and part.endswith(">"):
        kind, colon, name = inside.rpartition(":")
        return is_word(name) and kind != "path"
    return False


def address_segments(written: str) -> Path:
    """An address as a design or a file name writes it, each parameter as `PARAM`, also the `[id]` of a file name."""
    return tuple(
        PARAM if part == PARAM or is_parameter(part) or part.startswith("[") and part.endswith("]") and is_word(part[1:-1]) else part
        for part in split_path(written)
    )


@dataclass(frozen=True)
class Binding:
    server: str  # source name that serves this base URL
    prefix: str = ""  # server path the base URL stands for


@dataclass(frozen=True)
class SourceConfig:
    bindings: Mapping[str, Binding] = field(default_factory=dict)
    prefix: str | None = None  # context path; None means read it from the source
    file_prefixes: Mapping[str, str] = field(default_factory=dict)
    branch: str = ""


@dataclass(frozen=True)
class MapConfig:
    bindings: Mapping[str, Binding] = field(default_factory=dict)
    sources: Mapping[str, SourceConfig] = field(default_factory=dict)

    def source(self, name: str) -> SourceConfig:
        return self.sources.get(name, SourceConfig())

    def binding(self, source: str, base: str) -> Binding | None:
        return self.source(source).bindings.get(base, self.bindings.get(base))

    def servers(self) -> set[str]:
        tables = [self.bindings, *(s.bindings for s in self.sources.values())]
        return {b.server for table in tables for b in table.values()}


@dataclass(frozen=True)
class Call:
    repo: str
    file: str
    line: int
    verb: str
    path: Path  # what follows the base URL
    base: str = SAME_ORIGIN
    function: str = ""  # enclosing function, dotted
    via: str = ""  # file:line of the request inside a wrapper
    line_end: int = 0
    function_lines: Lines = (0, 0)
    said: tuple[tuple[str, str], ...] = ()
    env_base: bool = False  # a symbolic Axios base built from environment variable names  # (file, text) of the buttons that start this request and no other

    column: int | None = None
    waits: bool | str | None = None


@dataclass(frozen=True)
class Screen:
    """A file that shows titles or buttons, with the lines of the first of them."""

    repo: str
    file: str
    line: int
    line_end: int
    titles: tuple[str, ...]
    buttons: tuple[str, ...] = ()


@dataclass(frozen=True)
class Route:
    repo: str
    file: str
    line: int
    verb: str
    path: Path
    handler: str
    handler_at: str = ""  # file:line when the handler is not where the route is declared
    ordered: bool = False  # the framework takes the first declared match
    lines: Lines = (0, 0)  # the declaration, annotations included
    handler_file: str = ""  # empty: the handler was not found in the source
    handler_lines: Lines = (0, 0)
    environment: str = ""  # where the path holds, when settings files give several
    settings: tuple[tuple[str, int], ...] = ()  # file and line of the settings in the path
    read_by: str = ""  # the program that is not ours and read it; empty: a reader of this program
    left: bool = False  # found by it in an earlier run and not looked at again: its rows stay as they are
    # The functions without a name that are given to it, as `Nameless.at`, in their order; the last one is the handler when that is "closure".
    nameless: tuple[tuple[str, int, int], ...] = ()
    before: tuple[Before, ...] = ()  # the functions with a name that take the request before the handler


@dataclass(frozen=True)
class Before:
    """`check` of `app.post('/orders', check, save)`."""

    name: str  # as its definition says it, or as it is written at the route when that was not found
    file: str = ""  # empty: not found in the source
    lines: Lines = (0, 0)


@dataclass(frozen=True)
class Nameless:
    """A function that handles requests and that the reader of the calls knows no name for."""

    repo: str
    file: str
    row: int  # where it begins, from 0; the column in UTF-8 bytes
    column: int
    name: str
    lines: Lines
    named: bool = False  # the code has this name for it, in another way than a definition: `exports.list = () => ..`

    @property
    def at(self) -> tuple[str, int, int]:
        return self.file, self.row, self.column


@dataclass(frozen=True)
class Gap:
    side: str  # call | route
    reason: str
    repo: str
    file: str
    line: int
    verb: str = ""
    path: str = ""
    detail: str = ""  # a name (variable, handler, binding); never a source line
    base: str = ""
    candidates: tuple[str, ...] = ()
    line_end: int = 0
    function: str = ""  # enclosing function of a call, dotted
    function_lines: Lines = (0, 0)
    rel: str = ""  # publishes | consumes, when it is a message and not a request that has no target
    read_by: str = ""  # as in Route


@dataclass(frozen=True)
class Link:
    call: Call
    route: Route


@dataclass(frozen=True)
class Registration:
    """A call that declares a route, `app.get("/x", show)`. It is written like a request and is none."""

    file: str
    line: int
    verb: str
    holder: str  # what it is called on, when that is a plain name


@dataclass(frozen=True)
class Use:
    """A function that certainly uses a named thing, e.g. it publishes to a queue: stored as the
    node `<type>.<owner>/<name>` and the relation to it. Uses of one name in several sources meet
    in one node only when they name the same `owner`, the source that a binding gives."""

    rel: str  # publishes | consumes | a pack's own relation
    repo: str
    file: str
    line: int
    line_end: int
    function: str  # enclosing function, dotted; "" = the file
    function_lines: Lines
    type: str  # node type of the thing
    owner: str  # a registered source
    name: str
    attrs: Mapping[str, str] = field(default_factory=dict)  # the fields the pack has for the type

    column: int | None = None
    waits: bool | str | None = None


@dataclass(frozen=True)
class Prefix:
    """A piece of path that a setting of the server puts before its routes, and where it says so."""

    repo: str
    path: str
    file: str
    line: int


@dataclass(frozen=True)
class Unread:
    repo: str
    file: str
    reason: str
    span: Lines = (0, 0)


def _path_matches(call: Path, route: Path) -> bool:
    # A literal call segment may fill a route parameter, never the other way round.
    return len(call) == len(route) and all(r.startswith("{") or r == c for c, r in zip(call, route))


def _at(route: Route) -> str:
    return f"{route.repo}:{route.file}:{route.line}"


def _matching(path: Path, routes: Sequence[Route]) -> list[Route]:
    """Routes for `path`; a route written exactly like it wins over parameter routes."""
    found = [r for r in routes if _path_matches(path, r.path)]
    exact = [r for r in found if r.path == path]
    if not exact:
        return found
    shadowing = [
        r for r in found
        if r.ordered and r.path != path
        and any(r.file == e.file and r.line < e.line and r.verb == e.verb for e in exact)
    ]
    return exact + shadowing


def _could_serve(call: Call, route: Route) -> bool:
    size = len(call.path)
    return (
        size > 0
        and route.verb in (call.verb, ANY_VERB)
        and len(route.path) >= size
        and _path_matches(call.path, route.path[len(route.path) - size:])
    )


@dataclass(frozen=True)
class Fit:
    """How well a server and a prefix explain the calls to one base address."""

    prefix: str
    calls: int  # that have a route
    exact: int  # of these, without a word of the call standing for a route parameter


def _fit(calls: Sequence[Call], routes: Sequence[Route], prefix: Path) -> Fit:
    by_size: dict[int, list[Route]] = {}
    for route in routes:
        by_size.setdefault(len(route.path), []).append(route)
    found = exact = 0
    for call in calls:
        path = prefix + call.path
        there = [r for r in by_size.get(len(path), ()) if r.verb in (call.verb, ANY_VERB) and _path_matches(path, r.path)]
        found += bool(there)
        exact += any(r.path == path for r in there)
    return Fit(show_path(prefix) if prefix else "", found, exact)


def fit_of(calls: Sequence[Call], routes: Sequence[Route], prefix: str) -> Fit:
    """How many of the calls have a route of this server when their base stands for `prefix`."""
    return _fit(calls, routes, split_path(prefix))


def fitting_prefixes(calls: Sequence[Call], routes: Sequence[Route], limit: int = 20) -> list[Fit]:
    """The prefixes with which most calls have a route, the best first.

    Calls times routes gives the counts; only the best are then counted in full, with the routes
    that have a parameter inside the prefix.
    """
    seen: dict[Path, set[int]] = {}
    for number, call in enumerate(calls):
        for route in routes:
            if _could_serve(call, route):
                prefix = route.path[: len(route.path) - len(call.path)]
                if PARAM not in prefix:
                    seen.setdefault(prefix, set()).add(number)
    likely = sorted(seen, key=lambda p: (-len(seen[p]), len(p), p))[:limit]
    return sorted((_fit(calls, routes, p) for p in likely), key=lambda f: (-f.calls, -f.exact, len(f.prefix), f.prefix))


def join(
    calls: Sequence[Call], routes: Sequence[Route], config: MapConfig
) -> tuple[list[Link], list[Gap], list[Route]]:
    """Return the links, the calls that could not be joined and the routes nobody calls."""
    links: list[Link] = []
    gaps: list[Gap] = []
    reached: set[Route] = set()

    def gap(call: Call, reason: str, path: Path, detail: str, candidates: Sequence[Route]) -> None:
        gaps.append(Gap(
            "call", reason, call.repo, call.file, call.line, call.verb, show_path(path), detail,
            call.base, tuple(_at(r) for r in candidates),
            call.line_end, call.function, call.function_lines,
        ))

    for call in calls:
        # A screen is opened by the app that has it; no setting says so.
        binding = Binding(call.repo) if call.verb == SCREEN else config.binding(call.repo, call.base)
        if binding is None:
            candidates = [r for r in routes if _could_serve(call, r)]
            if call.env_base:
                gap(call, "url_dynamic", call.path, call.base, candidates)
            else:
                needed = f'[sources.{call.repo}.bindings] "{call.base}" = {{ server = "?" }}'
                gap(call, "unbound_base", call.path, needed, candidates)
            continue
        path = split_path(binding.prefix) + call.path
        same_path = _matching(path, [r for r in routes if r.repo == binding.server and (r.verb == SCREEN) == (call.verb == SCREEN)])
        matches = [r for r in same_path if r.verb in (call.verb, ANY_VERB)]
        reached.update(matches)
        if len(matches) == 1:
            links.append(Link(call, matches[0]))
        elif matches:
            gap(call, "ambiguous_route", path, binding.server, matches)
        else:
            gap(call, "verb_mismatch" if same_path else "no_route", path, binding.server, same_path)
    # A route that has one path for each environment is called when one of them is.
    called = {(r.repo, r.file, r.line, r.verb, r.handler) for r in reached if r.environment}
    return links, gaps, [
        r for r in routes
        if r not in reached and not (r.environment and (r.repo, r.file, r.line, r.verb, r.handler) in called)
    ]
