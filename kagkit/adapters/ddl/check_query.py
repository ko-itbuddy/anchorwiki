"""The query that a person runs to see whether a column is empty somewhere. It is only printed: nothing here opens a database."""

from __future__ import annotations


def check_query(schema: str, table: str, column: str, dialect: str) -> str:
    """How many rows are in that state. It reads, and shows no value of a row."""
    name = lambda one: quoted_name(one, dialect)  # noqa: E731
    return f"SELECT COUNT(*) FROM {f'{name(schema)}.' if schema else ''}{name(table)} WHERE {name(column)} IS NULL;"


def quoted_name(name: str, dialect: str) -> str:
    if dialect in ("mysql", "mariadb"):
        return "`" + name.replace("`", "``") + "`"
    plain = name.isascii() and name.replace("_", "a").isalnum() and not name[:1].isdigit()
    if plain and dialect not in ("postgres", "postgresql", "sqlite"):
        return name  # another database may read a quoted name in other letters
    return '"' + name.replace('"', '""') + '"'


__all__ = ["check_query", "quoted_name"]
