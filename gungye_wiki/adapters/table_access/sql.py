"""Tables named by one SQL statement. `sqlglot` parses; nothing here logs or repeats the SQL."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import SqlglotError
from sqlglot.tokens import Token, TokenType

from gungye_wiki.adapters.ddl.mysql_sqlglot import PINNED
from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.table_access import (
    CALL,
    CREATE,
    DELETE,
    EITHER,
    READ,
    UPDATE,
    WRITE,
    mark,
)

if sqlglot.__version__ != PINNED:
    raise ImportError(f"sqlglot {PINNED} is required, found {sqlglot.__version__}")
logging.getLogger("sqlglot").setLevel(logging.CRITICAL)  # its warnings quote the statement

VERSION = f"7+{PINNED}"
HOLE = "anc_hole_"  # stands for a part of the text that is not a literal
_STATEMENTS = frozenset("SELECT WITH INSERT UPDATE DELETE REPLACE TRUNCATE MERGE".split())
_NAMED_BY = {"INSERT": "INTO", "REPLACE": "INTO", "MERGE": "USING", "SELECT": "FROM", "DELETE": "FROM", "UPDATE": "SET", "WITH": "AS",
             "TRUNCATE": "TABLE"}  # what every statement of this kind has
_RUNS_OTHERS = frozenset("CALL EXEC EXECUTE DO PREPARE PERFORM SOURCE".split())
# Functions that the servers (and JPQL) bring and the parser has no class for: they write no row of a table. Any other one may.
_OF_THE_SERVER = frozenset("""get_lock release_lock last_insert_id inet_aton inet_ntoa field sleep uuid_short row_count found_rows benchmark date_format unix_timestamp
    from_unixtime now curdate curtime sysdate adddate yearweek weekday makedate maketime period_diff period_add time_to_sec sec_to_time timediff
    octet_length bin conv oct ord strcmp mid crc32 aes_encrypt aes_decrypt uncompress password user connection_id charset coercibility bit_count std
    is_uuid uuid_to_bin bin_to_uuid to_date to_timestamp date_part age clock_timestamp statement_timestamp transaction_timestamp make_date make_timestamp
    row_to_json to_json to_jsonb regexp_matches regexp_split_to_table regexp_split_to_array btrim digest crypt gen_salt uuid_generate_v4 setseed gcd lcm
    currval nextval setval lastval current_setting set_config similarity word_similarity to_tsvector to_tsquery plainto_tsquery websearch_to_tsquery
    phraseto_tsquery setweight unaccent every quote_ident quote_literal quote_nullable sha256 inet_client_addr masklen network isfinite lower_inc
    upper_inc isempty strftime julianday printf total changes last_insert_rowid size index treat type key value entry""".split())
_FAMILIES = ("pg_", "json_", "jsonb_", "st_", "ts_")
_CLOSE = frozenset({"INSERT", "REPLACE", "DELETE", "TRUNCATE"})  # there it follows at once
_BEFORE_A_TABLE = frozenset("FROM JOIN INTO UPDATE TABLE USING".split())
_BEFORE_A_VALUE = frozenset("= < > <> != <= >= <=> ( , + - * / % LIKE IN BY LIMIT OFFSET AND BETWEEN SELECT VALUE VALUES IS NOT".split())
UNREADABLE = "unreadable SQL"
_STRANGER = "a function that may write"
Use = tuple[str, TableName, str]  # relation, table, the word of the statement (for changes)
Does = tuple[tuple[str, str], ...]  # (relation, word)


@dataclass(frozen=True)
class SqlUse:
    uses: tuple[Use, ...] = ()
    unsure: str = ""  # why more tables than `uses` may be involved; "" when that is all
    missing: str = ""  # what is done to those tables, as far as the statement could be read

    def open_rel(self, text: str, given: str = EITHER) -> str:
        return self.missing or rel_of(text, given)


@functools.cache
def _cutter(dialect: str) -> Callable[[str], list[Token]]:
    known = Dialect.get_or_raise(dialect)

    class Cutter(known.tokenizer_class):  # type: ignore[misc, name-defined]
        COMMANDS: set[TokenType] = set()  # else all that follows `REPLACE` is one string

    return Cutter(dialect=known).tokenize


@functools.lru_cache(maxsize=8)  # one statement is asked about several times in a row
def tokens(text: str, dialect: str = "mysql") -> Sequence[Token]:
    """The tokens of a text; a string or comment left open is closed first. Empty when it cannot be cut."""
    for end in ("", "'", '"', "`", "*/"):
        try:
            return _cutter(dialect)(text + end)
        except SqlglotError:
            continue
    return ()


def _word(token: Token) -> str:
    """A word or sign as the grammar knows it; "" for a string or a quoted name."""
    return "" if token.token_type in (TokenType.STRING, TokenType.IDENTIFIER) else token.text.upper()


def words_of(found: Iterable[Token]) -> list[str]:
    return [_word(t) for t in found]


def edited(text: str, changes: Iterable[tuple[int, int, str]]) -> str:
    """`text` with each (start, end, new text) put in; the places do not overlap."""
    for start, end, new in sorted(changes, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def filled(text: str, opening: str, new: Callable[[], str]) -> str:
    """Each placeholder such as `#{name}` replaced by what `new` gives. Like MyBatis and Spring, this goes before any reading as SQL."""
    made, at = "", 0
    while (start := text.find(opening, at)) >= 0:
        end, level = start + len(opening), 1
        while end < len(text) and level:
            level += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        if level:
            break
        made, at = made + text[at:start] + new(), end
    return made + text[at:]


def _is_hole(token: Token) -> bool:
    return token.token_type == TokenType.VAR and token.text.startswith(HOLE) and token.text[len(HOLE):].isdigit()


def only_holes(text: str) -> bool:
    """The statement itself comes from a variable."""
    front, *numbers = text.split(HOLE)
    return bool(numbers) and not front.strip() and all(number.strip().isdigit() for number in numbers)


def holes_are_values(text: str, dialect: str = "mysql") -> bool:
    """Whether each variable part stands where a value does; anywhere else it can hold more of the statement."""
    found = tokens(text, dialect)
    if not found:
        return HOLE not in text
    before = ["", *(w.rpartition(" ")[2] for w in words_of(found))]  # `ORDER BY` is one token
    return all(t.token_type == TokenType.STRING or _is_hole(t) and before[i] in _BEFORE_A_VALUE
               for i, t in enumerate(found) if HOLE in t.text)


def before_open_end(text: str, dialect: str = "mysql") -> str | None:
    """`"... WHERE a = 1 " + more`: the text up to a variable part that ends it and is no value and no table."""
    found = tokens(text, dialect)
    if len(found) < 2 or not _is_hole(found[-1]) or not text[found[-1].start - 1].isspace():
        return None
    if _word(found[-2]) in _BEFORE_A_TABLE or holes_are_values(text, dialect):
        return None
    return text[: found[-1].start]


def looks_like_sql(text: str) -> bool:
    if not any(word in text.upper() for word in _STATEMENTS):
        return False
    words = words_of(tokens(text))
    if not words or words[0] not in _STATEMENTS:
        return False
    first, needed = words[0], _NAMED_BY[words[0]]
    return needed in (words[1:4] if first == "INSERT" else words[1:2] if first in _CLOSE else words[2:])


def is_statement(text: str) -> bool:
    """Whether a text that looks like SQL can be read as such: "update the page and set a name" is none."""
    return read_sql(text).unsure != UNREADABLE


def _calls_a_stranger(statement: exp.Expr) -> bool:
    """`SELECT wipe(id) FROM orders`: a function that somebody made may write any table."""
    for call in statement.find_all(exp.Anonymous):
        name, first = str(call.this).lower(), next(iter(call.expressions), None)
        if name == "function" and isinstance(first, exp.Literal):  # JPQL: `FUNCTION('date_part', ..)`
            name = str(first.this).lower()
        if name not in _OF_THE_SERVER and not name.startswith(_FAMILIES):
            return True
    return False


def may_do_more(text: str) -> str:
    """Why a text that a call runs as SQL, and that no reader took for a statement, may write any table; "" when it can write only a table
    that it names itself: such a name is found by whoever asks for the table."""
    if only_holes(text):
        return "SQL from a variable"
    words = words_of(tokens(text))
    if not holes_are_values(text):
        return "a part of the statement from a variable"
    if any(word in _RUNS_OTHERS and before in ("", ";", "BEGIN") for before, word in zip(["", *words], words)):
        return "a statement that runs others"
    if "SELECT" in words[:1]:
        try:
            return _STRANGER if _calls_a_stranger(sqlglot.parse_one(text, read="postgres")) else ""
        except (SqlglotError, RecursionError):
            return UNREADABLE
    return ""


def _into_tables(words: list[str]) -> Iterator[int]:
    """Where `INTO` names a table: not `INTO @variable`, `INTO :variable`, `INTO OUTFILE '..'` or `INTO DUMPFILE '..'`."""
    for i, word in enumerate(words[:-1]):
        if word == "INTO" and words[i + 1][:1] not in ("@", ":") and words[i + 1] not in ("OUTFILE", "DUMPFILE"):
            yield i


def rel_of(text: str, given: str = EITHER) -> str:
    """What a statement that was not read does to its table. `given` is what the call around it says; it counts where the
    text is silent."""
    words = words_of(tokens(text))
    first = next((w for w in words if w != "("), "")
    if first not in _STATEMENTS:
        return given
    if first not in ("SELECT", "WITH"):
        return WRITE
    changes = any(True for _ in _into_tables(words)) or first == "WITH" and (
        given == WRITE or not holes_are_values(text)
        or any(w in ("INSERT", "UPDATE", "DELETE", "MERGE") and words[i - 1] not in ("FOR", ".") and words[i + 1: i + 2] != ["("] for i, w in enumerate(words)))
    if not changes:
        return READ
    return WRITE if given == WRITE else EITHER


def hole(number: int) -> str:
    return f"{HOLE}{number}"


def _name(table: exp.Table) -> TableName:
    return TableName(table.db, table.name, folds=not getattr(table.this, "quoted", False))


def _value(given: exp.Expression) -> str | None:
    """The value that a column is set to, as `mark` takes it."""
    if isinstance(given, exp.Null):
        return "NULL"
    if isinstance(given, exp.Boolean):
        return "TRUE" if given.this else "FALSE"
    if isinstance(given, exp.Literal):
        return str(given.this)
    return CALL if isinstance(given, exp.Func) and not isinstance(given, (exp.Case, exp.If, exp.Coalesce)) else None


def _does(statement: exp.Expr, replaces: bool) -> Does:
    """What a statement does to the rows of the table it writes. `REPLACE` takes the old row out and puts another one
    in its place, so whoever looks for changed values needs it as well."""
    if isinstance(statement, exp.Insert):
        if replaces or statement.args.get("alternative") == "REPLACE":
            return tuple((rel, "REPLACE") for rel in (CREATE, UPDATE, DELETE))
        conflict = statement.args.get("conflict")
        if conflict is not None and "UPDATE" in str(conflict.args.get("action")).upper():
            word = "ON DUPLICATE KEY UPDATE" if conflict.args.get("duplicate") else "ON CONFLICT DO UPDATE"
            return (CREATE, word), (UPDATE, word)
        return ((CREATE, "INSERT"),)
    if isinstance(statement, exp.Merge):
        done = [w.args.get("then") for w in statement.find_all(exp.When)]
        rels = {
            CREATE if isinstance(d, exp.Insert) else UPDATE if isinstance(d, exp.Update) else {"DELETE": DELETE, "DO NOTHING": ""}.get(str(d).upper(), WRITE)
            for d in done
        } or {WRITE}
        return tuple((rel, "MERGE") for rel in sorted(rels - {""}))
    if isinstance(statement, exp.Update):
        return ((UPDATE, "UPDATE" + mark((e.this.name, _value(e.expression)) for e in statement.expressions if isinstance(e.this, exp.Column))),)
    return ((DELETE, "TRUNCATE" if isinstance(statement, exp.TruncateTable) else "DELETE"),)


def _with_open_end(uses: tuple[Use, ...]) -> tuple[Use, ...]:
    """The rest of an INSERT may be `ON DUPLICATE KEY UPDATE`: that it creates is sure, that it does nothing else is not."""
    return tuple(dict.fromkeys((*uses, *((WRITE, table, word) for rel, table, word in uses if (rel, word) == (CREATE, "INSERT")))))


def _written(statement: exp.Expr, tables: list[exp.Table]) -> list[exp.Table] | None:
    """The tables a data-changing statement writes; None when the text does not settle it."""
    if isinstance(statement, exp.Insert):
        target = statement.this.this if isinstance(statement.this, exp.Schema) else statement.this
        return [target] if isinstance(target, exp.Table) else None
    if isinstance(statement, exp.TruncateTable):
        return tables
    if isinstance(statement, exp.Merge):
        return [statement.this] if isinstance(statement.this, exp.Table) else None
    if isinstance(statement, exp.Update):
        if not statement.this.args.get("joins"):
            return [statement.this]
        names = {getattr(e.this, "table", "") for e in statement.expressions}
    elif isinstance(statement, exp.Delete):
        listed = statement.args.get("tables")
        if not listed and not statement.args.get("using"):
            return [statement.this]
        names = {t.name for t in listed or [statement.this]}
        tables = [t for t in tables if not any(t is x for x in listed or [statement.this])]
        if not listed and not any(t.alias_or_name in names for t in tables):
            return [statement.this]  # PostgreSQL: `DELETE FROM a USING b`; MySQL names `a` once more after USING
    else:
        return []
    found = [t for t in tables if t.alias_or_name in names]
    return found if names and len({t.alias_or_name for t in found}) == len(names) else None


def read_sql(text: str) -> SqlUse:
    """Every table of the statement, with what is done to it. The code does not say which server runs
    it: what MySQL does not accept (`key` as a column name) is read as PostgreSQL."""
    found = _read(text, "mysql")
    if found.unsure == UNREADABLE and (other := _read(text, "postgres")).unsure != UNREADABLE:
        return other
    return found


def prepared(text: str) -> tuple[str, bool]:
    """The text without what the parser does not know and no table hangs on: `SELECT .. INTO @a, @b`, `INTO OUTFILE 'x'`.
    `REPLACE INTO` becomes `INSERT INTO`, and is told."""
    found = tokens(text)
    words = words_of(found)
    changes = []
    replaces = words[:1] == ["REPLACE"] and words[1:2] != ["("]
    if replaces:
        changes.append((found[0].start, found[0].end + 1, "INSERT" if words[1:2] == ["INTO"] else "INSERT INTO"))
    for i, word in enumerate(words):
        last = i
        if word == "INTO" and words[i + 1: i + 2] == ["@"]:
            last = i + 2
            while words[last + 1: last + 3] == [",", "@"]:
                last += 3
        elif word == "INTO" and words[i + 1: i + 2] in (["OUTFILE"], ["DUMPFILE"]):
            last = i + 2
        if i < last < len(found):
            changes.append((found[i].start, found[last].end + 1, " "))
    return edited(text, changes), replaces


def _read(text: str, dialect: str, replaces: bool = False) -> SqlUse:
    given, found = prepared(text)
    replaces |= found
    if (known := before_open_end(given)) is not None:  # the start can still be read
        start = _read(known, dialect, replaces)
        return start if start.unsure else SqlUse(_with_open_end(start.uses), "a part of the statement from a variable", READ)  # what is written stands there
    try:
        parsed = [s for s in sqlglot.parse(given, read=dialect) if s is not None]
    except (SqlglotError, RecursionError):
        return SqlUse(unsure=UNREADABLE)
    uses: dict[Use, None] = {}
    unsure = ""
    missing: set[str] = set()
    for statement in parsed:
        if not isinstance(statement, (exp.Query, exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.TruncateTable)):
            unsure = "unsupported SQL"
            missing.add("")
            continue
        if isinstance(statement, (exp.Update, exp.Delete)) and (
            not isinstance(statement.this, exp.Table) or isinstance(statement, exp.Update) and not statement.expressions
        ):
            unsure = UNREADABLE  # "update the record" parses, but is no statement
            missing.add("")
            continue
        if _calls_a_stranger(statement):
            unsure = _STRANGER
            missing.add(EITHER)
        local = {c.alias for c in statement.find_all(exp.CTE)}
        recursive = any(w.args.get("recursive") for w in statement.find_all(exp.With))
        # `WITH a AS (SELECT * FROM a)` reads the real table inside and its own name outside.
        for cte in statement.find_all(exp.CTE):
            if not recursive and any(not t.db and t.name == cte.alias for t in cte.this.find_all(exp.Table)):
                unsure = "a WITH name hides a table"
                missing.add(READ)
        tables = [t for t in statement.find_all(exp.Table) if t.name and (t.db or t.name not in local)]
        written: list[exp.Table] = []
        does: dict[int, Does] = {}
        for part in (statement, *(c.this for c in statement.find_all(exp.CTE))):  # PostgreSQL: `WITH a AS (DELETE ..)`
            inside = tables if part is statement else [t for t in tables if any(t is x for x in part.find_all(exp.Table))]
            changed = _written(part, inside)
            if changed is None:
                unsure = "which table is written"
                missing.add(EITHER)
            written += changed or []
            does |= {id(t): _does(part, replaces and part is parsed[0]) for t in changed or ()}
        for made in (i.this for i in statement.find_all(exp.Into) if isinstance(i.this, exp.Table)):  # `SELECT .. INTO new_table`
            written.append(made)
            does[id(made)] = ((CREATE, "SELECT INTO"),)
        listed = statement.args.get("tables") if isinstance(statement, exp.Delete) else None
        if isinstance(statement, exp.Delete) and written and not any(statement.this is x for x in written):
            listed = listed or [statement.this]  # MySQL: `DELETE FROM a USING a JOIN b`
        for table in tables:
            if any(table is x for x in listed or ()):
                continue  # the list of names to delete from; the tables themselves follow
            rel = WRITE if any(table is x for x in written) else READ
            if table.name.upper() == "ONLY" and table.alias:
                unsure = "FROM ONLY"  # PostgreSQL: the alias is the table
                missing.add(rel)
                continue
            if HOLE in table.name or HOLE in table.db:
                unsure = "table name from a variable"
                missing.add(rel)
                continue
            if HOLE in table.alias:
                unsure = "a part of the statement from a variable"
                missing.add(READ)
            uses |= dict.fromkeys((kind, _name(table), word) for kind, word in does.get(id(table)) or ((READ, ""),))
    if parsed and not unsure and not holes_are_values(text):
        unsure = "a part of the statement from a variable"
        missing.add(READ)
        uses = dict.fromkeys(_with_open_end(tuple(uses)))
    return SqlUse(tuple(uses), unsure if parsed else UNREADABLE, "" if "" in missing else missing.pop() if len(missing) == 1 else EITHER if missing else "")
