"""What is wrong with a row, told to a person: one sentence for every rule, whoever checks it, SQLite or Python."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

SHOWN = 20
# Rule -> what is wrong. `{row}` is the row in words; the other names are values of the fault.
SAYS: dict[str, str] = {
    "key_form": "{row}: '|' and line breaks cannot stand in a name, because names are joined with '|'.",
    "key_empty": "{row}: the name is empty.",
    "tool_checked_by_tool": "{row}: only a row that a tool wrote can be 'tool-checked'. Use 'heuristic'.",
    "to_itself": "{row}: a relation cannot lead from a row to itself.",
    "count_from_one": "{row}: the count begins at 1.",
    "review_hash": "{row}: the hash of the reviewed text is not 64 characters of 0-9 and a-f. Write reviews with scripts/review.py.",
    "word_small": "{row}: search words are kept in small letters. Write {small!r}.",
    "json_form": "{row}: {column} is not valid JSON of the kind that belongs there.",
    "same_name": "{row}: this row is there twice. Name it once; while a git merge is open, uv run scripts/migrate.py --merge --kb <dir> shows both.",
    "same_number": "{row}: its number belongs to another row too.",
    "missing": "{row}: {column} is empty.",
    "wrong_kind": "{row}: a value has the wrong kind ({said}).",
    "nothing_there": "{row}: {what} {name!r} is not in this knowledge base. Add it first, or correct the name.",
    "names_refused": "{row}: {what} {name!r} breaks a rule itself. Correct that one first.",
    "unknown_word": "{row}: {name!r} is no {what} of this knowledge base. Allowed: {allowed}.",
    "start_type": "{row}: a relation {rel!r} cannot start at a {start!r}. Allowed: {allowed}.",
    "end_type": "{row}: a relation {rel!r} cannot lead to a {end!r}. Allowed: {allowed}.",
    "pair_type": "{row}: no pack joins a {start!r} to a {end!r} with {rel!r}.",
    "evidence_kind": "{row}: evidence of the kind {kind!r} cannot support a {type!r}.",
    "not_reviewable": "{row}: a source has neither evidence nor reviews. Name the row that the source supports.",
    "attrs": "{row}: {said}.",
    "number_stays": "{row}: the number of a row never changes.",
    "review_stays": "{row}: a written review is never changed or removed. Write a new one.",
}
_WHAT = {"src": "the row", "dst": "the row", "node_id": "the row", "row_key": "the row", "source": "the source", "chunk_id": "the passage",
         "parent_id": "the passage", "concept": "the concept", "node": "the row"}
_WORDS = {"type": "type", "rel": "relation", "kind": "kind of source", "origin": "origin", "confidence": "confidence", "verdict": "verdict"}


class ChangedMeanwhile(ValueError):
    """The files are not those any more that the rows of a change were made from: written, it would undo what came since."""


class RowsRefused(ValueError):
    """Rows that break a rule; `faults` tells each, at most SHOWN of them, and how many more there are. `every` has all, and `keys`
    the table and the key of the row beside each, where they are known."""

    def __init__(self, faults: Sequence[str], keys: Sequence[tuple[str, tuple[Any, ...]]] = ()) -> None:
        self.every, self.keys = tuple(faults), tuple(keys)
        self.faults = [*faults[:SHOWN], *([f"{len(faults) - SHOWN} more"] if len(faults) > SHOWN else [])]
        super().__init__("; ".join(self.faults))


def in_words(table: str, row: Mapping[str, Any]) -> str:
    """The row as a person would name it."""
    return {
        "source": "Source {name}", "node": "Row {id}", "edge": "Relation {src} -> {rel} -> {dst}", "evidence": "Evidence {seq} of {row_key}",
        "chunk": "Passage {chunk_id}", "chunk_node": "Link of passage {chunk_id} to {node_id}", "concept": "Concept {key}",
        "concept_rel": "Relation {src} -> {rel} -> {dst} of concepts", "term": "Search word {term} for {concept}",
        "node_concept": "Concept {concept} on {node_id}", "review": "Review {round} of {row_key}",
        "schema_migration": "Migration {version}", "former_name": "Former name {name} of {node}",
    }[table].format_map({k: str(v).replace("\n", "\\n").replace("\r", "\\r") for k, v in row.items()})


def say(rule: str, table: str, row: Mapping[str, Any], **values: Any) -> str:
    return SAYS[rule].format(row=in_words(table, row), **values)


def _named(rule: str, table: str, row: Mapping[str, Any], column: str) -> str:
    return say(rule, table, row, what="the concept" if table == "concept_rel" else _WHAT[column], name=row[column])


def nothing_there(table: str, row: Mapping[str, Any], column: str) -> str:
    return _named("nothing_there", table, row, column)


def names_refused(table: str, row: Mapping[str, Any], column: str) -> str:
    """What this row refers to is there, and is refused."""
    return _named("names_refused", table, row, column)


def unknown_word(table: str, row: Mapping[str, Any], column: str, allowed: Sequence[str]) -> str:
    return say("unknown_word", table, row, what=_WORDS[column], name=row[column], allowed=", ".join(sorted(allowed)))


def of_sqlite(name: str, said: str, table: str, row: Mapping[str, Any], values: Mapping[str, Any] | None = None) -> str:
    """The sentence for what SQLite refused. `name`: `sqlite_errorname`; `said`: its message; `values`: what the rule may name.

    A trigger raises the name of the rule, or `attrs: <what is wrong>`; a CHECK bears the name of the rule, one of JSON that of its column."""
    values = dict(values or {})
    if name == "SQLITE_CONSTRAINT_TRIGGER":
        rule, _, rest = said.partition(": ")
        return say(rule, table, row, **values, **({"said": rest} if rest else {}))
    about = said.rpartition(": ")[2]
    if name == "SQLITE_CONSTRAINT_CHECK":
        return say("json_form", table, row, column=about) if about.endswith("_json") else say(about, table, row, **values)
    if name == "SQLITE_CONSTRAINT_PRIMARYKEY":
        return say("same_number", table, row)
    if name == "SQLITE_CONSTRAINT_UNIQUE":
        return say("same_name", table, row)
    if name == "SQLITE_CONSTRAINT_NOTNULL":
        return say("missing", table, row, column=about.partition(".")[2] or about)
    return say("wrong_kind", table, row, said=said)
