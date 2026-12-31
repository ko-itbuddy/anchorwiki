"""One line of a file of rows, whatever format wrote it: for who reads single lines and not whole files."""

from __future__ import annotations

from typing import Any

from gungye_wiki.adapters.codec import sqldump, sqldump6


def row_of_line(line: str, table: str, dump_format: str = "") -> dict[str, Any]:
    """The row that the line says. `dump_format`: that of its wiki, "" where it is not known. ValueError: it says none."""
    if dump_format != sqldump6.FORMAT:
        try:
            return sqldump.parse_line(line, table)
        except ValueError:
            if dump_format:
                raise
    return sqldump6.parse_insert(line, table)
