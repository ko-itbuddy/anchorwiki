"""What a question searches in is the same, whether it began as the living database or was built from nothing."""

from __future__ import annotations

import copy
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from tests.living_codec import example_rows, WikiCodec  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store import following  # noqa: E402
from gungye_wiki.adapters.store.following import seeded_view  # noqa: E402
from gungye_wiki.adapters.store.living import LivingDatabase  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.record_date import RowTimes  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from scripts import answer, build, record  # noqa: E402
from tests.test_living_database import node, one_file, with_a_changed_letter  # noqa: E402
from tests.test_peers import run  # noqa: E402
from tests.test_sync_of_rows import told  # noqa: E402

SHOP = ROOT / "examples" / "shop" / "kb" / "dumps"

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
AT = "2026-12-01T00:00:00+00:00"


def without_clock(answered: str) -> dict:
    """An answer without what says when it was made and what was read for it."""
    said = json.loads(answered)
    del said["answered_at"], said["sync"]["synced_at"], said["sync"]["fetched_sources"]
    return said


class SeededView(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = replace(WikiCodec().load(str(SHOP)), rows=example_rows("shop"))
        self.living = LivingDatabase(self.home / "rows", PACK)
        self.living.bring_up(self.state.fingerprint, lambda: (self.state.rows, self.state.fingerprint, self.state.uids, RowTimes(None, {})))
        (self.home / "work").mkdir()
        self.stores = seeded_view(lambda: self.home / "rows", self.home / "work")

    def checked(self) -> tuple[Rows, dict]:
        """Rows as a check leaves them: one more row, one of less trust, one without its label; and what belongs to a view alone."""
        rows = copy.deepcopy(self.state.rows)
        first, second = rows.table("node")[:2]
        rows.upsert("node", {**first, "label": "another label"})
        rows.upsert("node", {**second, "confidence": "heuristic"})
        rows.upsert("node", node("fn.new::a"))
        keys = [row_key_for_row("node", n) for n in rows.table("node")]
        members = [n["id"] for n in rows.table("node")]
        return rows, {
            "times": {"@created": {first["id"]: AT}, "@updated": {second["id"]: AT, "fn.none": AT}}, "groups": {"g": members}, "refuted": {f"node:{second['id']}"},
            "uids": self.state.uids, "dates": RowTimes("2026-01-01", {k: [AT, None, False] for k in keys[:3]})}

    def says(self, place: Path) -> dict:
        with closing(sqlite3.connect(place)) as conn:
            more = {t: sorted(conn.execute(f"SELECT * FROM {t}")) for t in ("group_row", "group_word", "group_member", "group_size")}
            info = dict(conn.execute("SELECT key, value FROM build_info WHERE key <> 'content_hash'"))
        return told(place) | more | {"info": info}

    def test_both_parts_equal_a_build_from_nothing(self) -> None:
        rows, more = self.checked()
        fewer = copy.deepcopy(rows)
        fewer.set_table("node", [n for n in rows.table("node") if n["id"] != "fn.new::a"])
        for part, those in (("full", rows), ("current", fewer)):
            with mock.patch.object(SqliteStore, "fill", side_effect=AssertionError("filled anew")):
                store = self.stores(part)
                store.rebuild(those, PACK, "x", **more)
            plain = SqliteStore(str(self.home / part / "kb.db"))
            plain.rebuild(those, PACK, "x", **more)
            seeded, anew = self.says(store.db_path), self.says(plain.db_path)
            for name in anew:
                self.assertEqual(seeded[name], anew[name], f"{part}: {name}")

    def test_the_living_database_is_only_read(self) -> None:
        before = told(self.living.path)
        rows, more = self.checked()
        self.stores("full").rebuild(rows, PACK, "x", **more)
        self.assertEqual(told(self.living.path), before)

    def test_a_damaged_living_database_gives_no_view(self) -> None:
        rows, more = self.checked()
        plain = SqliteStore(str(self.home / "plain.db"))
        plain.rebuild(rows, PACK, "x", **more)
        anew, whole = self.says(plain.db_path), one_file(self.living.path)
        for name in ("node_fts_key", "node_fts_key_by_id", "sqlite_autoindex_node_1"):
            with self.subTest(name):
                self.living.path.write_bytes(with_a_changed_letter(whole, name))
                store = self.stores("full")
                store.rebuild(rows, PACK, "x", **more)
                self.assertEqual(self.says(store.db_path), anew)
                with closing(sqlite3.connect(store.db_path)) as conn:
                    self.assertEqual(conn.execute("PRAGMA integrity_check(1)").fetchall(), [("ok",)])

    def test_without_a_living_database_it_is_built_from_nothing(self) -> None:
        rows, more = self.checked()
        for place in (None, self.home / "none"):
            store = seeded_view(lambda: place, self.home / "work")("full")
            store.rebuild(rows, PACK, "x", **more)
            self.assertEqual(store.fingerprint(), "x")
        self.assertFalse((self.home / "none").exists(), "a question makes no living database")

    def test_what_a_view_takes_out_is_not_in_its_database(self) -> None:
        with_word = copy.deepcopy(self.state.rows)
        passage = with_word.table("chunk")[0]
        passage["text"] += " qzxvjword 뷁쀍"
        self.living.bring_up("with", lambda: (with_word, "with", self.state.uids, RowTimes(None, {})))
        without = copy.deepcopy(self.state.rows)
        for table in ("chunk", "chunk_node"):
            without.set_table(table, [r for r in without.table(table) if r["chunk_id"] != passage["chunk_id"]])
        took, real = [], following.SeededStore._take_in

        def take_in(*args) -> bool:
            took.append(real(*args))
            return took[-1]

        def holds(part: str) -> list[str]:
            data = (self.home / "work" / part / "kb.db").read_bytes()
            return [w for w in ("zxvjword", "뷁쀍") if w.encode() in data]

        more = {"uids": self.state.uids, "dates": RowTimes(None, {})}
        with mock.patch.object(following, "WHOLE", 0), mock.patch.object(following.SeededStore, "_take_in", take_in):
            self.stores("full").rebuild(without, PACK, "w", **more)  # from the living database, which holds the word
            self.assertEqual(holds("full"), [])
            self.stores("full").rebuild(with_word, PACK, "x", **more)
            self.assertEqual(holds("full"), ["zxvjword", "뷁쀍"])
            self.stores("current").rebuild(without, PACK, "y", **more)  # from "full", which holds it
            self.assertEqual(holds("current"), [])
        self.assertEqual(took, [True, True, True])

    def test_the_program_asks_the_copy_and_answers_as_without_it(self) -> None:
        kb = self.home / "wiki"
        shutil.copytree(SHOP.parents[1], kb, ignore=shutil.ignore_patterns("kb.db*", ".state"))
        (kb / ".gitignore").write_text(".state/\nkb.db*\n", encoding="utf-8")
        row = {**node("rule.new"), "type": "policy_rule", "label": "new refund rule", "summary": "an invented rule", "origin": "agent",
               "attrs_json": json.dumps({"doc_id": "shipping.md", "section": "출고 기준"})}
        at, asked = ("--kb", str(kb / "kb")), ("new refund rule", "--format", "json")
        for done in (("init", "-q", "-b", "main"), ("add", "-A"), ("-c", "user.name=someone", "-c", "user.email=someone@example.com", "commit", "-qm", "begin")):
            subprocess.run(["git", "-C", str(kb), *done], check=True, capture_output=True)
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.home / "cache")}):
            for script, given in ((build, ()), (record, ("node", "--evidence", "shop-docs:shipping.md:출고 기준", "--json", json.dumps(row))), (build, ())):
                code, answered = run(script, *given, *at)
                self.assertEqual(code, 0, answered)
            # In a wiki this small the check changes more than one row in five; the copy is to be taken here all the same.
            with mock.patch.object(following, "WHOLE", 0), mock.patch.object(SqliteStore, "fill", side_effect=AssertionError("filled anew")):
                seeded = run(answer, *asked, *at)
            toml = kb / "kb" / "kb.toml"
            toml.write_text(toml.read_text(encoding="utf-8").replace('cache = "sqlite-cache"', 'cache = "null"'), encoding="utf-8")
            anew = run(answer, *asked, *at)
        self.assertEqual((seeded[0], anew[0]), (0, 0), seeded[1] + anew[1])
        self.assertIn("rule.new", seeded[1])
        self.assertEqual(without_clock(seeded[1]), without_clock(anew[1]))


if __name__ == "__main__":
    unittest.main()
