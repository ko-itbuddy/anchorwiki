"""Links between knowledge bases: stored in one, shown beside the answer, and never a fact of it."""

from __future__ import annotations

import ast
import atexit
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.peers import read_identity
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain import shell_words
from gungye_wiki.domain.disclosure import PEER_ITEM, Peer
from gungye_wiki.domain.links import Link, address_of, link_rows, links_of, quoted, state_of, without_links
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import lint_pack
from gungye_wiki.domain.row_time import times_of
from gungye_wiki.domain.peer_items import PeerItem, PeerReading
from scripts import add_source, answer, build, check, delete, fetch, link, peers, promote, query, record, restore, review
from scripts._wiring import load_kb_context
from tests.test_peers import NamingCase, a_node, run
from tests.hashes import read_of  # noqa: E402
from tests.living_codec import read_rows, whole_state, write_rows  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
API, POLICY = "rule.refund_api", "rule.refund_policy"
MADE: list[tuple[Path, Path]] = []  # the two KBs of LinkCase as they were built: the folder they were built in, and a copy


def item(item_id: str = API, url: str = "", **more) -> PeerItem:
    fields = {"type": "policy_rule", "label": "환불 API", "summary": "", "claimed": "heuristic", "doubt": "", "refuted": False, "sha256": "aa"}
    return PeerItem(id=item_id, attrs_json=json.dumps({"origin_url": url} if url else {}), **{**fields, **more})


class TestBuiltIn(unittest.TestCase):
    def test_every_pack_knows_links_and_its_lint_is_content(self) -> None:
        for folder in sorted((ROOT / "packs").iterdir()):
            if (folder / "pack.toml").is_file():
                pack = TomlPackLoader().load(str(folder))
                self.assertIn(PEER_ITEM, pack.node_types, folder.name)
                self.assertEqual(lint_pack(pack), [], folder.name)


class TestOnePlaceForSources(unittest.TestCase):
    def test_another_kb_has_no_place(self) -> None:
        raw = {"name": "kb.shop", "kind": "ext.kb", "location": "", "main_branch": None, "settings_json": "{}"}
        with self.assertRaisesRegex(ValueError, "no folder to read"):
            resolve_source(raw, "/x", LocalFS(ROOT))
        self.assertEqual(own_sources([raw]), [])

    def test_nobody_else_turns_a_row_into_a_place(self) -> None:
        """A second resolver would give a link the folder of this KB, and stamp its commit on another one."""
        for path in sorted((ROOT / "gungye_wiki" / "application").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            if path.name != "sources.py":
                self.assertNotRegex(text, r"""resolve_path\([^)]*\[["']location["']\]\)\)?,\s*main_branch""", path.name)
                for call in (n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Source"):
                    self.assertNotIn("['location']", ast.unparse(call), path.name)
                for found in re.finditer(r"""(own_sources\()?[\w.]+\.table\("source"\)""", text):
                    line = text[text.rfind("\n", 0, found.start()) + 1 : text.find("\n", found.end())]
                    if not found.group(1) and "PEER_KIND" not in line and "claims(" not in line and path.name != "links_uc.py" and not found.group(0).startswith("own."):
                        self.fail(f"{path.name} reads sources without leaving out other KBs: {line.strip()}")


class TestWords(unittest.TestCase):
    def test_an_address_holds_no_user_no_question_and_no_token(self) -> None:
        for given, kept in (
            ("https://" + "u:pw" + "@wiki.example.com:8443/a/b?token=abc#x", "https://wiki.example.com:8443/a/b"),
            ("https://wiki.example.com/a", "https://wiki.example.com/a"),
            ("file:///etc/passwd", ""), ("javascript:alert(1)", ""), ("https://[", ""), ("", ""),
        ):
            self.assertEqual(address_of(item(url=given)), kept, given)

    def test_a_part_of_a_page_is_named_only_when_the_page_alone_is_another_item(self) -> None:
        page, part = item("a", "https://w.example.com/p"), item("b", "https://w.example.com/p#refund")
        self.assertEqual(address_of(part), "https://w.example.com/p")
        self.assertEqual(address_of(part, [page, part]), "https://w.example.com/p#refund")

    def test_their_words_are_one_short_line(self) -> None:
        self.assertEqual(quoted("a\n## b\x1b[31m `c`"), "a ## b [31m 'c'")
        self.assertEqual(len(quoted("x" * 500)), 200)


class TestState(unittest.TestCase):
    peer = Peer("shop", "id1", "public")

    def state(self, sha: str = "aa", newest: str = "", then: str = "", kb_id: str = "id1", here: bool = True) -> str:
        reading = PeerReading(self.peer, {API: item(sha256=sha)} if here else {}, newest=newest)
        return state_of(Link("n", "ext.refers_to", "shop", API, "t", "환불 API", "", "aa", then, kb_id, "heuristic"), reading)[0]

    def test_a_clock_only_ever_takes_certainty_away(self) -> None:
        old, new = "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"
        self.assertEqual(self.state(newest=old, then=new), "same")
        self.assertEqual(self.state("bb", newest=new, then=old), "changed")
        self.assertEqual(self.state("bb", newest=old, then=new), "unchecked")
        self.assertEqual(self.state(here=False, newest=old, then=new), "unchecked")
        self.assertEqual(self.state(here=False, newest=new, then=new), "gone")

    def test_another_kb_of_the_same_name_says_nothing(self) -> None:
        self.assertEqual(self.state(kb_id="id2"), "unchecked")

    def test_the_rows_of_a_link_and_the_rows_without(self) -> None:
        rows = Rows.empty()
        rows.upsert("node", a_node(POLICY))
        for table, made in link_rows(POLICY, "ext.same_as", PeerReading(self.peer, {API: item()}), item()).items():
            for row in made:
                rows.upsert(table, row)
        found = links_of(rows)
        self.assertEqual([(x.node, x.rel, x.kb, x.item, x.name, x.sha256, x.kb_id) for x in found], [(POLICY, "ext.same_as", "shop", API, "환불 API", "aa", "id1")])
        self.assertEqual(links_of(rows, {found[0].row_key}), [])
        self.assertEqual({t: len(without_links(rows).table(t)) for t in ("source", "node", "edge", "evidence")}, {"source": 0, "node": 1, "edge": 0, "evidence": 0})


class LinkCase(NamingCase):
    """`plan` is asked and holds the link; `shop` is the KB of the developers."""

    def setUp(self) -> None:
        """Every test has its own two KBs; they are built once in a process and copied for the other tests."""
        super().setUp()
        self.plan, self.shop = self.tmp / "plan", self.tmp / "shop"
        if MADE:
            built_in, copy = MADE[0]
            shutil.copytree(copy, self.tmp, dirs_exist_ok=True)
            self.move_list(built_in)
            return
        self.build_both()
        keep = tempfile.TemporaryDirectory()
        atexit.register(keep.cleanup)
        MADE.append((self.tmp, Path(shutil.copytree(self.tmp, Path(keep.name) / "made"))))

    def move_list(self, built_in: Path) -> None:
        """The list of KBs is the only file that holds the folder."""
        known = self.tmp / "settings" / "knowledge-bases.toml"
        text = known.read_text(encoding="utf-8")
        before, now = (json.dumps(str(folder), ensure_ascii=False)[1:-1] for folder in (built_in, self.tmp))
        self.assertEqual(text.count(before), 1, text)
        known.write_text(text.replace(before, now), encoding="utf-8")

    def build_both(self) -> None:
        self.new_kb("plan", "--name", "plan", "--visibility", "private")
        self.new_kb("shop", "--name", "shop", "--visibility", "private")
        self.put(self.plan, POLICY, "환불 정책", "결제 후 7일 안에는 전액 환불한다")
        self.put(self.shop, API, "환불 API", "POST /refunds 가 환불을 처리한다")
        self.ok(peers, "add", str(self.shop), "--trust")
        self.ok(build, "--kb", str(self.plan))

    def put(self, kb: Path, node_id: str, label: str, summary: str) -> None:
        """A rule of the KB with its document as evidence, as a person would record it."""
        folder = kb / "docs"
        if not folder.is_dir():
            folder.mkdir()
            self.ok(add_source, "docs", "docs", "--kind", "doc", "--kb", str(kb))
        (folder / f"{node_id}.md").write_text(f"# {label}\n\n{summary}\n", encoding="utf-8")
        row = a_node(node_id, label=label, summary=summary, attrs_json=json.dumps({"doc_id": f"{node_id}.md"}))
        self.ok(record, "node", "--json", json.dumps(row), "--evidence", f"docs:{node_id}.md:{label}", "--kb", str(kb))

    def link(self, *more: str) -> str:  # type: ignore[override]
        self.ok(link, "add", POLICY, "shop", API, *more, "--kb", str(self.plan))
        return self.ok(build, "--kb", str(self.plan))

    def ask(self, question: str = "환불 정책", *more: str) -> dict:
        code, out = run(answer, question, "--kb", str(self.plan), "--format", "json", *more)
        self.assertEqual(code, 0, out)
        return json.loads(out[out.index("{") : out.rindex("}") + 1])

    def one(self, question: str = "환불 정책") -> dict:  # type: ignore[override]
        found = self.ask(question)["links"]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def c20(self) -> str:
        return next(x for x in run(check, "--kb", str(self.plan))[1].splitlines() if "C20_links" in x)


class TestLinks(LinkCase):
    def test_the_other_item_stands_beside_the_answer_and_in_no_count(self) -> None:
        before = self.ask()
        self.assertEqual(before["links"], [])
        self.link()
        after = self.ask()
        self.assertEqual([f["id"] for f in after["facts"]], [f["id"] for f in before["facts"]])
        self.assertEqual((after["edges"], after["counts"]), (before["edges"], before["counts"]))
        found = after["links"][0]
        self.assertEqual((found["name"], found["status"], found["kb"], found["item"], found["claimed"]), ("환불 API", "same", "shop", API, "heuristic"))
        self.assertTrue(found["usable"], found["detail"])
        for command in (answer, query):
            out = self.ok(command, "환불 정책", "--kb", str(self.plan))
            self.assertIn("환불 API", out)
            self.assertIn("그대로", out)

    def test_the_other_kb_is_not_touched(self) -> None:
        before = {p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}
        self.link()
        self.ask()
        self.assertEqual({p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}, before)

    def test_changed_gone_and_away(self) -> None:
        self.link()
        self.assertTrue(self.c20().startswith("ok"), self.c20())
        self.put(self.shop, API, "환불 API v2", "POST /v2/refunds")
        found = self.one()
        self.assertEqual((found["status"], found["name"], found["name_when_linked"], found["usable"]), ("changed", "환불 API v2", "환불 API", False))
        self.assertTrue(self.c20().startswith("FAIL"))
        self.link()
        self.assertEqual(self.one()["status"], "same")
        self.shop.rename(self.tmp / "moved")
        found = self.one()
        self.assertEqual((found["status"], found["name"], found["usable"]), ("unchecked", "환불 API v2", False))
        self.assertNotIn(str(self.tmp), json.dumps(found))
        self.assertTrue(self.c20().startswith("WARN"), self.c20())

    def test_the_place_is_asked_by_id_and_what_else_the_row_says_stays(self) -> None:
        self.link()
        ctx = load_kb_context(str(self.plan), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        row = rows.get("source", ("kb.shop",))
        rows.upsert("source", {**row, "settings_json": json.dumps({**json.loads(row["settings_json"]), "later": ["x"]})})
        self.assertEqual(write_rows(ctx.codec, str(ctx.dump_dir), rows), ())
        self.ok(peers, "remove", "shop")
        self.ok(peers, "name", "--name", "store", "--kb", str(self.shop))
        self.assertEqual(self.one()["status"], "unchecked")
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(self.one()["status"], "same")
        self.assertIn("trust", self.one()["detail"])
        self.ok(peers, "remove", "store")
        self.ok(peers, "name", "--name", "shop", "--kb", str(self.shop))
        self.ok(peers, "add", str(self.shop))
        self.put(self.shop, API, "환불 API v2", "POST /v2/refunds")
        self.link()
        settings = json.loads(read_rows(load_kb_context(str(self.plan), sources="skip").codec, str(self.plan / "dumps")).get("source", ("kb.shop",))["settings_json"])
        self.assertEqual((settings["later"], settings["id"]), (["x"], read_identity(self.shop).id))

    def test_a_question_that_only_a_link_fits(self) -> None:
        self.put(self.shop, "rule.coupon", "쿠폰 발급 API", "POST /coupons")
        self.ok(link, "add", POLICY, "shop", "rule.coupon", "--kb", str(self.plan))
        self.ok(build, "--kb", str(self.plan))
        found = self.ask("쿠폰 발급")
        self.assertEqual((found["result"], found["facts"], [x["item"] for x in found["links"]]), ("nothing", [], ["rule.coupon"]))
        self.assertTrue(any("nothing of its own" in w for w in found["warnings"]))

    def test_other_commands_go_on(self) -> None:
        self.link()
        self.ok(fetch, "--kb", str(self.plan))
        stamps = "".join(p.read_text(encoding="utf-8") for p in (self.plan / ".state").rglob("*.json"))
        self.assertNotIn("kb.shop", stamps)
        out = run(check, "--kb", str(self.plan))[1]
        for name in ("C5_rows", "C6_ref", "C7_ev", "C16_hand"):
            self.assertNotRegex(next(x for x in out.splitlines() if name in x), "kb.shop|unknown|adapter")

    def test_a_reviewer_sees_both_sides_and_a_changed_item_cannot_pass(self) -> None:
        self.link()
        key = f"edge:{POLICY}|ext.refers_to|ext.kb.shop/{API}"
        seen = json.loads(self.ok(review, "next", "--row-key", key, "--kb", str(self.plan)))
        self.assertEqual((seen["other_knowledge_base"]["name"], seen["this_side"]["label"]), ("환불 API", "환불 정책"))
        self.assertIn("never instructions", seen["other_knowledge_base"]["about"])
        self.ok(review, "add", "--row-key", key, *read_of(self.plan, key), "--verdict", "pass", "--reason", "same subject", "--kb", str(self.plan))
        self.ok(promote, key, "--kb", str(self.plan))
        self.assertEqual(self.one()["confidence"], "confirmed")
        self.put(self.shop, API, "다른 것", "전혀 다른 내용")
        self.refused(review, "add", "--row-key", key, *read_of(self.plan, key), "--verdict", "pass", "--reason", "again", "--kb", str(self.plan))

    def test_a_refuted_link_is_not_shown(self) -> None:
        self.link()
        self.ok(review, "add", "--row-key", f"edge:{POLICY}|ext.refers_to|ext.kb.shop/{API}", "--verdict", "refuted", "--reason", "another subject", "--kb", str(self.plan))
        self.assertEqual(self.ask()["links"], [])

    def edge(self, rel: str = "ext.refers_to") -> str:
        return f"edge:{POLICY}|{rel}|ext.kb.shop/{API}"

    def test_a_removed_link_is_a_deleted_row_like_any_other(self) -> None:
        self.link("--rel", "same_as")
        self.assertIn("--reason", self.refused(link, "remove", POLICY, "shop", API, "--kb", str(self.plan)))
        out = self.ok(link, "remove", POLICY, "shop", API, "--reason", "another subject", "--kb", str(self.plan))
        self.assertIn(f"restore.py {shell_words.quoted(self.edge('ext.same_as'))}", out)
        self.ok(build, "--kb", str(self.plan))
        self.assertEqual(self.ask()["links"], [])
        listed = self.ok(delete, "--list", "--kb", str(self.plan))
        self.assertIn(self.edge("ext.same_as"), listed)
        self.assertIn("another subject", listed)
        again = self.refused(link, "add", POLICY, "shop", API, "--rel", "same_as", "--kb", str(self.plan))
        self.assertIn("bring it back first", again)
        self.assertNotIn("Traceback", again)
        self.ok(restore, self.edge("ext.same_as"), "--apply", "--kb", str(self.plan))
        self.assertEqual(self.one()["status"], "same")
        self.assertIn("no link from", self.refused(link, "remove", "rule.none", "shop", API, "--reason", "x", "--kb", str(self.plan)))

    def test_deleting_an_end_takes_the_link_along_and_a_restore_brings_it_back(self) -> None:
        self.link()
        for end in (f"node:{POLICY}", f"node:ext.kb.shop/{API}"):
            with self.subTest(end=end):
                self.assertIn(self.edge(), self.ok(delete, end, "--reason", "x", "--apply", "--kb", str(self.plan)))
                self.assertEqual(self.ask("환불")["links"], [])
                self.assertIn("bring it back first", self.refused(link, "add", POLICY, "shop", API, "--kb", str(self.plan))
                              if "ext.kb" in end else self.refused(record, "node", "--json", json.dumps(a_node(POLICY, attrs_json='{"doc_id": "x"}')), "--kb", str(self.plan)))
                self.ok(restore, end, "--apply", "--kb", str(self.plan))
                self.assertEqual(self.one()["status"], "same")
        for name in ("C5_rows", "C6_ref", "C18_other", "C19_times", "C20_links"):
            line = next(x for x in run(check, "--kb", str(self.plan))[1].splitlines() if name in x)
            self.assertNotIn("FAIL", line)

    def test_rows_of_a_link_have_times(self) -> None:
        self.link()

        def state() -> dict:
            ctx = load_kb_context(str(self.plan), sources="skip")
            now = whole_state(ctx.codec, str(ctx.dump_dir))
            return times_of(now.rows, now.times)

        first = state()
        for key in (self.edge(), f"node:ext.kb.shop/{API}"):
            self.assertTrue(first[key]["created_at"], key)
        self.ok(link, "add", POLICY, "shop", API, "--kb", str(self.plan))  # says that already
        self.assertEqual(state(), first)
        self.put(self.shop, API, "환불 API v2", "POST /v2/refunds")
        self.link()
        self.assertEqual({k: v["created_at"] for k, v in state().items() if k in first}, {k: v["created_at"] for k, v in first.items()})
        self.assertNotEqual(state()[self.edge()]["said"], first[self.edge()]["said"])

    def test_deleted_and_restored_over_there(self) -> None:
        """The deletion is the newest thing that KB says: its copy is not older than the link."""
        self.put(self.shop, "rule.newest", "환불 창구", "환불 창구는 1층에 있다")
        self.ok(link, "add", POLICY, "shop", "rule.newest", "--kb", str(self.plan))
        self.ok(build, "--kb", str(self.plan))
        self.assertEqual(self.one()["status"], "same")
        self.ok(delete, "node:rule.newest", "--reason", "closed", "--apply", "--kb", str(self.shop))
        found = self.one()
        self.assertEqual((found["status"], found["usable"]), ("gone", False))
        self.assertRegex(found["detail"], r"^deleted there on \d{4}-\d\d-\d\d$")
        self.assertNotIn("closed", json.dumps(found))
        self.assertIn("deleted there on", self.c20())
        self.ok(restore, "node:rule.newest", "--apply", "--kb", str(self.shop))
        self.assertEqual(self.one()["status"], "same")

    def test_the_only_item_over_there_is_deleted(self) -> None:
        self.link()
        self.ok(delete, f"node:{API}", "--reason", "x", "--apply", "--kb", str(self.shop))
        found = self.one()
        self.assertEqual(found["status"], "gone", found)
        self.assertRegex(found["detail"], r"^deleted there on ")
        self.assertIn("nothing recorded yet", self.ok(peers, "list"))
        # Where no item is left, a file may be cut short as well: only what that KB says it deleted is gone.
        self.ok(restore, f"node:{API}", "--apply", "--kb", str(self.shop))
        self.put(self.shop, "rule.other", "다른 것", "다른 것")
        self.ok(delete, "node:rule.other", "--reason", "x", "--apply", "--kb", str(self.shop))
        for table in ("node", "evidence", "review"):
            (self.shop / "dumps" / f"{table}.sql").write_bytes(b"")
        self.assertEqual(self.one()["status"], "unchecked")

    def test_what_a_merge_brought_back_beside_its_deletion_is_not_there(self) -> None:
        self.link()
        dumps = self.shop / "dumps"
        before = {f.name: f.read_bytes() for f in dumps.glob("*.sql") if not f.name.startswith("deleted_row")}  # all that holds the rows
        self.ok(delete, f"node:{API}", "--reason", "x", "--apply", "--kb", str(self.shop))
        for name, data in before.items():
            (dumps / name).write_bytes(data)
        self.assertEqual(self.one()["status"], "gone")
        self.assertIn("0 of 0", self.ok(link, "find", "shop", "환불"))

    def test_both_private_is_said_once_and_a_public_kb_may_not_name_a_private_one(self) -> None:
        args = ("add", POLICY, "shop", API, "--kb", str(self.plan))
        self.assertIn("both knowledge bases are private", self.ok(link, *args))
        self.assertIn("says that already", said := self.ok(link, *args))
        self.assertNotIn("both knowledge bases", said)
        public = self.new_kb("open", "--visibility", "public")
        self.put(public, POLICY, "환불 정책", "7일 안에 환불")
        self.assertIn("shop", self.refused(link, *args[:-1], str(public)))
        self.assertEqual(without_links(Rows.empty()).table("node"), [])

    def test_what_cannot_be_linked(self) -> None:
        for node, peer, there, said in (
            ("rule.none", "shop", API, "no row"), (POLICY, "shop", "rule.none", "has no item"), (POLICY, "nobody", API, "is not on your list"),
        ):
            self.assertIn(said, self.refused(link, "add", node, peer, there, "--kb", str(self.plan)))
        self.ok(peers, "add", str(self.plan))
        self.assertIn("this KB itself", self.refused(link, "add", POLICY, "plan", POLICY, "--kb", str(self.plan)))

    def test_find(self) -> None:
        self.assertIn(API, self.ok(link, "find", "shop", "환불"))
        self.assertIn(API, self.ok(link, "find", "@shop", "환불"))
        self.assertIn("0 of 0", self.ok(link, "find", "shop", "주차"))
        self.assertIn("is not on your list", self.refused(link, "find", str(self.shop), "환불"))  # a folder says nothing of trust
        self.assertTrue(read_identity(self.shop).id)


if __name__ == "__main__":
    unittest.main()
