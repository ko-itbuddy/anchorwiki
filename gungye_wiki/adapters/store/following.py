"""Databases that begin as a copy and take in only the rows that differ: `kb.db`, and what a question searches in."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.store.living import WHOLE, LivingDatabase, NotLiving, drop_old_words, made_here, sound, unharmed
from gungye_wiki.adapters.store.opened import told
from gungye_wiki.adapters.store.sqlite_store import STORE_LAYOUT_VERSION, SqliteStore, refusal_of, remove_unfinished
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.domain.model import TABLE_ORDER, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.record_date import RowTimes
from gungye_wiki.domain.stored_tables import numbers_for


class FollowingStore(SqliteStore):
    """`folder` gives the place of the living database, None where nothing may be kept: then every build makes the file anew."""

    def __init__(self, db_path: str, folder: Callable[[], Path | None]) -> None:
        super().__init__(db_path)
        self._folder = folder

    def verified_for(self, expected_fingerprint: str, pack: Pack) -> bool:
        """True when `kb.db` is an intact, checksummed copy built by this program+pack for `expected_fingerprint`."""
        if not self.db_path.is_file() or is_link(self.db_path) or not unharmed(self.db_path):
            return False
        expected_made_by = f"{made_here()}{pack.raw_fingerprint} {unicodedata.unidata_version}"
        try:
            with closing(sqlite3.connect(str(self.db_path))) as conn:
                conn.execute("PRAGMA query_only = ON")
                if told(conn, "fingerprint", "layout_version", "made_by") != [expected_fingerprint, STORE_LAYOUT_VERSION, expected_made_by]:
                    return False
                return conn.execute("PRAGMA foreign_key_check").fetchone() is None
        except (sqlite3.Error, OSError):
            return False

    def rebuild(
        self, rows: Rows, pack: Pack, fingerprint: str, discard: bool = False, times: Mapping[str, Mapping[str, str]] | None = None,
        groups: Mapping[str, Collection[str]] | None = None, refuted: Collection[str] = (),
        uids: Mapping[Any, int] | None = None, dates: RowTimes | None = None,
    ) -> str | None:
        remove_unfinished(self.db_path)
        built = self.db_path.with_name(f"{self.db_path.name}-new")  # git leaves out `kb.db-*`, and what SQLite puts beside it
        if times or groups or refuted or not self._copied(built, rows, pack, fingerprint, uids or {}, dates, discard):
            return super().rebuild(rows, pack, fingerprint, discard, times, groups, refuted, uids, dates)
        try:
            warning = self._guard_existing(built, discard)
            built.replace(self.db_path)
        finally:
            built.unlink(missing_ok=True)
        return warning

    def _copied(
        self, built: Path, rows: Rows, pack: Pack, fingerprint: str, uids: Mapping[Any, int], dates: RowTimes | None, anew: bool,
    ) -> bool:
        """`built` becomes a copy of the living database that is sound. One that is not is filled anew, once. RowsRefused where rows of the
        wiki break a rule."""
        folder = self._folder()
        if folder is None:
            return False
        database = LivingDatabase(folder, pack)
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            for again in (True,) if anew else (False, True):
                database.bring_up(fingerprint, lambda: (rows, fingerprint, uids, dates), again)
                if database.refuses() and (refusal := refusal_of(rows, pack, uids)) is not None:
                    raise refusal  # also for a link to another wiki, which the file below would only leave out
                if not database.copy_to(built, fingerprint):
                    return False
                if sound(built):
                    return True
            return False
        except (NotLiving, sqlite3.DatabaseError):  # no place for it, held for too long, or damaged beyond use
            return False


class SeededStore(SqliteStore):
    """The database of a checked view, in a folder of one command. `seed` puts a copy to begin with in its place, or returns False."""

    def __init__(self, db_path: str, seed: Callable[[Path, Pack], bool]) -> None:
        super().__init__(db_path)
        self._seed = seed

    def rebuild(
        self, rows: Rows, pack: Pack, fingerprint: str, discard: bool = False, times: Mapping[str, Mapping[str, str]] | None = None,
        groups: Mapping[str, Collection[str]] | None = None, refuted: Collection[str] = (),
        uids: Mapping[Any, int] | None = None, dates: RowTimes | None = None,
    ) -> str | None:
        try:
            if self._seed(self.db_path, pack) and self._take_in(rows, pack, fingerprint, times or {}, groups or {}, refuted, uids or {}, dates):
                return None
        except (NotLiving, sqlite3.Error):  # a build from nothing says what is wrong with the rows
            pass
        self.db_path.unlink(missing_ok=True)
        return super().rebuild(rows, pack, fingerprint, discard, times, groups, refuted, uids, dates)

    def _take_in(
        self, rows: Rows, pack: Pack, fingerprint: str, times: Mapping[str, Mapping[str, str]], groups: Mapping[str, Collection[str]],
        refuted: Collection[str], uids: Mapping[Any, int], dates: RowTimes | None,
    ) -> bool:
        from gungye_wiki.adapters.store.built_tables import BUILD_INFO, GROUPS
        from gungye_wiki.adapters.store.rows import Writing, note, take
        from gungye_wiki.adapters.store.sync import apply, compare, write_filter_times

        with closing(sqlite3.connect(self.db_path, isolation_level=None)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA temp_store = MEMORY")
            db = Writing(conn)
            with db.atomic():
                change = compare(conn, rows, numbers_for(rows, uids), dates)
                if len(change) * WHOLE > sum(len(rows.table(t)) for t in TABLE_ORDER):
                    return False
                apply(db, pack, change)
                write_filter_times(db, times)
                for model in GROUPS:
                    model.delete().execute(db)
                take(db, BUILD_INFO, ("made_by", "content_hash", "times_since", "group_rows", "groups", "group_members"))
                self._insert_groups(db, rows, pack, groups, refuted)
                note(db, {"fingerprint": fingerprint} | ({} if dates is None else {"times_since": json.dumps(dates.since)}))
                if change.takes_out:
                    drop_old_words(db)
            if change.takes_out:  # a view is kept: nothing of what was taken out may stay in its pages
                conn.execute("VACUUM")
        return True


def seeded_view(folder: Callable[[], Path | None], work: Path) -> Callable[[str], SeededStore]:
    """The stores of one checked view: "full" begins as the living database, every other part as "full"."""

    def from_living(place: Path, pack: Pack) -> bool:
        kept = folder()
        return kept is not None and LivingDatabase(kept, pack, wait=1.0).copy_to(place) and unharmed(place)

    def from_full(place: Path, pack: Pack) -> bool:
        full = work / "full" / place.name
        if not full.is_file():
            return False
        place.write_bytes(full.read_bytes())
        return True

    def store(part: str) -> SeededStore:
        (work / part).mkdir(exist_ok=True)
        return SeededStore(str(work / part / "kb.db"), from_living if part == "full" else from_full)

    return store
