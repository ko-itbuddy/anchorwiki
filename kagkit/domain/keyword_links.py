"""Which keywords (`concept`) a row is linked to, by its name alone: no model, no guess.

A word of a name makes nothing by itself. It is looked up among the words (`term`) that lead to a keyword, and only
then a link is stored. The rules look at the row, its class and its file and never at the whole wiki, so a change here
changes no link in another file.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kagkit.domain.alignment import NOTHING, OWN_WORDS, find_named, may_be_named, squeeze
from kagkit.domain.code_map import is_test_file
from kagkit.domain.common_words import only_common
from kagkit.domain.derived import split_identifier
from kagkit.domain.model import Rows
from kagkit.domain.node_id import place_of
from kagkit.domain.refuted import refuted_rows
from kagkit.domain.row_hash import row_key_for_row

BY_NAME = "name:"  # `evidence` of a link that stands here because of a name; the word follows. All others are somebody's
_ENDS = (("ies", "y"), ("sses", "ss"), ("xes", "x"), ("ches", "ch"), ("shes", "sh"), ("s", ""))


@dataclass(frozen=True)
class Limits:
    node_types: frozenset[str]
    most_of_row: int = 3
    share_of_file: float = 0.5  # so many of the rows of a file have the keyword: it stands at the file
    least_of_file: int = 3


def plain(word: str) -> str:
    """One form for singular and plural. `process`, `status` and `analysis` are no plural."""
    if word.isascii() and len(word) > 3 and not word.endswith(("ss", "us", "is")):
        for end, new in _ENDS:
            if word.endswith(end):
                return word[: -len(end)] + new
    return word


def spoken(text: str) -> str:
    """`refundPayments` and `REFUND_PAYMENT` as `refund payment`; Korean stays as it is."""
    return " ".join(" ".join(map(plain, split_identifier(t))) if t.isascii() else t for t in re.split(r"\s+", text) if t)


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


def from_name_alone(link: Mapping[str, Any], reviewed: Collection[str]) -> bool:
    """A link that the program made from a name, not confirmed and not among the reviewed row keys.
    Such a link holds no row."""
    return (str(link["evidence"]).startswith(BY_NAME) and link["confidence"] == "heuristic"
            and row_key_for_row("node_concept", link) not in reviewed)


def drop_links_of(rows: Rows, gone: Collection[str]) -> None:
    """Take away the links of rows that go."""
    links = rows.table("node_concept")
    kept = [link for link in links if str(link["node_id"]) not in gone]
    if len(kept) != len(links):
        rows.set_table("node_concept", kept)


def name_words(row: Mapping[str, Any]) -> list[str]:
    """The words of the name of a row, singular and apart."""
    return _text(row).split()


def linkable(rows: Rows, limits: Limits) -> dict[str, list[Mapping[str, Any]]]:
    """File -> the rows in it that can have a keyword; a row that stands in no file is one by itself."""
    files: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for node in rows.table("node"):
        if node["type"] in limits.node_types and not is_test_file(_place(node)[0]):
            files[_place(node)[0]].append(node)
    return files


def links_of_file(rows: Sequence[Mapping[str, Any]], names: Names, limits: Limits) -> dict[tuple[str, str], str]:
    """(row, keyword) -> the word. `rows`: all that stand in one file, or one row that stands in none."""
    found = {str(r["id"]): names.in_text(_text(r)) for r in rows}
    file = next((str(r["id"]) for r in rows if r["type"] == "module"), None)
    classes = {_place(r)[1]: str(r["id"]) for r in rows if r["type"] == "class"}
    if file is not None:
        holding: dict[str, list[str]] = defaultdict(list)
        for row_id, some in found.items():
            for keyword in some if row_id != file else ():
                holding[keyword].append(row_id)
        for keyword, held in sorted(holding.items()):
            if keyword not in found[file] and len(held) >= limits.least_of_file and len(held) >= limits.share_of_file * (len(rows) - 1):
                found[file][keyword] = found[held[0]][keyword]
    out = {}
    for row in rows:
        row_id, inside = str(row["id"]), _place(row)[1]
        above = {file} if file != row_id else set()
        while "." in inside:
            inside = inside.rsplit(".", 1)[0]
            above.add(classes.get(inside))
        has = {k for a in above if a is not None for k in found[a]}
        for keyword, word in [(k, w) for k, w in found[row_id].items() if k not in has][: limits.most_of_row]:
            out[row_id, keyword] = word
    return out


def attach(stored: Rows, rows: Rows, changed: Collection[tuple[str, tuple[Any, ...]]], *, limits: Limits) -> Rows:
    """The rows with the links by name of all that changed; `rows` itself when there is nothing to do."""
    words = {"concept", "term"} & {t for t, _ in changed} or any(
        t == "review" and str(k[0]).startswith(("concept:", "term:")) for t, k in changed)
    before = {(str(l["node_id"]), str(l["concept"])): l for l in rows.table("node_concept")}
    ids = {str(k[0]) for t, k in changed if t == "node"}
    gone = {str(n["id"]) for n in stored.table("node")} - {str(n["id"]) for n in rows.table("node")}
    if not words and not ids and not gone:
        return rows
    files = linkable(rows, limits)
    touched = {_place(n)[0] for r in (stored, rows) for n in r.table("node") if n["id"] in ids or n["id"] in gone}
    names = Names(rows)
    wanted = {key: word for file, some in files.items() if words or file in touched for key, word in links_of_file(some, names, limits).items()}
    in_scope = {str(n["id"]) for file, some in files.items() if words or file in touched for n in some} | gone | ids
    judged = {str(r["row_key"]) for r in rows.table("review")}
    old = {key for key, l in before.items() if key[0] in in_scope and str(l["evidence"]).startswith(BY_NAME)
           and l["confidence"] == "heuristic" and row_key_for_row("node_concept", l) not in judged}
    drop = {key for key in old if BY_NAME + wanted.get(key, "\0") != before[key]["evidence"]}  # not wanted any more, or for another word
    add = {key for key in wanted if key not in before or key in drop}
    if not drop and not add:
        return rows
    out = rows.copy()
    out.set_table("node_concept", [l for key, l in before.items() if key not in drop] + [
        {"node_id": n, "concept": k, "evidence": BY_NAME + wanted[n, k], "confidence": "heuristic"} for n, k in sorted(add)])
    return out
