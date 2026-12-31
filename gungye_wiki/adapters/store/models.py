"""The stored tables as Peewee sees them. Their columns come from `TABLE_SPECS`, `SIDE_SPECS` and `REFERENCES`: there is no second list.

An empty database gets its tables, keys, rules and indexes from them; the triggers and views are in `tables.py`. what the
living database keeps of `note` and `deleted_row` is in `file_tables.py`: `STORED` leaves them out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.built_tables import VOCABULARIES
from gungye_wiki.domain.model import INT_COLUMNS, JSON_COLUMNS, OPTIONAL_COLUMNS, SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, every_column
from gungye_wiki.domain.stored_tables import NAMED, REFERENCES


def stored_columns(table: str) -> tuple[str, ...]:
    """Physical columns stored on the core table/view: excludes `*_json` (moved to 1:1 subtype/child tables)."""
    return tuple(c for c in every_column(table) if c not in JSON_COLUMNS)

_BLANK = ", ".join(str(n) for n in range(0x3001) if chr(n).isspace())  # what `str.strip` takes away; `trim` alone knows the space only
# What the lists of columns do not say: which may be empty, which counts from one, and which vocabulary holds its values.
_NULLABLE = {
    "source": ("main_branch",), "chunk": ("parent_id",), **OPTIONAL_COLUMNS, "row_time": ("created_at", "updated_at"),
    "deleted_row": ("deleted_at", "restored_at", "moved_at", "reason", "purged_at", "created_at", "updated_at", "content"),
}
_LOCAL = {"chunk": ("text",)}  # NULL where this computer does not have the value; a row that comes in from a command brings it
_COUNTED = ("seq", "round")
_VOCABULARY = {"type": "node_type", "kind": "evidence_kind", "rel": "rel", "origin": "origin", "confidence": "confidence", "verdict": "verdict"}
_KEY_IS_A_TEXT = ("source", "node", "chunk", "concept", "term", "schema_migration", "former_name")  # it stands in row keys: no `|`, no line end
# Indexes over plain columns; the two of `chunk` are below. A foreign key needs an index at its own end too: without one, deleting a
# row reads the whole table that refers to it. The natural keys serve the first column of each; these serve the others.
_INDEXES: dict[str, tuple[tuple[str, ...], ...]] = {
    "node": (("node_by_type", "type", "confidence"), ("node_by_label", "label")),
    "edge": (("edge_by_dst", "dst", "rel", "src"),),
    "evidence": (("evidence_by_source", "source"),),
    "chunk_node": (("chunk_node_by_node", "node", "chunk"),),
    "concept": (("concept_by_phrase", "phrase"),),
    "concept_rel": (("concept_rel_by_dst", "dst", "rel", "src"),),
    "term": (("term_by_concept", "concept"),),
    "node_concept": (("node_concept_by_concept", "concept"),),
    "former_name": (("former_name_by_node", "node"),),
}


class _Stored(pw.Model):
    class Meta:
        legacy_table_names = False
        strict_tables = True


def _model(table: str, fields: Mapping[str, pw.Field], rules: Sequence[pw.Node] = (), **more: Any) -> type[pw.Model]:
    meta = type("Meta", (), {"table_name": table, "constraints": list(rules), **more})
    return type(table, (_Stored,), {**fields, "Meta": meta})


def _number() -> pw.IntegerField:
    return pw.IntegerField(primary_key=True, null=True)  # `INTEGER PRIMARY KEY`, the row id: SQLite gives it, never empty


def _field(column: str, **options: Any) -> pw.Field:
    """A column that refers to nothing. The stubs want `null` as written out; a mapping of options lets it be computed."""
    return pw.IntegerField(**options) if column in INT_COLUMNS else pw.TextField(**options)


def _unique(table: str, columns: Sequence[str]) -> pw.SQL:
    return pw.SQL(f'CONSTRAINT "{table}_natural" UNIQUE ({", ".join(columns)})')


# The numbers of all rows that can be reviewed or have times.
ITEM = _model("item", {"uid": _number(), "row_key": pw.TextField()}, (_unique("item", ("row_key",)),))


Rule = tuple[str, str]  # its name, and the condition that SQLite asks


def _checks(table: str, column: str) -> list[Rule]:
    """The rules of one column that its name tells."""
    if column.endswith("_json"):
        more = f" AND json_type({column}) = 'object'" if column == "attrs_json" else ""
        return [(column, f"json_valid({column}){more}")]
    if column in _COUNTED:
        return [("count_from_one", f"{column} >= 1")]
    if (table, column) == ("term", "term"):
        return [("word_small", "term = lower(term)")]
    if column == "row_sha256":
        return [("review_hash", f"length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*' AND instr({column}, char(0)) = 0")]
    return []


def _key_form(column: str) -> Rule:
    return "key_form", f"instr({column}, '|') = 0 AND instr({column}, char(10)) = 0 AND instr({column}, char(13)) = 0"


def _rules(table: str, columns: Sequence[str]) -> list[Rule]:
    """The rules of a stored row as a whole."""
    rules: list[Rule] = []
    if table in _KEY_IS_A_TEXT:
        rules.append(_key_form(TABLE_SPECS[table][1][0]))
    if table == "concept":
        rules.append(("key_empty", f"trim(key, char({_BLANK})) <> ''"))
    if "confidence" in columns:
        by_tool = " OR origin = 'extract'" if "origin" in columns else ""
        rules.append(("tool_checked_by_tool", f"confidence <> 'tool-checked'{by_tool}"))
    if table == "edge":
        rules.append(("to_itself", "src <> dst OR src = 0"))
    return rules


def _made_checks(rules: Sequence[Rule]) -> list[pw.Node]:
    return [pw.Check(condition, name) for name, condition in rules]


def _row_model(table: str, made: Mapping[str, type[pw.Model]]) -> type[pw.Model]:
    columns, key = stored_columns(table), TABLE_SPECS[table][1]
    refers = REFERENCES.get(table, {})
    fields: dict[str, pw.Field] = {"uid": _number()}
    for column in columns:
        name, null = refers[column][1] if column in refers else column, column in (*_NULLABLE.get(table, ()), *_LOCAL.get(table, ()))
        target: Any = None  # a model, or "self"
        if column in refers:
            kind = refers[column][0]
            target = ITEM if kind == "item" else "self" if kind == table else made[kind]
        elif column in _VOCABULARY:
            target = VOCABULARIES["concept_rel" if (table, column) == ("concept_rel", "rel") else _VOCABULARY[column]]
        if target is not None:
            link: dict[str, Any] = {"column_name": name, "null": null, "index": False, "backref": "+"}
            fields[name] = pw.ForeignKeyField(target, **link)
        else:
            fields[name] = _field(column, null=null, constraints=_made_checks(_checks(table, column)))
    natural = [refers[c][1] if c in refers else c for c in key]
    return _model(f"{table}_row" if refers else table, fields, [*_made_checks(_rules(table, columns)), _unique(table, natural)])


def _row_models() -> dict[str, type[pw.Model]]:
    made: dict[str, type[pw.Model]] = {}
    for table in sorted(TABLE_ORDER, key=lambda t: t not in NAMED):  # those that others refer to come first
        made[table] = model = _row_model(table, made)
        for name, *columns in _INDEXES.get(table, ()):
            model.add_index(model.index(*(getattr(model, c) for c in columns), name=name))
    chunk: Any = made["chunk"]
    chunk.add_index(chunk.index(chunk.parent, name="chunk_by_parent"))
    chunk.add_index(chunk.index(chunk.source, name="chunk_by_source"))
    chunk.add_index(chunk.index(chunk.source, name="chunk_without_text").where(chunk.text.is_null()))
    return made


def _time_model() -> type[pw.Model]:
    """In the files a line of `row_time` names its row and says whether it is `said` elsewhere; the table holds the number of the row."""
    columns, _ = SIDE_SPECS["row_time"]
    stored = {"row_key": "uid", "said": "elsewhere"}
    fields: dict[str, pw.Field] = {}
    for column in columns:
        name = stored.get(column, column)
        if column == "row_key":
            fields[name] = pw.ForeignKeyField(ITEM, column_name=name, primary_key=True, null=True, on_delete="CASCADE", backref="+")
        elif column == "said":
            fields[name] = pw.IntegerField(constraints=[pw.Check(f"{name} IN (0, 1)")])
        else:
            fields[name] = _field(column, null=column in _NULLABLE["row_time"])
    return _model("row_time", fields)


def _side_model(table: str) -> type[pw.Model]:
    """A table of the files that has a number and a natural key like a row."""
    columns, key = SIDE_SPECS[table]
    fields: dict[str, pw.Field] = {"uid": _number()}
    for column in columns:
        fields[column] = _field(column, null=column in _NULLABLE.get(table, ()))
    return _model(table, fields, (_unique(table, key),))


def may_be_empty(table: str) -> tuple[str, ...]:
    return _NULLABLE.get(table, ())


def named_model(table: str, vocabulary: Mapping[str, Sequence[str]], columns: Sequence[str]) -> tuple[type[pw.Model], list[Rule]]:
    """A row as it comes in, with names where the stored row holds numbers, and the rules that it can break by itself.

    `columns`: those that the rows have. `vocabulary`: the words of each column that has one. Every column is wanted, also one that may be empty (`may_be_empty`)."""
    key = TABLE_SPECS[table][1]
    words: dict[str, list[tuple[Any, Any]]] = {c: [(word, word) for word in vocabulary[c]] or [(None, None)] for c in columns if c in vocabulary}  # no word: nothing fits
    fields = {c: _field(c, choices=words.get(c), null=c in OPTIONAL_COLUMNS.get(table, ())) for c in columns}
    names = (_key_form(c) for c in key if c not in ("row_key", *INT_COLUMNS))  # also a name that another table owns
    rules = dict.fromkeys([*(rule for c in columns for rule in _checks(table, c)), *_rules(table, columns), *names])
    return _model(f"named_{table}", fields, primary_key=False), list(rules)


# By the name of the table in `TABLE_SPECS` and `SIDE_SPECS`.
MODELS: dict[str, type[pw.Model]] = {
    **_row_models(), **{table: _time_model() if table == "row_time" else _side_model(table) for table in SIDE_SPECS},
}
STORED = (ITEM, *(model for table, model in MODELS.items() if table not in ("note", "deleted_row")))
