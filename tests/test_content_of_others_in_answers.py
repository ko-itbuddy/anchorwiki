"""Rows that hold content of a KB which is not public come out in no answer; the answer says how many, and nothing of them."""

from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters import peers as peers_of  # noqa: E402
from gungye_wiki.adapters.cache.kept_copies import KeptCopies  # noqa: E402
from gungye_wiki.adapters.cache.kept_facts import KeptFacts  # noqa: E402
from gungye_wiki.adapters.peers import PeersOfThisMachine, read_identity  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.telling import Facts  # noqa: E402
from scripts import answer, check, peers, query  # noqa: E402
from tests.test_map_kb import git, run  # noqa: E402
from tests.test_peers import NamingCase, a_node  # noqa: E402

WORD = "approve_refund_now"


class TestContentOfOthers(NamingCase):
    def setUp(self) -> None:
        super().setUp()
        self.shop = self.new_kb("shop", "--name", "shop", "--visibility", "private")
        self.tell(self.shop, WORD)
        self.home = self.new_kb("home", "--name", "home")
        rows = Rows.empty()
        rows.upsert("node", self.rule("rule.told", f"refunds go through {WORD}()"))
        rows.upsert("node", self.rule("rule.own", "refunds take seven days"))
        self.assertEqual(self.write(self.home, rows)[1], "")  # the list is empty: nothing to compare with

    def rule(self, node_id: str, label: str) -> dict:
        return a_node(node_id, label=label)

    def tell(self, kb: Path, name: str) -> None:
        rows = Rows.empty()
        rows.upsert("source", {"name": "store-api", "kind": "code", "location": "../api", "main_branch": "main", "settings_json": "{}"})
        code = json.dumps({"path": "app/refunds.py", "symbol": name})
        rows.upsert("node", a_node(f"fn.store-api/app/refunds.py::{name}", type="function", label=name, origin="extract", attrs_json=code))
        self.assertEqual(self.write(kb, rows)[1], "")

    def said(self, script=answer, *more: str) -> str:
        code, out, err = run(script.main, *(more or ("refunds",)), "--kb", str(self.home))
        self.assertEqual(code, 0, out + err)
        return out + err

    def shown(self) -> set[str]:
        for script in (answer, query):
            text = self.said(script)
            found = {name for name in ("rule.told", "rule.own") if name in text}
            self.assertIn("rule.own", found)
        packet = json.loads(run(answer.main, "refunds", "--format", "json", "--kb", str(self.home))[1])
        self.assertEqual({f["id"] for f in packet["facts"]}, found)
        return found

    def test_it_is_left_out_as_soon_as_the_other_one_is_on_the_list(self) -> None:
        self.assertEqual(self.shown(), {"rule.told", "rule.own"})
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(run(check.main, "--kb", str(self.home))[0], 1)
        for _ in range(2):  # made anew, then the kept view
            self.assertEqual(self.shown(), {"rule.own"})
            self.assertIn("1개를 뺐습니다", self.said())
            self.assertIn("left out: 1 row(s)", self.said(query))
        for text in (self.said(), self.said(query), self.said(answer, "refunds", "--in-parts"), self.said(answer, WORD), self.said(query, WORD)):
            self.assertIn("1", text)
            self.assertNotIn("shop", text)
            self.assertNotIn("go through", text)
        self.assertNotIn(WORD, self.said())

    def test_a_new_row_over_there_changes_the_next_answer(self) -> None:
        rows = Rows.empty()
        rows.upsert("node", self.rule("rule.later", "refunds need close_the_drawer()"))
        self.assertEqual(self.write(self.home, rows)[1], "")
        self.ok(peers, "add", str(self.shop))
        self.assertIn("rule.later", self.said())
        self.tell(self.shop, "close_the_drawer")
        self.assertNotIn("rule.later", self.said())

    def test_one_that_cannot_be_read_is_counted_and_the_rows_stay(self) -> None:
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(self.shown(), {"rule.own"})
        (self.shop / "dumps").rename(self.shop / "away")
        self.assertEqual(self.shown(), {"rule.told", "rule.own"})
        self.assertIn("1개를 읽지 못해", self.said())
        self.assertIn("not compared: 1 knowledge base(s)", self.said(query))
        self.assertNotIn("shop", self.said())

    def test_the_readable_ones_are_compared_although_another_is_away(self) -> None:
        other = self.new_kb("other", "--name", "other", "--visibility", "private")
        for kb in (self.shop, other):
            self.ok(peers, "add", str(kb))
        (other / "dumps").rename(other / "away")
        self.assertEqual(self.shown(), {"rule.own"})
        self.assertIn("1개를 읽지 못해", self.said())

    def test_a_private_kb_and_public_ones_change_nothing(self) -> None:
        self.ok(peers, "add", str(self.shop))
        me = read_identity(self.home)
        rows = self.write(self.home, Rows.empty())[0]
        self.assertEqual(PeersOfThisMachine(self.home, me).compared(rows).left_out, 1)
        toml = self.shop / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace('"private"', '"public"'), encoding="utf-8")
        self.assertEqual(self.shown(), {"rule.told", "rule.own"})
        self.assertNotIn("뺐습니다", self.said())


class TestWhatIsKeptOfOthers(TestContentOfOthers):
    """Everything above holds with a kept entry as well; here is what the entry itself must not do."""

    def setUp(self) -> None:
        super().setUp()
        self.cache = self.home.parent / "own-cache"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.cache)))
        self.kept = self.cache / "others"

    def entries(self) -> list[Path]:
        return sorted(self.kept.iterdir()) if self.kept.is_dir() else []

    def fresh(self) -> set[str]:
        shutil.rmtree(self.cache / "views", ignore_errors=True)
        return self.shown()

    def begin(self) -> Path:
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(self.fresh(), {"rule.own"})
        (entry,) = self.entries()
        return entry

    def times_taken_out(self) -> int:
        with mock.patch.object(peers_of, "facts_of", wraps=peers_of.facts_of) as taken:
            self.assertEqual(self.fresh(), {"rule.own"})
        return taken.call_count

    def test_the_second_answer_uses_the_entry(self) -> None:
        self.begin()
        self.assertEqual(self.times_taken_out(), 0)

    def test_one_byte_over_there_is_seen_by_the_next_answer(self) -> None:
        entry = self.begin()
        before = entry.read_bytes()
        nodes = self.shop / "dumps" / "node.sql"
        nodes.write_bytes(nodes.read_bytes().replace(WORD.encode(), WORD.encode() + b"s"))
        self.assertEqual(self.fresh(), {"rule.told", "rule.own"})
        self.assertNotEqual(entry.read_bytes(), before)
        self.assertEqual(self.entries(), [entry])

    def test_another_address_of_its_repository_is_seen_too(self) -> None:
        api = self.shop / ".." / "api"
        api.mkdir()
        git(api, "init", "-q")
        self.begin()
        self.assertEqual(self.times_taken_out(), 0)
        git(api, "remote", "add", "origin", "https://git.example.com/team/refunds-of-the-shop.git")
        self.assertEqual(self.times_taken_out(), 1)
        rows = Rows.empty()
        rows.upsert("node", self.rule("rule.place", "see git.example.com/team/refunds-of-the-shop"))
        self.assertIn("of the knowledge base shop", self.write(self.home, rows)[1])

    def test_a_broken_entry_is_read_again_from_the_kb(self) -> None:
        entry = self.begin()
        whole = entry.read_bytes()
        head, _, _ = whole.partition(b"\n")
        for broken in (b"", whole[: len(whole) // 2], whole.replace(WORD.encode(), b"another_word_now__"), head + b"\n{}", b"\xff\xfe", b"[]"):
            with self.subTest(broken=broken[-20:]):
                entry.write_bytes(broken)
                self.assertEqual(self.times_taken_out(), 1)
                self.assertEqual(entry.read_bytes(), whole)

    @unittest.skipIf(os.name == "nt", "Windows has no such rights")
    def test_only_the_user_can_read_it_and_nothing_is_used_that_others_could_write(self) -> None:
        entry = self.begin()
        self.assertEqual((self.kept.stat().st_mode & 0o777, entry.stat().st_mode & 0o777), (0o700, 0o600))
        entry.chmod(0o644)
        self.assertEqual(self.times_taken_out(), 1)
        self.assertEqual(entry.stat().st_mode & 0o777, 0o600)
        entry.unlink()
        self.kept.chmod(0o755)
        self.assertEqual(self.times_taken_out(), 1)
        self.assertEqual(self.entries(), [])

    def test_a_folder_that_cannot_be_made_only_costs_time(self) -> None:
        self.cache.mkdir()
        self.kept.write_text("a file of someone", encoding="utf-8")
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(self.fresh(), {"rule.own"})
        self.assertEqual(self.kept.read_text(encoding="utf-8"), "a file of someone")

    def test_it_goes_with_the_kb_that_leaves_the_list(self) -> None:
        self.begin()
        self.ok(peers, "remove", "shop")
        self.shown()
        self.assertEqual(self.entries(), [])

    def test_a_purge_over_there_takes_it_away(self) -> None:
        self.begin()
        self.assertEqual(KeptCopies(self.cache, self.shop).clear("now")[1], [])
        self.assertEqual(self.entries(), [])

    def test_a_kb_that_wants_nothing_kept(self) -> None:
        for kb in (self.home, self.shop):
            with self.subTest(kb=kb.name):
                text = (kb / "kb.toml").read_text(encoding="utf-8")
                self.assertIn('cache = "', text)
                (kb / "kb.toml").write_text("\n".join('cache = "null"' if x.startswith("cache = ") else x for x in text.splitlines()) + "\n", encoding="utf-8")
                if kb is self.home:
                    self.ok(peers, "add", str(self.shop))
                self.assertEqual(self.shown(), {"rule.own"})
                self.assertEqual(self.entries(), [])
                (kb / "kb.toml").write_text(text, encoding="utf-8")

    def test_a_value_that_is_masked_is_never_kept(self) -> None:
        KeptFacts(self.cache).put(self.shop, "x", Facts({"password = 'hunter2-Zq9xLw7'": "password = 'hunter2-Zq9xLw7'"}, ()))
        self.assertEqual(self.entries(), [])

    def test_two_at_once_begin_with_nothing_kept(self) -> None:
        facts = Facts({f"name_{n}": f"name_{n}" for n in range(2)}, ("a" * 40,))
        kept = KeptFacts(self.cache)

        def one(_: int) -> bool:
            found = kept.get(self.shop, "x")
            if found is None:
                kept.put(self.shop, "x", facts)
            return found in (None, facts)

        with ThreadPoolExecutor(2) as pool:
            self.assertTrue(all(pool.map(one, range(4))))
        self.assertEqual(kept.get(self.shop, "x"), facts)
        self.assertEqual(len(self.entries()), 1)


if __name__ == "__main__":
    unittest.main()
