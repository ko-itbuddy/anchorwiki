"""Facts a code analyzer reports about source files (the `CodeAnalyzer` port).

Lines are 1-based and inclusive. A qualified name is dotted (`Outer.method`);
the empty string stands for the module itself.
"""

from __future__ import annotations

from dataclasses import dataclass

USES_COMPONENT = "uses_component"  # `<CartList/>`: what is around the tag shows the component


@dataclass(frozen=True)
class SymbolFact:
    """One definition. A name defined twice is reported twice, in source order."""

    kind: str  # node type: function | class | a pack's own type
    qualname: str
    line: int
    line_end: int
    doc: str = ""
    signature_end: int = 0  # last line of the header; 0 means `line`
    signature: str = ""  # parameters and return type, as `signatures.encode` writes them; "" when not read
    bodyless: bool = False  # a header without a body: of an overload, of an interface


@dataclass(frozen=True)
class RefFact:
    """One call or import statement. A selected target is certain when `exact` is set."""

    rel: str  # calls | uses_component | imports | a pack's own relation
    from_qualname: str
    target: tuple[str, str] | None  # (path in the source, qualified name)
    line: int
    line_end: int
    reason: str = ""  # why `target` is None
    name: str = ""  # a call: the name as it is written
    among: tuple[tuple[str, str], ...] = ()  # the only targets possible, when the analyzer knows them
    # Row and column, from 0 and in UTF-8 bytes, where each function without a name begins that is around it, the outermost first.
    nameless: tuple[tuple[int, int], ...] = ()
    exact: bool = True
    copy: tuple[str, int] | None = None  # path and line of the global bundle copy


@dataclass(frozen=True)
class FileFacts:
    path: str
    symbols: tuple[SymbolFact, ...] = ()
    refs: tuple[RefFact, ...] = ()
    error: str = ""  # the file could not be read or parsed; keep what is already recorded
    doc: str = ""  # first line of the module's own docstring
    line_count: int = 0
    # Of the calls that were read, every one is among `refs` or in one of the two counts below it:
    calls_read: int = 0
    outside_by_server: int = 0  # the language server found the definition outside this source
    outside_by_receiver: int = 0  # the type it is called on belongs to a library

    # The uses of components (`<X/>`) are counted apart, in the same way:
    components_read: int = 0
    components_outside: int = 0  # of a library, said by the language server or by what holds them
    receiver_lines: tuple[int, ...] = ()  # one line per call excluded by the receiver type
    broken: tuple[tuple[int, int], ...] = ()  # spans of statements skipped during recovery

    @property
    def unaccounted(self) -> int:
        """Calls, or uses of components, that were read and are nowhere: a mistake of the reader, never of the source."""
        calls = self.calls_read - sum(r.rel == "calls" for r in self.refs) - self.outside_by_server - self.outside_by_receiver
        return calls or self.components_read - sum(r.rel == USES_COMPONENT for r in self.refs) - self.components_outside
