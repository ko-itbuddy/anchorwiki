"""Rows that come in from a command, a file or a connector, checked by Pydantic before the database sees them.

Nothing is written here twice: columns, vocabularies and rules come from `models.py`, the fields of a type from the pack. The condition
of a rule is asked of SQLite itself, value by value, so it means here what it means in the table. What a row alone cannot tell is left
to the database: whether a named row is there, which types a relation joins, whether a key is taken.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from playhouse.pydantic_utils import to_pydantic
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, create_model, field_validator
from pydantic_core import ErrorDetails, PydanticCustomError

from kagkit.adapters.store.models import Rule, may_be_empty, named_model
from kagkit.adapters.store.rows import know_small_letters
from kagkit.domain.faults import say, unknown_word
from kagkit.domain.model import CONFIDENCE_VALUES, JSON_COLUMNS, ORIGIN_VALUES, TABLE_SPECS, VERDICT_VALUES, canonical_json, every_column, unsafe_relpath, without_empty
from kagkit.domain.pack_schema import DATE_RE, FieldSpec, NodeTypeSpec, Pack, RelSpec
from kagkit.domain.redaction import mask_output, mask_tree
from kagkit.domain.validator import validate_values

Row = dict[str, Any]
_STRICT = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
_KINDS: dict[str, Any] = {"text": str, "int": int, "float": int | float, "bool": bool, "date": Annotated[str, Field(pattern=DATE_RE)]}


@dataclass(frozen=True)
class Fault:
    """One thing that is wrong with a row. Everything in it is masked as an output is."""

    table: str
    key: str
    column: str  # `attrs_json.<field>` for what lies inside
    reason: str


def _inside_its_folder(value: Any) -> Any:
    if unsafe_relpath(str(value or "")):
        raise PydanticCustomError("leaves", "leaves")
    return value


# A place in a source holds what its connector writes; no path in it may lead out of the folder of the source.
_PATHS: dict[str, Any] = {name: (Annotated[Any, AfterValidator(_inside_its_folder)], None) for name in ("path", "doc_id", "file", "snapshot")}
_PLACE = create_model("Place", __config__=ConfigDict(extra="allow", hide_input_in_errors=True), **_PATHS)


def _attrs_model(spec: NodeTypeSpec | RelSpec) -> type[BaseModel]:
    """The names of the fields are aliases: a pack may call a field what a model has for itself."""
    def field(name: str, of: FieldSpec) -> tuple[Any, Any]:
        kind = _KINDS[of.field_type]
        return (kind, Field(alias=name)) if of.required else (kind | None, Field(default=None, alias=name))

    fields: dict[str, Any] = {f"field_{n}": field(name, of) for n, (name, of) in enumerate(sorted(spec.fields.items()))}
    return create_model("Attrs", __config__=_STRICT, **fields)


class _Rules:
    """The conditions of a table, asked for the values of one column as soon as the columns that they name are known."""

    def __init__(self, conn: sqlite3.Connection, columns: Sequence[str], rules: Sequence[Rule]) -> None:
        self.conn = conn
        self.of: dict[str, list[tuple[str, str, list[str]]]] = {}
        for name, condition in rules:
            needed = list(columns)
            for column in columns:
                if self._stands(condition, rest := [c for c in needed if c != column]):
                    needed = rest
            self.of.setdefault(needed[-1], []).append((name, self._question(condition, needed), needed))

    @staticmethod
    def _question(condition: str, columns: Sequence[str]) -> str:
        """By hand: it reads no table, and the condition is the text of a CHECK whose columns are values with a name. Peewee knows places only."""
        return f"SELECT {condition} FROM (SELECT {', '.join(f':{c} AS {c}' for c in columns) or 1})"

    def _stands(self, condition: str, columns: Sequence[str]) -> bool:
        try:
            self.conn.execute(f"EXPLAIN {self._question(condition, columns)}", dict.fromkeys(columns))
        except sqlite3.OperationalError:  # it names a column that is not among these
            return False
        return True

    def ask(self, column: str, value: Any, before: Mapping[str, Any]) -> None:
        values = {**before, column: value}
        try:
            for name, question, needed in self.of.get(column, ()):
                if all(c in values for c in needed) and self.conn.execute(question, values).fetchone()[0] == 0:
                    raise PydanticCustomError("rule", name)  # type: ignore[arg-type]  # a literal for its checker, any text for the library
            if isinstance(value, str) and not value.isascii():
                value.encode()
        except (OverflowError, UnicodeEncodeError) as exc:
            raise PydanticCustomError("unstorable", "{why}", {"why": str(exc)}) from None


class RowChecks:
    """The checks for the rows of one pack. The models of a table are made once, when its first row comes."""

    def __init__(self, pack: Pack) -> None:
        self.pack = pack
        self._conn = sqlite3.connect(":memory:")
        know_small_letters(self._conn)
        self._words: dict[str, tuple[str, ...]] = {
            "type": tuple(pack.node_types), "kind": tuple(pack.evidence_kinds), "rel": tuple(pack.rels), "origin": ORIGIN_VALUES,
            "confidence": CONFIDENCE_VALUES, "verdict": VERDICT_VALUES}
        self._lists: dict[str, TypeAdapter[list[Any]]] = {}
        self._attrs: dict[str, type[BaseModel]] = {}

    def close(self) -> None:
        self._conn.close()

    def look(self, tables: Mapping[str, Sequence[Mapping[str, Any]]]) -> tuple[dict[str, list[Row]], list[Fault]]:
        """The rows as they are stored, JSON in its one form, and every fault of all of them. A table with a fault gives no rows."""
        good: dict[str, list[Row]] = {}
        faults: list[Fault] = []
        for table, rows in tables.items():
            try:
                good[table] = [without_empty(table, vars(row)) for row in self._list(table).validate_python([without_empty(table, dict(row)) for row in rows])]
            except ValidationError as exc:
                told = {error["loc"][:3]: error for error in reversed(exc.errors(include_input=False, include_url=False))}
                faults += [self._fault(table, rows[int(at)], error) for (at, *_), error in reversed(told.items())]
        return good, faults

    def _vocabulary(self, table: str) -> dict[str, tuple[str, ...]]:
        return {**self._words, "rel": tuple(self.pack.all_concept_rels())} if table == "concept_rel" else self._words

    def _list(self, table: str) -> TypeAdapter[list[Any]]:
        if table not in self._lists:
            columns = every_column(table)
            model, rules = named_model(table, self._vocabulary(table), columns)
            asked = _Rules(self._conn, columns, rules)
            base = type("Checked", (BaseModel,), {
                "model_config": _STRICT, "__module__": __name__, **{f"check_{c}": self._check(table, c, asked) for c in columns}})
            row = to_pydantic(model, base_model=base, model_name=table)
            self._lists[table] = TypeAdapter(list[row], config=ConfigDict(hide_input_in_errors=True))  # type: ignore[valid-type]
        return self._lists[table]

    def _check(self, table: str, column: str, rules: _Rules) -> Any:
        """The whole check of one column, around the one for its type and vocabulary."""
        is_json, empty = column in JSON_COLUMNS, column in may_be_empty(table)
        inside = {"attrs_json": self._look_at_values if table == "edge" else self._look_at_attrs, "locator_json": self._look_at_place}.get(column)

        def check(cls: Any, value: Any, handler: Callable[[Any], Any], info: Any) -> Any:
            if value is None:
                if empty:
                    return None
                raise PydanticCustomError("empty", "empty")
            if is_json:
                try:
                    value = canonical_json(value)
                except (ValueError, TypeError, RecursionError):
                    raise PydanticCustomError("rule", column) from None  # type: ignore[arg-type]
            value = handler(value)
            rules.ask(column, value, info.data)
            if inside:
                inside(json.loads(value), info.data)
            return value

        return field_validator(column, mode="wrap", check_fields=False)(check)

    def _look_at_attrs(self, attrs: Any, before: Mapping[str, Any]) -> None:
        if (kind := before.get("type")) is not None:  # else its own fault is told
            self._look_inside(kind, self.pack.node_types[kind], attrs)

    def _look_at_values(self, attrs: Any, before: Mapping[str, Any]) -> None:
        if (rel := before.get("rel")) is not None:
            self._look_inside(f"relation {rel}", self.pack.rels[rel], attrs)

    def _look_inside(self, name: str, spec: NodeTypeSpec | RelSpec, attrs: Any) -> None:
        if name not in self._attrs:
            self._attrs[name] = _attrs_model(spec)
        self._attrs[name].model_validate(attrs)

    @staticmethod
    def _look_at_place(place: Any, _: Mapping[str, Any]) -> None:
        if not isinstance(place, dict):
            raise PydanticCustomError("rule", "locator_json")
        _PLACE.model_validate(place)

    def _fault(self, table: str, row: Mapping[str, Any], error: ErrorDetails) -> Fault:
        columns, key = every_column(table), TABLE_SPECS[table][1]
        column, *inner = (str(part) for part in error["loc"][1:])
        shown = {**dict.fromkeys(columns, "?"), **{c: v if c in JSON_COLUMNS else mask_output(str(v)) for c, v in mask_tree(dict(row)).items()}}
        reason = self._reason(table, row, shown, column, inner[0] if inner else "", error)
        return Fault(table, "|".join(str(shown[c]) for c in key), mask_output(".".join([column, *inner[:1]])), mask_output(reason))

    def _reason(self, table: str, row: Mapping[str, Any], shown: Mapping[str, Any], column: str, field: str, error: ErrorDetails) -> str:
        """The sentence of today for what Pydantic found. `shown`: the row with every key masked."""
        kind, rule = error["type"], error["msg"]
        if field:
            if column == "locator_json":
                return say("attrs", table, shown, said=f"locator {field} leaves the source folder")
            if table == "edge":
                return say("attrs", table, shown, said=mask_output("; ".join(validate_values(self.pack.rels[row["rel"]], canonical_json(row[column])))))
            return say("attrs", table, shown, said=self._of_attrs(str(row["type"]), field, json.loads(canonical_json(row[column])), kind))
        if kind == "missing":
            return f"table {table} missing column {column}"
        if kind == "extra_forbidden":
            return f"table {table} has unknown column(s): {[mask_output(column)]}"
        if kind == "empty":
            return say("missing", table, shown, column=column)
        if kind == "literal_error":
            return unknown_word(table, shown, column, self._vocabulary(table)[column])
        if kind == "rule":
            if rule.endswith("_json"):
                return say("json_form", table, shown, column=column)
            return say(rule, table, shown, **({"small": str(shown[column]).lower()} if rule == "word_small" else {}))
        if kind == "unstorable":
            return say("wrong_kind", table, shown, said=rule)
        wanted = "int" if kind.startswith("int") else "text"
        return say("wrong_kind", table, shown, said=f"{table}.{column} must be {wanted}, got {type(row[column]).__name__}")

    def _of_attrs(self, node_type: str, field: str, attrs: Mapping[str, Any], kind: str) -> str:
        name = mask_output(field)
        if kind == "extra_forbidden":
            return f"unknown field {name!r} for node type {node_type!r}"
        spec = self.pack.node_types[node_type].fields[field]
        if kind == "missing":
            return f"missing required field {name!r} for node type {node_type!r}"
        value = attrs[field]
        if value is None:
            wrong = "cannot be null"
        elif spec.field_type == "date":
            wrong = f"expected date YYYY-MM-DD, got {mask_tree({field: value})[field]!r}"
        else:
            wrong = f"expected {spec.field_type}, got {type(value).__name__}"
        return f"field {name!r} on {node_type!r}: {wrong}"
