"""A wide search: a group answers for a subject, and joins a SELECT of the caller. All names are invented."""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain.grouping import Group  # noqa: E402
from gungye_wiki.domain.themes import across, file_of, find_themes, join_places, parts  # noqa: E402
from scripts import build as build_cli  # noqa: E402
from scripts import query as query_cli  # noqa: E402
from tests.test_groups_store import A, B, C, D, GroupCase, node  # noqa: E402


def fn(path: str, name: str) -> str:
    return f"fn.shop/{path}.py::{name}"


REFUND = [fn("refund", "refund_order"), fn("window", "check_refund_window"), fn("pay", "cancel_payment")]
MAIL = [fn("mail", "send_mail"), fn("mail", "render_mail")]
NODES = {i: {"label": i.split("::")[1], "summary": ""} for i in [*REFUND, *MAIL, fn("alone", "refund_note")]}
GROUPS = {"g.refund": REFUND, "g.mail": MAIL}


class TestThemes(unittest.TestCase):
    def test_a_name_in_any_spelling_holds_the_same_words(self) -> None:
        self.assertEqual(parts("refundOrders"), parts("refund_order"))
        self.assertEqual(parts("환불 HTTPServer"), {"환불", "http", "server"})

    def test_a_group_brings_a_member_that_holds_no_word_of_the_question(self) -> None:
        (found,) = find_themes(NODES, GROUPS, ["refunds"])
        self.assertEqual((found.group, set(found.members)), ("g.refund", set(REFUND)))
        self.assertEqual(found.members[-1], fn("pay", "cancel_payment"))  # it holds none, so it comes last

    def test_more_members_with_the_word_fit_better(self) -> None:
        groups = {"g.few": [fn("alone", "refund_note"), *MAIL], "g.many": REFUND}
        self.assertEqual([t.group for t in find_themes(NODES, groups, ["refund"])], ["g.many", "g.few"])

    def test_no_word_or_no_group_finds_nothing(self) -> None:
        self.assertEqual(find_themes(NODES, GROUPS, ["delivery"]), [])
        self.assertEqual(find_themes(NODES, GROUPS, []), [])
        self.assertEqual(find_themes(NODES, {}, ["refund"]), [])

    def test_a_member_that_may_not_be_shown_is_left_out(self) -> None:
        shown = {i: n for i, n in NODES.items() if i != REFUND[0]}
        self.assertNotIn(REFUND[0], find_themes(shown, GROUPS, ["refund"])[0].members)

    def test_the_themes_take_turns(self) -> None:
        both = across(find_themes(NODES, GROUPS, ["refund", "mail"]))
        self.assertEqual({both[0] in REFUND, both[1] in REFUND}, {True, False})

    def test_a_place_that_both_ways_find_comes_first(self) -> None:
        found = join_places([MAIL[0], REFUND[0]], [REFUND[1], REFUND[0]])
        self.assertEqual((found[0].name, found[0].sql, found[0].wide), ("shop/refund.py", True, True))
        self.assertEqual({p.name for p in found}, {"shop/refund.py", "shop/mail.py", "shop/window.py"})
        self.assertEqual(file_of("table.db/shop/orders"), "table.db/shop/orders")


class TestTheCommand(GroupCase):
    def select(self, sql: str) -> str:
        """A file that holds it, as `--global-sql` takes it."""
        path = Path(self.kb) / "select.sql"
        path.write_text(sql, encoding="utf-8")
        return str(path)

    def ready(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("reading", "reading", (A, D)), Group("rest", "rest", (B, C))]))
        self.assertEqual(self.cli(build_cli)[0], 0)

    def test_it_lists_a_place_that_only_the_group_leads_to(self) -> None:
        self.ready()
        code, said = self.cli(query_cli, "read", "--global")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"app/users\.py \(group\)")
        self.assertNotIn("sql", said)  # no SELECT, and the usual search takes no part
        self.assertIn("calculated groups, not evidence", said)

    def test_a_select_of_the_caller_joins_the_groups(self) -> None:
        self.ready()
        sql = f"SELECT id FROM node WHERE id IN ('{A}', '{B}') UNION ALL SELECT 'no such row'"
        code, said = self.cli(query_cli, "read", "--global", "--global-sql", self.select(sql))
        self.assertEqual(code, 0, said)
        self.assertIn("your SELECT (2 row(s) of this KB)", said)
        self.assertRegex(said, r"app/orders\.py \(sql and group\)")
        self.assertNotIn("no such row", said)

    def test_the_select_may_read_and_nothing_else(self) -> None:
        self.ready()
        other = Path(self.kb) / "other.db"
        endless = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
        for sql in ("DELETE FROM node", "DROP TABLE node", "PRAGMA table_info(node)", f"ATTACH DATABASE '{other.as_posix()}' AS o",
                    "SELECT 1; DELETE FROM node", "SELECT zeroblob(100000000)", "SELECT nothing FROM nowhere"):
            with self.subTest(sql=sql):
                code, said = self.cli(query_cli, "read", "--global", "--global-sql", self.select(sql))
                self.assertEqual(code, 0, said)  # the groups stand in
                self.assertTrue(said.lstrip().startswith("[note] only calculated groups were used: --global-sql did not run: "), said)
                self.assertRegex(said, r"app/users\.py \(group\)")
                self.assertNotIn("your SELECT", said)
                self.assertEqual(self.cli(query_cli, "read", "--global")[0], 0)  # and nothing was changed
        self.assertFalse(other.exists())
        code, said = self.cli(query_cli, "read", "--global", "--global-sql", str(other))
        self.assertEqual(code, 2, said)
        self.assertIn("cannot be read", said)
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "kb.db"
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("CREATE TABLE t(x)")
            with self.assertRaisesRegex(ValueError, "too long"):
                SqliteStore(str(db)).select_ids(endless, 10, seconds=0.2)

    def test_words_of_the_subject_go_to_the_groups(self) -> None:
        self.ready()
        self.assertRegex(self.cli(query_cli, "환불", "--global", "--global-words", "read")[1], r"app/users\.py \(group\)")

    def test_a_failed_select_and_groups_without_a_hit_are_no_empty_answer(self) -> None:
        self.ready()
        code, said = self.cli(query_cli, "read", "--global", "--global-words", "zeppelin", "--global-sql", self.select("SELECT nothing"))
        self.assertEqual(code, 2, said)
        self.assertIn("did not run", said)
        self.assertNotIn("RESULT", said)

    def test_a_select_stands_in_for_groups_that_cannot_be_used(self) -> None:
        self.ready()
        self.tool(node("fn.app/orders.py::extra"))  # now the groups are old
        code, said = self.cli(query_cli, "read", "--global", "--global-sql", self.select(f"SELECT '{A}'"))
        self.assertEqual(code, 0, said)
        self.assertIn("[note] only your SELECT was used: the groups cannot be used", said)
        self.assertIn("found by your SELECT (1 row(s) of this KB);", said)
        self.assertRegex(said, r"app/orders\.py \(sql\)")
        for sql in ("SELECT nothing", "SELECT 'no such row'"):  # neither way is left, or it finds nothing
            with self.subTest(sql=sql):
                code, said = self.cli(query_cli, "read", "--global", "--global-sql", self.select(sql))
                self.assertEqual(code, 2, said)
                self.assertIn("the groups cannot be used", said)

    def test_old_groups_are_refused_and_can_be_asked_for(self) -> None:
        self.ready()
        self.tool(node("fn.app/orders.py::extra"))
        code, said = self.cli(query_cli, "read", "--global")
        self.assertEqual(code, 2, said)
        self.assertIn("group.py", said)
        self.assertEqual(self.cli(query_cli, "read", "--global", "--include-stale")[0], 0)

    def test_what_it_does_not_heed_is_refused(self) -> None:
        self.ready()
        for args in (("--global",), ("read", "--global", "--confidence", "heuristic"), ("read", "--global-words", "x"), ("read", "--global-sql", "SELECT 1"), ("read", "--global", "--limit", "0")):
            with self.subTest(args=args):
                self.assertEqual(self.cli(query_cli, *args)[0], 2)

    def test_the_usual_answer_stays_as_it_was(self) -> None:
        self.ready()
        self.assertNotIn("[places]", self.cli(query_cli, "read")[1])


class TestAPackWithoutGroups(GroupCase):
    def test_the_select_stands_alone(self) -> None:
        self.kb = self.kb.parent / "library"
        for part, to in (("kb", self.kb), ("regulations", self.kb.parent / "regulations")):  # by name: a blind set is beside them
            shutil.copytree(ROOT / "examples" / "town-library" / part, to, ignore=shutil.ignore_patterns("*.db*"))
        self.assertEqual(self.cli(build_cli)[0], 0)
        sql = self.kb / "select.sql"
        sql.write_text("SELECT id FROM node ORDER BY id LIMIT 3", encoding="utf-8")
        code, said = self.cli(query_cli, "loan", "--global", "--global-sql", str(sql))
        self.assertEqual(code, 0, said)
        self.assertIn("only your SELECT was used", said)
        self.assertIn("your SELECT (3 row(s) of this KB)", said)


if __name__ == "__main__":
    unittest.main()
