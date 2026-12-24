"""What the living database knows about the SQL files besides their rows. No copy has these tables: they tell of rows that were deleted.

`time_line` and `gone` take the lines as they stand in the files, also two for one row, as a merge can leave them.
"""

from __future__ import annotations

from typing import Any

import peewee as pw

from kagkit.adapters.store.models import MODELS, may_be_empty
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.stamps import DumpFile
from kagkit.domain.model import INT_COLUMNS, SIDE_SPECS

_TEXTS = ("reason", "moves", "content")  # of deleted_row: they hold what was deleted, and stay in the file alone


def _as_in_the_file(name: str, table: str, *more: str) -> type[pw.Model]:
    """The columns of a file without the texts of deleted rows. A name is looked up by the key of its row."""
    fields: dict[str, pw.Field] = {column: pw.IntegerField() for column in more}
    for column in SIDE_SPECS[table][0]:
        if column not in _TEXTS:
            options: dict[str, Any] = {"null": column in (*may_be_empty(table), "said")}
            fields[column] = pw.IntegerField(**options) if column in INT_COLUMNS else pw.TextField(**options)
    meta = type("Meta", (), {"table_name": name, "legacy_table_names": False, "strict_tables": True, "primary_key": False})
    model: type[pw.Model] = type(name, (pw.Model,), {**fields, "Meta": meta})
    model.add_index(model.index(model._meta.fields["row_key"], name=f"{name}_by_row"))
    return model


TIME_LINE = _as_in_the_file("time_line", "row_time")
GONE = _as_in_the_file("gone", "deleted_row", "uid")
FILE_TABLES: tuple[type[pw.Model], ...] = (MODELS["note"], TIME_LINE, GONE, DumpFile)


def drop_file_tables(db: Writing) -> None:
    model: Any
    for model in FILE_TABLES:
        type(model._schema)(model, db).drop_table()
