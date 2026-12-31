"""Ports of the language servers: who answered, and the few questions the map asks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ServerFailed(RuntimeError):
    """A server is missing, did not start, stopped, or did not answer."""


@dataclass(frozen=True)
class Place:
    """Where a name is declared. Rows and byte columns count from 0, as in the parser."""

    file: str  # path in the source; "" when it is outside the files that were given
    row: int
    column: int
    end_column: int
    library: str = ""  # "module::member" when it is a library declaration Gungye Wiki supplies


@dataclass(frozen=True)
class Symbol:
    """What a server says a file declares, with what is declared inside it. Rows count from 0."""

    name: str  # as the server writes it: `save(List<String>, int)`
    kind: int  # SymbolKind of the protocol: 5 is a class, 6 a method, 12 a function
    row: int
    end_row: int
    children: tuple[Symbol, ...] = ()
    detail: str = ""  # what the server writes beside the name: ` : Price`, the type a method of Java gives back


@dataclass(frozen=True)
class FrameworkRoute:
    """A route a framework's own server lists; rows count from 0 and hold its annotation."""

    verb: str
    path: str
    file: str
    row: int
    end_row: int


@dataclass(frozen=True)
class ServerUse:
    """What one language server did for one source. Anything but `used` must be shown."""

    source: str
    language: str
    server: str
    version: str
    state: str  # used | missing | failed | off
    reason: str = ""
    asked: int = 0
    answered: int = 0
    seconds: float = 0.0


@dataclass(frozen=True)
class ValuePlace:
    """One place that names a field, as the server ties it. Rows and byte columns count from 0."""

    file: str
    row: int
    column: int
    end_column: int
    does: str  # uses | sets
    if_empty: str  # what happens there when the field has no value; "unconfirmed" when no tool proved it
    because: str  # `null-error`, `test`, `behind-a-test`, `default`, `handed-out`, `type-error`, or why it is unconfirmed
    seen_row: int  # where that happens: the line of the test, of the error, or of the place itself
    function: tuple[int, int] | None = None  # first and last row of the outermost function around it


@dataclass(frozen=True)
class OpenPlace:
    """A place through which the value may go without the server seeing it."""

    file: str
    row: int
    column: int
    why: str  # whole-object | same-name | claimed-not-null | built-by-position


@dataclass(frozen=True)
class FieldUse:
    """Who names a field. Never "safe": what is `open` or `unread` may hold more."""

    places: tuple[ValuePlace, ...] = ()
    open: tuple[OpenPlace, ...] = ()
    unread: tuple[str, ...] = ()  # what could not be asked or read, in words; places may then be missing


class LanguageServer(Protocol):
    templates: bool  # a .vue file is there whole, so a place in its template can be asked about

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        """Declarations of the name there; [] = the server does not know. Raises ServerFailed."""
        ...

    def implementations(self, file: str, row: int, column: int) -> list[Place]: ...

    def symbols(self, file: str) -> tuple[Symbol, ...]:
        """What the file declares. Raises ServerFailed, also when the server does not know the question."""
        ...

    def declaration(self, file: str, row: int, column: int) -> str:
        """The declaration of the name there, as code of its language; "" when the server gives no code. Raises ServerFailed."""
        ...

    def references(self, file: str, row: int, column: int) -> list[Place]:
        """All places that name what is declared there, the declaration too. Raises ServerFailed."""
        ...

    def if_empty(self, file: str, row: int, column: int) -> FieldUse:
        """Who names the field declared there, and what happens there without a value. For a server opened with `values`.

        Never raises: what the server did not answer stands in `unread`.
        """
        ...

    def tell(self, what: str) -> None:
        """Something a person should know, for the account of this server."""
        ...

    def framework_routes(self) -> list[FrameworkRoute] | None:
        """Routes the framework's server lists, or None when no such server answered."""
        ...


class Servers(Protocol):
    def open(
        self, source: str, language: str, files: dict[str, str], *, routes: bool = True, values: bool = False,
    ) -> LanguageServer | None:
        """A server that has these files, or None; the reason is then in `uses()`. Without `routes` no framework is asked.
        With `values` it checks for null, whatever the project itself has set, and can be asked `if_empty`."""
        ...

    def done(self, server: LanguageServer) -> None:
        """This reader asks no more; what the server did stays in `uses()`."""
        ...

    def left_out(self, source: str) -> dict[str, str]:
        """Files of the source that a server cannot take -> why. The reader is asked again without them."""
        ...

    def uses(self) -> list[ServerUse]: ...

    def close(self) -> None: ...
