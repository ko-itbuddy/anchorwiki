"""The one net under "no way found": each committed place that names a table and from which nobody made anything.

Whoever writes a table has to name it, or run something that nobody read. Here is the first half: a file that no reader takes is
open at each line that names the table, a program at each text in it that could be the table or a part of a statement.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.code_files import is_test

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


_HOLE = "anc_hole_"


def _matches_token(token: str, name: str) -> bool:
    if token == name:
        return True
    if len(token) > len(name) + 1 and token.endswith(f"_{name}"):
        return True
    if token.startswith(_HOLE):
        rest = token[len(_HOLE):].lstrip("0123456789")
        return rest == name or (len(rest) > len(name) + 1 and rest.endswith(f"_{name}"))
    return False


def names(name: str, text: str) -> bool:
    """Whether the name (or a prefixed table name such as `wp_score` or `<hole>score`) stands in the text."""
    name, text = name.lower(), text.lower()
    if not all(letter.isalnum() or letter in "_$" for letter in name):
        return name in text
    if name not in text:
        return False
    tokens = "".join(letter if letter.isalnum() or letter in "_$" else " " for letter in text).split()
    return any(_matches_token(token, name) for token in tokens)


def runs(path: str) -> bool:
    """Whether something may run or load this file. Tests are not the program."""
    return not is_test(path) and path.rpartition(".")[2].lower() not in _NOTHING_RUNS


def _only_said(text: str) -> bool:
    """A sentence for people or an address: neither a table nor a part of a statement."""
    words = text.split()
    if len(words) == 1:
        low = text.lower()
        return "/" in text and "://" not in low and "/rest/" not in low
    plain = [word.strip(".!?:'").lower() for word in words]
    return len(words) > 2 and all(word.replace("-", "").replace("'", "").isalnum() for word in plain if word) and _WORDS_OF_SQL.isdisjoint(plain)


def open_lines(
    text: str, texts: Sequence[CodeText] | None, wanted: Collection[str], read: Iterable[Lines],
    former: Collection[str] = (),
) -> list[int]:
    """The lines of one file that name one of `wanted` and that nobody decided. `texts`: those of a program, None when the file is none or
    could not be read as one. `read`: the lines of the statements that a reader made something of. `former`: earlier names of a renamed table."""
    known = list(read)
    if texts is None:
        all_names = (*wanted, *former)
        # `\\n` in a notebook or a quoted script is no letter of the name behind it.
        found = [(n, n) for n, line in enumerate(text.splitlines(), 1) if any(names(one, line.replace("\\n", " ").replace("\\t", " ")) for one in all_names)]
    else:
        found = [
            one.lines for one in texts
            if ((not one.decided and any(names(name, one.text) for name in wanted))
                or any(names(name, one.text) for name in former))
            and not _only_said(one.text)
        ]
    return sorted({first for first, last in found if not any(start <= first and last <= end for start, end in known)})


__all__ = ["CodeText", "Lines", "names", "open_lines", "runs"]
