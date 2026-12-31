"""The words of the names of rows, and which keyword a word leads to. A question finds a row
through a keyword, its words and the name; no link is made from a name."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.alignment import NOTHING, OWN_WORDS, find_named, may_be_named, squeeze
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.common_words import only_common
from gungye_wiki.domain.derived import split_identifier
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.node_id import place_of
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.row_hash import row_key_for_row

_ENDS = (("ies", "y"), ("sses", "ss"), ("xes", "x"), ("ches", "ch"), ("shes", "sh"), ("s", ""))


@dataclass(frozen=True)
class Limits:
    node_types: frozenset[str]


def plain(word: str) -> str:
    """One form for singular and plural. `process`, `status` and `analysis` are no plural."""
    if word.isascii() and len(word) > 3 and not word.endswith(("ss", "us", "is")):
        for end, new in _ENDS:
            if word.endswith(end):
                return word[: -len(end)] + new
    return word


def spoken(text: str) -> str:
    """`refundPayments` and `REFUND_PAYMENT` as `refund payment`; Korean stays as it is."""
    return " ".join(" ".join(map(plain, split_identifier(t))) if t.isascii() else t for t in text.split())


class Names:
    """The words that lead to keywords."""

    def __init__(self, rows: Rows) -> None:
        refuted = refuted_rows(rows)
        there = {str(c["key"]) for c in rows.table("concept") if row_key_for_row("concept", c) not in refuted}
        self._leads: dict[str, set[str]] = defaultdict(set)
        said = [(str(c[of]).replace("_", " "), str(c["key"])) for c in rows.table("concept") for of in ("key", "phrase")]
        said += [(str(t["term"]), str(t["concept"])) for t in rows.table("term") if row_key_for_row("term", t) not in refuted]
        for word, keyword in said:
            if keyword in there and not keyword.startswith(OWN_WORDS) and keyword != NOTHING and not only_common(word):
                self._leads[squeeze(spoken(word))].add(keyword)
        self._longest = max(map(len, self._leads), default=0)

    def only(self, word: str) -> str:
        """The keyword that this whole word leads to, in whatever form it is written; "" for none and for several."""
        leads = self._leads.get(squeeze(spoken(word)), set())
        return next(iter(leads)) if len(leads) == 1 else ""

    def in_text(self, text: str) -> dict[str, str]:
        """Keyword -> the word that leads to it, in the order of the text. The longest word counts, not one inside it."""
        here = may_be_named(text, self._longest) & self._leads.keys()
        return {k: n.words for n in reversed(find_named(text, {w: self._leads[w] for w in here})) for k in sorted(n.concepts)}


def _text(row: Mapping[str, Any]) -> str:
    label = str(row["label"])
    if row["type"] == "module":
        label = label.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    elif row["type"] in ("function", "class"):
        label = label.rsplit(".", 1)[-1]  # the class has a link of its own
    return spoken(label)


def _place(row: Mapping[str, Any]) -> tuple[str, str]:
    at = place_of(str(row["id"])) if row["type"] in ("module", "class", "function") else None
    return (f"{at[1]}/{at[2]}", at[3]) if at else (str(row["id"]), "")


def name_words(row: Mapping[str, Any]) -> list[str]:
    """The words of the name of a row, singular and apart."""
    return _text(row).split()


def rows_by_file(rows: Rows, limits: Limits) -> dict[str, list[Mapping[str, Any]]]:
    """File -> the rows in it whose names count; a row that stands in no file is one by itself."""
    files: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for node in rows.table("node"):
        if node["type"] in limits.node_types and not is_test_file(_place(node)[0]):
            files[_place(node)[0]].append(node)
    return files
