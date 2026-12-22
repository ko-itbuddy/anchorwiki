"""Facts a code analyzer reports about source files (the `CodeAnalyzer` port).

Lines are 1-based and inclusive. A qualified name is dotted (`Outer.method`);
the empty string stands for the module itself.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SymbolFact:
    """One definition. A name defined twice is reported twice, in source order."""

    kind: str  # node type: function | class | a pack's own type
    qualname: str
    line: int
    line_end: int
    doc: str = ""
    signature_end: int = 0  # last line of the header; 0 means `line`


@dataclass(frozen=True)
class RefFact:
    """One call or import statement. `target` is set only when the analyzer is certain."""

    rel: str  # calls | imports | a pack's own relation
    from_qualname: str
    target: tuple[str, str] | None  # (path in the source, qualified name)
    line: int
    line_end: int
    reason: str = ""  # why `target` is None
    name: str = ""  # a call: the name as it is written
    among: tuple[tuple[str, str], ...] = ()  # the only targets possible, when the analyzer knows them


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

    @property
    def unaccounted(self) -> int:
        """Calls that were read and are nowhere: a mistake of the reader, never of the source."""
        return self.calls_read - sum(r.rel == "calls" for r in self.refs) - self.outside_by_server - self.outside_by_receiver
