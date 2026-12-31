"""What the living database knows about the SQL files besides their rows. No copy has these tables: they tell of rows that were deleted.

`time_line` and `gone` take the lines as they stand in the files, also two for one row, as a merge can leave them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.models import MODELS, may_be_empty
from gungye_wiki.adapters.store.rows import Writing, put, take
from gungye_wiki.adapters.store.stamps import Stamp, kept
from gungye_wiki.domain.model import INT_COLUMNS, SIDE_SPECS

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


class DumpFile(pw.Model):
    """The stamps of the files (`stamps.py`)."""

    name = pw.TextField(primary_key=True)
    size = pw.IntegerField()
    mtime_ns = pw.IntegerField()
    ctime_ns = pw.IntegerField()
    inode = pw.TextField()  # Windows has numbers that no INTEGER holds
    blob = pw.TextField()
    seen_ns = pw.IntegerField()

    class Meta:
        table_name = "dump_file"
        legacy_table_names = False
        strict_tables = True


class RefusedRow(pw.Model):
    """A row that breaks a rule (`refused.py`); its columns are stored normalized in `RefusedRowField`."""

    tbl = pw.TextField()
    row_key = pw.TextField()
    seq = pw.IntegerField(default=0)
    uid = pw.IntegerField()
    reason = pw.TextField()

    class Meta:
        table_name = "refused_row"
        legacy_table_names = False
        strict_tables = True
        primary_key = pw.CompositeKey("tbl", "row_key", "seq")


class RefusedRowField(pw.Model):
    """One column value of a refused row: normalized, zero JSON."""

    tbl = pw.TextField()
    row_key = pw.TextField()
    seq = pw.IntegerField(default=0)
    field = pw.TextField()
    val_type = pw.TextField()
    val_text = pw.TextField(null=True)
    val_int = pw.IntegerField(null=True)
    val_real = pw.FloatField(null=True)

    class Meta:
        table_name = "refused_row_field"
        legacy_table_names = False
        strict_tables = True
        primary_key = pw.CompositeKey("tbl", "row_key", "seq", "field")


class TextTried(pw.Model):
    """`ports.rows.Tried`. It goes when the database is filled anew: the next command looks once more then."""

    source = pw.TextField(primary_key=True)
    state = pw.TextField()
    reason = pw.TextField()
    count = pw.IntegerField()

    class Meta:
        table_name = "text_tried"
        legacy_table_names = False
        strict_tables = True


TIME_LINE = _as_in_the_file("time_line", "row_time")
GONE = _as_in_the_file("gone", "deleted_row", "uid")
FILE_TABLES: tuple[type[pw.Model], ...] = (MODELS["note"], TIME_LINE, GONE, DumpFile, RefusedRow, RefusedRowField, TextTried)


def drop_file_tables(db: Writing) -> None:
    model: Any
    for model in FILE_TABLES:
        type(model._schema)(model, db).drop_table()


def keep_stamps(db: Writing, stamps: Mapping[str, Stamp]) -> None:
    """Writes what differs from what is kept. The caller has the transaction: a stamp without the rows of its file would hide them."""
    take(db, DumpFile, kept(db.connection()).keys() - stamps.keys())
    put(db, DumpFile, ((name, *stamp) for name, stamp in stamps.items()))
