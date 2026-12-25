"""The one net under "cannot come to be": each committed place that names a table and from which nobody made anything.

Whoever writes a table has to name it, or run something that nobody read. Here is the first half: a file that no reader takes is
open at each line that names the table, a program at each text in it that could be the table or a part of a statement.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from kagkit.domain.code_files import is_test

# These say something to people or give a page its look; nothing runs them.
_NOTHING_RUNS = frozenset("md markdown rst adoc css scss sass less png jpg jpeg gif svg ico webp woff woff2 ttf eot pdf".split())
_WORDS_OF_SQL = frozenset(
    "select insert into update set merge replace values value copy load alter create table call exec execute do rename with column using from join delete truncate drop".split())
Lines = tuple[int, int]


@dataclass(frozen=True)
class CodeText:
    """One text (string) in a program."""

    text: str
    lines: Lines
    owner: str = ""  # the class that this text belongs to, when it stands in none of its functions
    decided: bool = False  # a whole statement: the reader of this language ties it to its table, or keeps an open place of its own


def names(name: str, text: str) -> bool:
    """Whether the name stands in the text, in any letters; a longer name that holds it is another one."""
    name, text = name.lower(), text.lower()
    if not all(letter.isalnum() or letter in "_$" for letter in name):
        return name in text
    return name in text and name in "".join(letter if letter.isalnum() or letter in "_$" else " " for letter in text).split()


def runs(path: str) -> bool:
    """Whether something may run or load this file. Tests are not the program."""
    return not is_test(path) and path.rpartition(".")[2].lower() not in _NOTHING_RUNS


def _only_said(text: str) -> bool:
    """A sentence for people or an address: neither a table nor a part of a statement."""
    words = text.split()
    if len(words) == 1:
        return "/" in text
    plain = [word.strip(".!?:'").lower() for word in words]
    return len(words) > 2 and all(word.replace("-", "").replace("'", "").isalnum() for word in plain if word) and _WORDS_OF_SQL.isdisjoint(plain)


def open_lines(text: str, texts: Sequence[CodeText] | None, wanted: Collection[str], read: Iterable[Lines]) -> list[int]:
    """The lines of one file that name one of `wanted` and that nobody decided. `texts`: those of a program, None when the file is none or
    could not be read as one. `read`: the lines of the statements that a reader made something of."""
    known = list(read)
    if texts is None:
        # `\\n` in a notebook or a quoted script is no letter of the name behind it.
        found = [(n, n) for n, line in enumerate(text.splitlines(), 1) if any(names(one, line.replace("\\n", " ").replace("\\t", " ")) for one in wanted)]
    else:
        found = [one.lines for one in texts if not one.decided and any(names(name, one.text) for name in wanted) and not _only_said(one.text)]
    return sorted({first for first, last in found if not any(start <= first and last <= end for start, end in known)})


__all__ = ["CodeText", "Lines", "names", "open_lines", "runs"]
