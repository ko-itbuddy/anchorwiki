"""The database of a wiki that is kept up to date with its SQL files, used by many processes at once.

It lies in the cache of the user, on a disk of this computer: every computer has its own, and no repository sees its side files.
Everything in it comes from the SQL files but the texts of passages that they do not say: those stay by the id of their row, whatever
fills it anew (`local_text.py`). Thrown away, it loses them, and they are missing then.

Rules for several processes: a connection belongs to one process and one thread. A write begins with BEGIN IMMEDIATE and waits for
the one before it. A read is one transaction and sees one committed state, whatever is written meanwhile. The lock of the SQL files
is the outer one: nobody asks for it while he holds a transaction of this database.

A word that was taken out may still lie in a page, also in one that SQLite moved it away from long before. So the file is written
anew after every change that takes rows out or replaces them, and until that has worked the database says that it is not clean.

Every write ends with a sum over all pages, in the header of the file. A page that something else changed no longer fits it: such
a database is taken away and filled anew, and no copy of it is used. While the file is written anew the sum does not fit either.
Who cleans has the lock of the folder then; who finds a sum that does not fit takes that lock and looks again."""

from __future__ import annotations

import functools
import json
import sqlite3
import time
import unicodedata
import zlib
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager, suppress
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gungye_wiki.adapters.program import files_id
from gungye_wiki.adapters.state_lock import state_lock
from gungye_wiki.adapters.store.one_opening import Opening, lent, let_go
from gungye_wiki.adapters.store.opened import ask, numbered, told, things
from gungye_wiki.adapters.store.read_models import ITEM, NODE, ROW_TIME, SCHEMA, VIEW
from gungye_wiki.adapters.store.refused import Refused, any_refused, parted, put_refused, refused_in, refused_texts, with_refused
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, content_hash
from gungye_wiki.adapters.store.stamps import DUMP_POLICY, LOCAL_PASSAGES, kept, migrations, still
from gungye_wiki.adapters.store.stored_text import unquoted
from gungye_wiki.domain.derived import INDEX_VERSION
from gungye_wiki.domain.disclosure import PEER_ITEM, PEER_KIND
from gungye_wiki.domain.faults import RowsRefused
from gungye_wiki.domain.links import without_links
from gungye_wiki.domain.model import TABLE_ORDER, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.record_date import RowTimes
from gungye_wiki.domain.row_uids import key_of
from gungye_wiki.domain.stored_tables import numbers_for

if TYPE_CHECKING:
    from gungye_wiki.adapters.store.rows import Writing

WAIT = 20.0  # seconds that a write waits for the one before it
NAME = "rows-2.db"
CLEANING_WAIT = 1.0  # seconds that cleaning waits for others: the caller holds the lock of the wiki, and the next command can clean
WHOLE = 5  # a change of more than one row in this many: filling anew is faster
SAME = "same"  # in build_info while the lines that SQLite writes for the rows are the lines of the files
WRITTEN = "written"  # the value of `SAME` while a write of ours was the last that changed the files: every rule of a write holds for all rows
FORM_ERRORS = "format_errors"  # in build_info, a JSON list: what is wrong with the form of the files, where something is
NOT_CLEAN = "not_clean"  # in build_info while words that were taken out may still lie in the files
MADE_IN = ("gungye_wiki/domain", "gungye_wiki/adapters/store", "gungye_wiki/adapters/system")  # the program files that say what stands in the tables; uv.lock says which Peewee makes them


class Damaged(sqlite3.DatabaseError):
    """Something else than this program changed a page of the file."""


HEADER = ((18, 20), (24, 28), (40, 44), (60, 64), (92, 100))  # what a copy says otherwise than its original, and the sum itself


class NotLiving(Exception):
    """This place cannot hold a database for several processes. The caller works from the SQL files."""


class BeingChanged(ValueError):
    """The files changed each time they were read, so there is no one state to answer from."""


@functools.cache
def _program() -> str:
    root = Path(__file__).resolve().parents[3]
    return files_id(["uv.lock", *(f.relative_to(root).as_posix() for folder in MADE_IN for f in (root / folder).glob("*.py"))])


def made_here() -> str:
    """What a database of this program begins to say of itself, whatever its pack is."""
    return f"{INDEX_VERSION} {_program()} {sqlite3.sqlite_version} "


Taken = tuple[ExitStack[bool | None], str]  # the open transaction, which the end of its block commits; "same", "changed" or "whole"
Loaded = tuple[Rows, str, Mapping[Any, int], RowTimes | None]  # rows, fingerprint, numbers, times: one state of the files


class LivingDatabase:
    def __init__(self, folder: Path, pack: Pack, wait: float = WAIT) -> None:
        self.path = folder / NAME
        self.pack, self._wait = pack, wait
        # A database that other files or another SQLite made may hold other search tables: it is filled anew.
        self.made_by = f"{made_here()}{pack.raw_fingerprint} {unicodedata.unidata_version}"
        self._rows_cache: tuple[tuple[int, int, int, int, str, int], Rows, dict[Any, int]] | None = None

    def cached_rows_in(self, conn: sqlite3.Connection) -> tuple[Rows, dict[Any, int]]:
        """Like `rows_in(conn)`, reusing the parsed snapshot while file stat, data_version, content_hash and total_changes match."""
        try:
            st = self.path.stat()
            [chash] = told(conn, "content_hash")
            data_ver = int(conn.execute("PRAGMA data_version").fetchone()[0])
            key: tuple[int, int, int, int, str, int] | None = (
                (st.st_ino, st.st_size, st.st_mtime_ns, data_ver, str(chash), conn.total_changes) if chash else None
            )
        except (OSError, sqlite3.Error):
            key = None
        if key is not None and self._rows_cache is not None and self._rows_cache[0] == key:
            _, cached_rows, cached_uids = self._rows_cache
            return Rows({t: [dict(r) for r in cached_rows.table(t)] for t in TABLE_ORDER}), dict(cached_uids)
        rows, uids = rows_in(conn)
        if key is not None:
            self._rows_cache = (key, Rows({t: [dict(r) for r in rows.table(t)] for t in TABLE_ORDER}), dict(uids))
        return rows, uids

    def _connect(self, checks: bool = True) -> sqlite3.Connection:
        """`checks`: foreign keys as rows go in; filling anew looks at all of them at the end."""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=self._wait, isolation_level=None)
        except (OSError, sqlite3.OperationalError) as exc:
            raise NotLiving(str(exc)) from exc
        try:
            if conn.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                raise NotLiving("no write-ahead log in this place")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA temp_store = MEMORY")
            conn.execute("PRAGMA cache_size = -65536")  # 64 MB: else a large write puts the same pages into the side file many times
            conn.execute("PRAGMA secure_delete = ON")  # text that was deleted does not stay in free pages
            conn.execute(f"PRAGMA foreign_keys = {'ON' if checks else 'OFF'}")
        except sqlite3.OperationalError as exc:
            conn.close()
            raise NotLiving(str(exc)) from exc
        except BaseException:
            conn.close()
            raise
        return conn

    def _open(self, checks: bool = True) -> sqlite3.Connection:
        try:
            return self._connect(checks)
        except sqlite3.DatabaseError:  # not a database any more
            with state_lock(self.path.parent):  # one process alone takes it away; the next one finds a new file
                try:
                    return self._connect(checks)
                except sqlite3.DatabaseError:
                    self._take_away()
                return self._connect(checks)

    def _take_away(self) -> None:
        for end in ("-wal", "-shm", ""):
            self.path.with_name(self.path.name + end).unlink(missing_ok=True)

    @contextmanager
    def reading(self) -> Iterator[sqlite3.Connection]:
        """One committed state, from the first to the last SELECT."""
        with closing(self._open()) as conn, self._one_state(conn):
            yield conn

    @contextmanager
    def _one_state(self, conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
        with unquoted(self.path):
            conn.execute("BEGIN")
            yield conn
            conn.execute("COMMIT")

    @contextmanager
    def up_to_date(self, files: Path, reading: Callable[[], AbstractContextManager[Any]], bring_up: Callable[[], Any]) -> Iterator[sqlite3.Connection]:
        """One state of the rows for the whole block: that of the files when it began, or a later one. `reading` holds the files as one
        write left them; `bring_up` is asked only where they may hold another state."""
        def seen() -> tuple[ExitStack[bool | None], sqlite3.Connection]:
            dirty = False
            with ExitStack() as unit:
                opening = unit.enter_context(self._opening())
                with reading():
                    conn = unit.enter_context(self._one_state(opening.conn))
                    current = self._agrees(opening, files)
                    dirty = current and _not_clean(conn)
                    if current and not dirty:
                        self._check_whole(opening)
                        return unit.pop_all(), conn
            if dirty:
                self.clean()
                with ExitStack() as unit:
                    opening = unit.enter_context(self._opening())
                    self._begin(unit, opening)
                    return unit.pop_all(), opening.conn
            let_go(self.path)
            bring_up()
            with ExitStack() as unit:
                opening = unit.enter_context(self._opening())
                self._begin(unit, opening)
                return unit.pop_all(), opening.conn
            raise AssertionError("no block of this keeps an error")

        unit, conn = self.even_when_damaged(seen)
        with unit:
            yield conn

    def _opening(self) -> AbstractContextManager[Opening]:
        return lent(self.path, self.made_by, self._open)

    def _check_whole(self, opening: Opening) -> None:
        if opening.is_as_before() and opening.whole:
            return
        if self.says(opening.conn)[0] != self.made_by:
            raise NotLiving("another version of this program has just filled the database")
        if not fits(opening.conn.serialize()):
            raise Damaged(str(self.path))
        opening.whole = True

    def _begin(self, unit: ExitStack[bool | None], opening: Opening) -> None:
        unit.enter_context(self._one_state(opening.conn))
        self._check_whole(opening)

    def says(self, conn: sqlite3.Connection) -> tuple[str, str]:
        """(by what it was made, which state of the files it holds)."""
        if not things(conn, "table", SCHEMA.name == "build_info"):
            return "", ""
        made_by, fingerprint = told(conn, "made_by", "fingerprint")
        return made_by or "", fingerprint or ""

    def bring_up(self, fingerprint: str, load: Callable[[], Loaded], anew: bool = False) -> str:
        """Up to the state of the files; `load` reads them and is asked only when they say something else. Returns what was done:
        "same", "changed" or "whole". RowsRefused when the rows are broken; the database then holds the state before.
        `anew`: every row is put in again, whatever the database holds."""
        return self.even_when_damaged(lambda: self._follow(fingerprint, load, anew))

    def even_when_damaged(self, work: Callable[[], Any]) -> Any:
        """A file that is damaged further in than where it is opened is taken away, and the work is done again."""
        try:
            return work()
        except sqlite3.DatabaseError as exc:
            if type(exc) not in (sqlite3.DatabaseError, Damaged):  # busy, no right to write, or rows that break a rule
                raise
            let_go(self.path)
            with state_lock(self.path.parent):
                if (type(exc) is not Damaged or not self._fits_now()) and not self._rows_are_whole():
                    self._take_away()
            return work()

    def _fits_now(self) -> bool:
        try:
            with self.reading() as conn:
                return fits(conn.serialize())
        except sqlite3.DatabaseError:
            return False

    def _rows_are_whole(self) -> bool:
        """The rows are those that were put in, though the sum does not fit, as after a process that was ended while it wrote the file
        anew. The database says then that nobody made it: it is filled anew, and the texts that it alone has stay. Nothing proves those of
        refused rows."""
        from gungye_wiki.adapters.store.built_tables import BUILD_INFO
        from gungye_wiki.adapters.store.file_tables import RefusedRow, RefusedRowField
        from gungye_wiki.adapters.store.rows import Writing, take

        try:
            with closing(self._connect()) as conn, (db := Writing(conn)).atomic():
                if not _as_put_in(conn):
                    return False
                RefusedRowField.delete().execute(db)
                RefusedRow.delete().execute(db)
                take(db, BUILD_INFO, ["made_by"])
                put_sum(conn)
                return True
        except (NotLiving, sqlite3.DatabaseError):
            return False

    def _follow(self, fingerprint: str, load: Callable[[], Loaded], anew: bool) -> str:
        with self.reading() as conn:
            same = not anew and self.says(conn) == (self.made_by, fingerprint)
        if same:
            self.clean()
            return "same"
        rows, fingerprint, uids, dates = load()
        transaction, done = self.take(rows, fingerprint, uids, dates, anew)
        with transaction:
            return done

    def refuses(self) -> bool:
        """Whether some of its rows break a rule."""
        with self.reading() as conn:
            return any_refused(conn)

    def agrees_with(self, files: Path) -> bool:
        """Whether it holds the state of these files, told without opening one."""
        with self.reading() as conn:
            return self._agrees(Opening(conn), files)

    def _agrees(self, opening: Opening, files: Path) -> bool:
        if not opening.is_as_before() or opening.stamps is None:
            opening.stamps = kept(opening.conn) if self.says(opening.conn)[0] == self.made_by else {}
        known = opening.stamps
        return bool(known) and all(stamp.trusted for stamp in known.values()) and still(files, known, migrations(files))

    def clean(self) -> None:
        """What somebody before could not."""
        with closing(self._open()) as conn:
            clean_up(conn, self.path.parent)

    def take(self, rows: Rows, fingerprint: str, uids: Mapping[Any, int], dates: RowTimes | None, anew: bool = False) -> Taken:
        """The rows stand in the open transaction and keep every rule, or RowsRefused and the state before. An error in the block of
        the transaction takes them back."""
        with unquoted(self.path):
            return self.even_when_damaged(lambda: self._take(rows, fingerprint, uids, dates, anew))

    def _take(self, rows: Rows, fingerprint: str, uids: Mapping[Any, int], dates: RowTimes | None, anew: bool) -> Taken:
        def last(db: Writing) -> None:
            from gungye_wiki.adapters.store.file_tables import keep_stamps

            self.note_state(db, fingerprint, dates)
            keep_stamps(db, {})  # nobody has looked at the files: a stamp of before would say that they hold these rows

        return self.become(rows, uids, dates, last, fingerprint, anew)

    def become(
        self, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None, last: Callable[[Writing], None], holds: str | None = None, anew: bool = False,
        keep_refused: bool = False,
    ) -> Taken:
        """`take`, where `last` says in the open transaction which state it is. Only what differs is written, where that is little.
        `holds`: a database that says this state has these rows already. `keep_refused`: rows that break a rule stand beside the tables
        then (`refused.py`); else they are RowsRefused."""
        self._rows_cache = None
        uids = numbers_for(rows, uids)
        with suppress(sqlite3.IntegrityError, OverflowError, UnicodeEncodeError), ExitStack() as unit:  # filling anew says what is wrong, row by row
            db = self.begin(unit)
            conn = db.connection()
            made_by, state = self.says(conn)
            if made_by == self.made_by:
                if not fits(conn.serialize()):
                    raise Damaged(str(self.path))
                if not anew and state == holds:
                    return self.ready(unit, db), "same"  # another process was faster
                if not anew and not any_refused(conn) and self._change(db, rows, uids, dates):
                    last(db)
                    put_sum(conn)
                    return self.ready(unit, db), "changed"
        from gungye_wiki.adapters.store.file_tables import FILE_TABLES
        from gungye_wiki.adapters.store.local_text import held_texts, with_texts
        from gungye_wiki.adapters.store.rows import make_tables

        with ExitStack() as unit:
            db = self.begin(unit, checks=False)
            conn = db.connection()
            had = bool(things(conn, "table"))
            refused: list[Refused] = []
            if held := held_texts(conn, rows.table("chunk")) | refused_texts(conn, rows.table("chunk")):
                if not fits(conn.serialize()):  # a page that something else changed can hold another text
                    raise Damaged(str(self.path))
                rows = with_texts(rows, held)
            _empty(conn)
            try:
                SqliteStore(str(self.path)).fill(db, rows, self.pack, "", uids=uids, dates=dates)
            except RowsRefused:
                if not keep_refused:
                    raise
                rows, refused = parted(rows, self.pack, uids)
                _empty(conn)
                SqliteStore(str(self.path)).fill(db, rows, self.pack, "", uids=uids, dates=dates)
            make_tables(db, FILE_TABLES)
            put_refused(db, refused)
            if had:
                note_taken_out(db)
            last(db)
            put_sum(conn)
            return self.ready(unit, db), "whole"

    def begin(self, unit: ExitStack[bool | None], checks: bool = True) -> Writing:
        """A connection and its one transaction, both ended by `unit`."""
        from gungye_wiki.adapters.store.rows import Writing  # with Peewee: a question whose database is up to date needs none

        self._rows_cache = None
        db = Writing(unit.enter_context(closing(self._open(checks))))
        unit.enter_context(db.atomic())
        return db

    def ready(self, unit: ExitStack[bool | None], db: Writing) -> ExitStack[bool | None]:
        self._rows_cache = None
        def clean() -> None:
            with suppress(sqlite3.DatabaseError):  # the rows are in; the mark stays, and who comes next cleans
                clean_up(db.connection(), self.path.parent)

        db.after_commit(clean)
        return unit.pop_all()

    def _change(self, db: Writing, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None) -> bool:
        """False when filling anew is the way."""
        from gungye_wiki.adapters.store.rows import note
        from gungye_wiki.adapters.store.sync import apply, compare

        conn = db.connection()
        change = compare(conn, rows, uids, dates)
        if len(change) * WHOLE > sum(len(rows.table(t)) for t in TABLE_ORDER):
            return False
        apply(db, self.pack, change)
        _refuse_references_to_nothing(conn)
        drop_old_words(db)
        if change.takes_out:
            note_taken_out(db)
        note(db, {"content_hash": content_hash(conn)})
        return True

    def note_state(self, db: Writing, fingerprint: str, dates: RowTimes | None) -> None:
        from gungye_wiki.adapters.store.built_tables import BUILD_INFO
        from gungye_wiki.adapters.store.rows import note, take

        said = {"made_by": self.made_by, "fingerprint": fingerprint} | ({} if dates is None else {"times_since": json.dumps(dates.since)})
        take(db, BUILD_INFO, {"times_since", SAME, FORM_ERRORS} - said.keys())
        note(db, said)

    def copy_to(self, place: Path, fingerprint: str | None = None) -> bool:
        """A plain database file of this state (None: of any), put in place of an old one. False: there is none, nothing is written.

        It has the rows of this wiki alone: no link to another wiki, and nothing that tells of deleted rows. Where rows are refused there
        is no copy: it would be smaller than the wiki without a word. A copy of a database
        that is damaged stays as it is, with a sum that does not fit (`unharmed`)."""
        if not self.path.is_file():
            return False
        new = place.with_name(f"{place.name}-{time.time_ns()}.tmp")
        try:
            with self.reading() as conn, closing(sqlite3.connect(new, isolation_level=None)) as copy:
                made_by, holds = self.says(conn)
                if made_by != self.made_by or fingerprint not in (None, holds) or _not_clean(conn) or any_refused(conn):
                    return False
                conn.backup(copy)
                copy.execute("PRAGMA journal_mode = MEMORY")  # what is taken out below goes into no side file
                if fits(copy.serialize()):
                    self._own_alone(copy)
            new.replace(place)
            return True
        finally:
            new.unlink(missing_ok=True)

    def _own_alone(self, copy: sqlite3.Connection) -> None:
        """Takes out what no reader of a copy may see, and writes the file anew: the old pages still hold it."""
        from gungye_wiki.adapters.store.built_tables import BUILD_INFO
        from gungye_wiki.adapters.store.file_tables import drop_file_tables
        from gungye_wiki.adapters.store.rows import Writing, note, take
        from gungye_wiki.adapters.store.sync import apply, compare

        copy.execute("PRAGMA foreign_keys = ON")
        copy.execute("PRAGMA temp_store = MEMORY")
        copy.execute("PRAGMA secure_delete = ON")
        db = Writing(copy)
        with db.atomic():
            linked = rows_in(copy) if _has_links(copy) else None
            drop_file_tables(db)
            take(db, BUILD_INFO, [SAME, FORM_ERRORS, LOCAL_PASSAGES, DUMP_POLICY])
            if linked:
                rows, uids = linked
                apply(db, self.pack, compare(copy, without_links(rows), uids, None))
                drop_old_words(db)
                note(db, {"content_hash": content_hash(copy)})
        copy.execute("VACUUM")
        with db.atomic():
            put_sum(copy)


def _has_links(conn: sqlite3.Connection) -> bool:
    source = VIEW["source"]
    asked = (NODE.select(NODE.uid).where(NODE.type == PEER_ITEM), source.select(source.uid).where(source.kind == PEER_KIND))
    return any(ask(conn, query.limit(1)).fetchone() for query in asked)


def drop_old_words(db: Writing) -> None:
    """Inside a transaction: the search tables forget the words of rows that are gone."""
    from gungye_wiki.adapters.store.built_tables import CHUNK_FTS, NODE_FTS, SAID_FTS
    from gungye_wiki.adapters.store.rows import optimize

    for model in (NODE_FTS, SAID_FTS, CHUNK_FTS):
        optimize(db, model)


def _refuse_references_to_nothing(conn: sqlite3.Connection) -> None:
    """SQLite looks at references when it commits, which is too late for who writes files before."""
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.IntegrityError("a reference to nothing")


def end_rows(db: Writing, takes_out: bool) -> None:
    """After `apply`, in its transaction."""
    from gungye_wiki.adapters.store.rows import note

    conn = db.connection()
    _refuse_references_to_nothing(conn)
    if takes_out:
        drop_old_words(db)
        note_taken_out(db)
    note(db, {"content_hash": content_hash(conn)})


def note_taken_out(db: Writing) -> None:
    """Inside the transaction that takes rows out or replaces them."""
    from gungye_wiki.adapters.store.rows import note

    note(db, {NOT_CLEAN: "1"})


def _not_clean(conn: sqlite3.Connection) -> bool:
    return told(conn, NOT_CLEAN) != [None]


def clean_up(conn: sqlite3.Connection, folder: Path) -> None:
    """Outside a transaction, where the mark stands: writes the file anew and empties its side file. The mark goes when both have
    worked. It stays while somebody still reads an older state, or while there is no room."""
    if not _not_clean(conn):
        return
    from gungye_wiki.adapters.store.built_tables import BUILD_INFO
    from gungye_wiki.adapters.store.rows import Writing, take

    db = Writing(conn)
    with state_lock(folder):
        with db.atomic("DEFERRED"):
            whole = fits(conn.serialize())
        if not whole:
            raise Damaged(str(folder))
        conn.execute(f"PRAGMA busy_timeout = {int(CLEANING_WAIT * 1000)}")
        with suppress(sqlite3.OperationalError):
            conn.execute("VACUUM")
            state = conn.execute("PRAGMA data_version").fetchone()
            emptied = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()[0][0] == 0
            with db.atomic():
                if conn.execute("PRAGMA data_version").fetchone() == state:  # else another program filled it meanwhile: sum and mark are its own
                    if emptied:
                        take(db, BUILD_INFO, [NOT_CLEAN])
                    put_sum(conn)


def _sum(data: bytes | memoryview) -> int:
    head = bytearray(data[:100])
    for start, end in HEADER:
        if end <= len(head):
            head[start:end] = bytes(end - start)
    return zlib.crc32(memoryview(data)[100:], zlib.crc32(head))


def fits(data: bytes) -> bool:
    return len(data) >= 100 and int.from_bytes(data[60:64], "big") == _sum(data)


def put_sum(conn: sqlite3.Connection) -> None:
    """The last step of a transaction. `user_version` is a number of 32 bits with a sign that SQLite keeps for programs."""
    conn.execute("SAVEPOINT words")  # the search tables write what they still hold in memory; else they do so at COMMIT
    conn.execute("RELEASE words")
    conn.execute(f"PRAGMA user_version = {int.from_bytes(_sum(conn.serialize()).to_bytes(4, 'big'), 'big', signed=True)}")


def unharmed(place: Path) -> bool:
    """A copy with every page as it was written."""
    try:
        with place.open("rb") as f:
            head = f.read(100)
            if len(head) < 100:
                return False
            expected = int.from_bytes(head[60:64], "big")
            masked = bytearray(head)
            for start, end in HEADER:
                masked[start:end] = bytes(end - start)
            crc = zlib.crc32(masked)
            while chunk := f.read(1 << 20):
                crc = zlib.crc32(chunk, crc)
            return expected == crc
    except OSError:
        return False


def _as_put_in(conn: sqlite3.Connection) -> bool:
    return conn.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)] and told(conn, "content_hash") == [content_hash(conn)]


def sound(place: Path) -> bool:
    """A copy with every page as it was written, that SQLite finds whole, with the rows that were put in."""
    if not unharmed(place):
        return False
    try:
        with closing(sqlite3.connect(place)) as conn:
            return _as_put_in(conn)
    except sqlite3.DatabaseError:
        return False


def holds_only(folder: Path, fingerprint: str) -> bool:
    """The database in this folder has this state and no text of an earlier one, its side file included."""
    try:
        with closing(sqlite3.connect(f"{(folder / NAME).as_uri()}?mode=rw", uri=True, timeout=1.0, isolation_level=None)) as conn:
            return told(conn, "fingerprint") == [fingerprint] and not _not_clean(conn) and conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    except (sqlite3.Error, ValueError):
        return False


def rows_in(conn: sqlite3.Connection, only: Collection[str] | None = None) -> tuple[Rows, dict[Any, int]]:
    """All rows of the state that this transaction sees, and their numbers: also those that are refused."""
    from gungye_wiki.domain.model import row_pk_tuple

    wanted = set(only) if only is not None else None
    tables: dict[str, list[dict[str, Any]]] = {}
    uids: dict[Any, int] = {}
    for table in TABLE_ORDER:
        if wanted is not None and table not in wanted:
            continue
        found = numbered(conn, table, in_order=False)
        tables[table] = sorted(found.values(), key=lambda r: row_pk_tuple(table, r))
        uids |= {key_of(table, row): uid for uid, row in found.items()}
    for table, of_it in groupby(refused_in(conn), key=lambda r: r.table):
        if wanted is not None and table not in wanted:
            continue
        those = list(of_it)
        tables[table] = with_refused(table, tables.get(table, []), those)
        uids |= {key_of(table, r.row): r.uid for r in those}
    return Rows.in_order(tables), uids


def says_same(conn: sqlite3.Connection) -> bool:
    return told(conn, SAME) != [None]


def times_in(conn: sqlite3.Connection) -> RowTimes | None:
    """The times of all rows, None where nothing is said of them."""
    [since] = told(conn, "times_since")
    query = ROW_TIME.select(ITEM.row_key, ROW_TIME.created_at, ROW_TIME.updated_at, ROW_TIME.elsewhere).join(ITEM, on=ITEM.uid == ROW_TIME.uid)
    return None if since is None else RowTimes(json.loads(since), {key: [made, changed, bool(said)] for key, made, changed, said in ask(conn, query)})


def _empty(conn: sqlite3.Connection) -> None:
    """Takes everything out, inside the transaction: a file with a write-ahead log must not be exchanged while others have it open."""
    for kind in ("trigger", "view"):
        for name in things(conn, kind):
            conn.execute(f'DROP {kind} "{name}"')
    for those in (SCHEMA.sql.startswith("CREATE VIRTUAL TABLE"), ~SCHEMA.name.startswith("sqlite_")):  # a search table takes its own along
        for name in things(conn, "table", those):
            conn.execute(f'DROP TABLE "{name}"')
