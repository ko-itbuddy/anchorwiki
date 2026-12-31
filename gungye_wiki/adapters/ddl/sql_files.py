"""SQL files of either dialect. A file is read only when its dialect is certain."""

from __future__ import annotations

from collections.abc import Iterator

from gungye_wiki.adapters.ddl import mysql_lexer, postgres_lexer
from gungye_wiki.adapters.ddl.mysql_lexer import phrases, spoken
from gungye_wiki.adapters.ddl.mysql_sqlglot import DDL_PHRASES, MySqlDdlReader
from gungye_wiki.adapters.ddl.postgres import PostgresDdlReader
from gungye_wiki.domain.db_schema import MYSQL, POSTGRES, Gap, Place, Statement
from gungye_wiki.ports.ddl import FileDdl

# What only one of the two servers accepts, looked for outside comments and strings.
_MYSQL = ("ENGINE =", "AUTO_INCREMENT", "UNSIGNED", "MEDIUMTEXT", "MEDIUMBLOB", "LONGTEXT", "LONGBLOB", "MEDIUMINT", "CHARSET",
          "ON DUPLICATE KEY", "MODIFY COLUMN", "CHANGE COLUMN")
_POSTGRES = ("BIGSERIAL", "SMALLSERIAL", "JSONB", "TIMESTAMPTZ", "BYTEA", "LANGUAGE PLPGSQL", "CREATE EXTENSION", "SEARCH_PATH",
             "PG_CATALOG", "PARTITION OF", "INHERITS (", "USING GIN", "USING GIST", "USING BRIN", "INDEX CONCURRENTLY", "FROM STDIN",
             "ALTER TABLE ONLY", "OWNER TO")


class SqlDdlReader:
    def __init__(self) -> None:
        self._readers: dict[str, MySqlDdlReader | PostgresDdlReader] = {MYSQL: MySqlDdlReader(), POSTGRES: PostgresDdlReader()}
        self.name = " ".join(r.name for r in self._readers.values()) + " sql-dialect/1"

    def dialects(self, file: str, text: str) -> frozenset[str]:
        """The dialects whose own words the file uses."""
        return frozenset(({MYSQL} if _is_mysql(text) else set()) | ({POSTGRES} if any(map(_is_postgres, _with_bodies(text))) else set()))

    def read(self, source: str, file: str, text: str, dialect: str = "") -> FileDdl:
        if dialect:
            return self._readers[dialect].read(source, file, text)
        words = spoken(postgres_lexer.pieces(text))
        made = len(phrases(words, "CREATE TABLE"))
        if not phrases(words, *DDL_PHRASES):
            return FileDdl((), 0)
        place = Place(file, 1, 1, source)
        gap = Gap("dialect-unknown", place, "", "mysql or postgres: set it as ddl.dialect of the source")
        return FileDdl((Statement("unread", place, gaps=(gap,)),), made)


def _is_mysql(text: str) -> bool:
    found = [t for t in mysql_lexer.pieces(text) if t.kind != "comment"]
    return any(t.kind == "open" or t.text[0] == "`" for t in found) or bool(phrases([t.upper for t in found], *_MYSQL)) or any(
        t.upper == "DELIMITER" and not text[text.rfind("\n", 0, t.start) + 1:t.start].strip() for t in found)


def _with_bodies(text: str) -> Iterator[list[mysql_lexer.Token]]:
    """The tokens of the file, and those of each function body in it."""
    found = [t for t in postgres_lexer.pieces(text) if t.kind != "comment"]
    yield found
    for token in found:
        if token.kind == "body":
            yield from _with_bodies(token.value)


def _is_postgres(found: list[mysql_lexer.Token]) -> bool:
    return bool(phrases([t.upper for t in found], *_POSTGRES)) or any(
        t.upper == "::" and after.kind == "word" or t.kind == "body" and next(
            (one.upper for one in postgres_lexer.pieces(t.value) if one.kind != "comment"), "") in ("BEGIN", "DECLARE")
        for t, after in zip(found, [*found[1:], *found[-1:]]))
