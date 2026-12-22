"""SQL files of either dialect. A file is read only when its dialect is certain."""

from __future__ import annotations

import re

from kagkit.adapters.ddl.mysql_lexer import blank_comments
from kagkit.adapters.ddl.mysql_sqlglot import _DDL_TEXT, MySqlDdlReader
from kagkit.adapters.ddl.postgres import PostgresDdlReader
from kagkit.adapters.ddl.postgres_lexer import blank
from kagkit.domain.db_schema import MYSQL, POSTGRES, Gap, Place, Statement
from kagkit.ports.ddl import FileDdl

# Words that only one of the two servers accepts, looked for outside comments and strings.
_MYSQL = re.compile(
    r"`|/\*!|\bengine\s*=|\bauto_increment\b|\bunsigned\b|\b(?:medium|long)(?:text|blob)\b|\bmediumint\b|\bcharset\b"
    r"|\bon\s+duplicate\s+key\b|\b(?:modify|change)\s+column\b|^\s*delimiter\s", re.IGNORECASE | re.MULTILINE)
_POSTGRES = re.compile(
    r"::\s*[a-z]|\b(?:big|small)serial\b|\bjsonb\b|\btimestamptz\b|\bbytea\b|\blanguage\s+'?plpgsql\b|\bcreate\s+extension\b"
    r"|\bsearch_path\b|\bpg_catalog\b|\bpartition\s+of\b|\binherits\s*\(|\busing\s+(?:gin|gist|brin)\b|\bindex\s+concurrently\b"
    r"|\bfrom\s+stdin\b|\balter\s+table\s+only\b|\bowner\s+to\b|\$(?:[a-z_]\w*)?\$\s*(?:begin|declare)\b", re.IGNORECASE)


class SqlDdlReader:
    def __init__(self) -> None:
        self._readers = {MYSQL: MySqlDdlReader(), POSTGRES: PostgresDdlReader()}
        self.name = " ".join(r.name for r in self._readers.values()) + " sql-dialect/1"

    def dialects(self, file: str, text: str) -> frozenset[str]:
        """The dialects whose own words the file uses."""
        plain = blank_comments(text)
        found = {MYSQL} if _MYSQL.search(plain) else set()
        # A dollar-quoted body goes with `blank`, so its opening words are looked for in the text itself.
        return frozenset(found | ({POSTGRES} if _POSTGRES.search(blank_dashes(text)) else set()))

    def read(self, source: str, file: str, text: str, dialect: str = "") -> FileDdl:
        if dialect:
            return self._readers[dialect].read(source, file, text)
        made = len(re.findall(r"\bcreate\s+table\b", blank(text), re.IGNORECASE))
        if not _DDL_TEXT.search(blank(text)):
            return FileDdl((), 0)
        place = Place(file, 1, 1, source)
        gap = Gap("dialect-unknown", place, "", "mysql or postgres: set it as ddl.dialect of the source")
        return FileDdl((Statement("unread", place, gaps=(gap,)),), made)


def blank_dashes(text: str) -> str:
    """The text without comments and plain strings; function bodies stay."""
    return re.sub(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", "''", text, flags=re.DOTALL)
