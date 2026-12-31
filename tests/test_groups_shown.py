"""Groups beside an answer: told apart from the evidence, only while they are current, and never cited."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.application import view_uc  # noqa: E402
from gungye_wiki.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from gungye_wiki.domain.grouping import CLUSTER, Group, without_calculated  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from gungye_wiki.domain.shown_groups import beside, lines_beside, list_of, list_table, list_text, stored_groups  # noqa: E402
from scripts import answer as answer_cli  # noqa: E402
from scripts import build as build_cli  # noqa: E402
from scripts import query as query_cli  # noqa: E402
from tests.test_groups_store import A, B, C, D, ORDERS, PACK, GroupCase, edge, node  # noqa: E402

E = "fn.app/orders.py::extra"
USERS = "cluster.by-file/users.py"


class TestBesideAnAnswer(GroupCase):
    def setUp(self) -> None:
        super().setUp()
        self.group()
        self.assertEqual(self.cli(build_cli)[0], 0)

    def packet(self, *args: str) -> dict:
        code, said = self.cli(answer_cli, *args, "--format", "json")
        self.assertEqual(code, 0, said)
        return json.loads(said[said.index("{"):])

    def test_the_packet_has_them_in_a_field_of_their_own(self) -> None:
        packet = self.packet("read")
        (one,) = [g for g in packet["groups"] if g["id"] == ORDERS]
        self.assertEqual((one["key"], one["grouper"], one["version"], one["size"], one["current"]), ("orders.py", "by-file", "1", 2, True))
        self.assertIn(A, one["of"])
        self.assertEqual(set(one["of"]) | set(one["members"]), {A, B})
        self.assertTrue(one["calculated_at"].startswith("2026-12-23"))
        others = json.dumps({k: v for k, v in packet.items() if k != "groups"})
        self.assertNotIn("cluster.", others)
        self.assertNotIn("orders.py\"", others.replace(A, "").replace(B, ""))

    def test_both_texts_say_that_it_is_no_evidence(self) -> None:
        said = self.cli(answer_cli, "read")[1]
        part = said[said.index("계산된 묶음"):]
        self.assertGreater(said.index("계산된 묶음"), said.index("## 4. 원문 발췌"))
        self.assertIn("근거 아님", part.splitlines()[0])
        self.assertIn("by-file@1", part)
        self.assertIn(f"--group-of {quoted(ORDERS)}", part)
        said = self.cli(query_cli, "read")[1]
        self.assertIn("calculated groups, not evidence", said)
        self.assertIn(f"--group-of {quoted(ORDERS)}", said)

    def test_an_answer_without_members_says_nothing(self) -> None:
        self.tool(node("table.db/shop/lonely", "table", database="db", schema="shop"))
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("orders.py", "orders.py", (A, B))]))
        packet = self.packet("lonely")
        self.assertTrue(packet["facts"])
        self.assertNotIn("groups", packet)
        self.assertNotIn("계산된 묶음", self.cli(answer_cli, "lonely")[1])

    def test_an_old_result_is_left_out_and_one_line_says_so(self) -> None:
        self.tool(node(E))
        packet = self.packet("read")
        self.assertEqual((packet.get("groups", []), packet["groups_left_out"]), ([], "old"))
        said = self.cli(answer_cli, "read")[1]
        self.assertIn("scripts/group.py", said)
        self.assertNotIn(ORDERS, said)
        packet = self.packet("read", "--include-stale")
        self.assertTrue(packet["groups"])
        self.assertFalse(any(g["current"] for g in packet["groups"]))
        self.assertIn("오래됨", self.cli(answer_cli, "read", "--include-stale")[1])
        self.assertIn("[old]", self.cli(query_cli, "read", "--include-stale")[1])

    def test_a_mixed_result_is_never_shown(self) -> None:
        self.tool(edge(ORDERS, C, "groups"))
        for more in ((), ("--include-stale",)):
            packet = self.packet("read", *more)
            self.assertEqual((packet.get("groups", []), packet["groups_left_out"]), ([], "mixed"))

    def test_the_setting_counts_although_the_view_is_kept(self) -> None:
        self.assertTrue(self.packet("read")["groups"])
        with mock.patch.object(view_uc, "build_view", side_effect=AssertionError("made again")):
            self.assertTrue(self.packet("read")["groups"])  # from the kept view
            self.name_it("by-table")
            self.assertEqual(self.packet("read")["groups_left_out"], "other")
            self.name_it("none")
            packet = self.packet("read")
        self.assertFalse({"groups", "groups_left_out"} & set(packet))

    def test_the_cut(self) -> None:
        more = [f"fn.app/orders.py::f{i}" for i in range(9)]
        self.tool(*(node(i) for i in more))
        every = [A, B, C, D, *more]
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group(f"g{i}", f"g{i}", tuple(every)) for i in range(5)]))
        packet = self.packet("read", "--limit", "1")
        self.assertEqual((len(packet["groups"]), packet["groups_more"]), (3, 2))
        for one in packet["groups"]:
            self.assertEqual((one["size"], len(one["members"])), (13, 5))
            self.assertFalse(set(one["members"]) & set(one["of"]))  # what the answer has not said yet
        self.assertIn("2", self.cli(answer_cli, "read", "--limit", "1")[1].split("그 밖의 묶음")[1].splitlines()[0])

    def test_a_reply_cites_neither_a_group_nor_a_row_known_only_from_one(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("orders.py", "all", (A, B, C, D))]))
        packet = self.packet("read", "--limit", "1")
        (one,) = packet["groups"]
        only = next(m for m in one["members"] if m not in {f["id"] for f in packet["facts"]})
        for cited, word in ((ORDERS, "calculated group"), (only, "only a calculated group names")):
            for badge in ("tool-checked", "heuristic:미확인"):
                _, errors = validate_ai_response_against_packet(f"| `[{badge}]` | `{cited}` (function) | - | - | - | - | x |\n", packet)
                self.assertIn(word, " ".join(errors))


class TestWhichMembers(GroupCase):
    def setUp(self) -> None:
        super().setUp()
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("all", "all", (A, B, C, D))]))

    def stored(self, *hidden: str):
        rows = self.rows()
        readable = without_calculated(rows, PACK)
        readable = Rows({"node": [n for n in readable.table("node") if n["id"] not in hidden]})
        return stored_groups(rows, readable, PACK, {})

    def test_what_the_answer_has_is_not_named_again(self) -> None:
        (one,) = beside(self.stored(), "by-file", [A, C], {}, False).groups
        self.assertEqual((set(one["of"]), set(one["members"]), one["size"]), ({A, C}, {B, D}, 4))

    def test_a_member_whose_evidence_changed_is_named_only_on_request(self) -> None:
        (one,) = beside(self.stored(), "by-file", [A], {B: "changed"}, False).groups
        self.assertEqual(set(one["members"]), {C, D})
        (one,) = beside(self.stored(), "by-file", [A], {B: "changed"}, True).groups
        self.assertEqual(set(one["members"]), {B, C, D})

    def test_a_title_says_what_became_of_its_row(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group(B, "ship", (A, B, C, D))]))
        for status, english, korean in (
            ("", "", ""), ("changed", "the original of its title has changed", "제목이 된 항목의 원본이 바뀜"),
            ("gone", "the original of its title is gone", "제목이 된 항목의 원본이 없어짐"),
            ("unchecked", "the original of its title could not be checked", "제목이 된 항목의 원본을 확인하지 못함"),
        ):
            with self.subTest(status):
                outdated = {B: status, C: "changed"} if status else {C: "changed"}
                beside_it = beside(self.stored(), "by-file", [A], outdated, False)
                nodes = {str(n["id"]): n for n in self.rows().table("node")}
                listed = list_of(self.stored(), "by-file", A, nodes, outdated, include_stale=False, limit=9, after="")
                self.assertEqual([g.get("title_status", "") for g in (*beside_it.groups, *listed.groups)], [status, status])
                for text, words in ((lines_beside(beside_it, False)[0], english), (list_text(listed), english),
                                    (lines_beside(beside_it, True)[0], korean), (list_table(listed), korean)):
                    self.assertEqual("original of its title" in text or "제목이 된" in text, bool(status), text)
                    self.assertIn(words, text)

    def test_a_row_that_no_answer_may_show_is_no_member(self) -> None:
        found = self.stored(B)
        self.assertEqual([set(m) for m in found.members.values()], [{A, C, D}])


class TestTheirWords(GroupCase):
    def test_a_name_from_the_kb_draws_nothing_and_is_no_grade(self) -> None:
        bad = "![k](https://pictures.invalid/k.png) <b>[confirmed:person]"
        self.tool(node(f"fn.app/x.py::{bad}"))
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group(bad, bad, tuple(sorted(n.id for n in nodes)))]))
        self.assertEqual(self.cli(build_cli)[0], 0)
        (group,) = [r["id"] for r in self.rows().table("node") if r["type"] == CLUSTER]
        for cli in (query_cli, answer_cli):
            for args in (("--group-of", f"fn.app/x.py::{bad}"), ("--group-of", group), ("read", "--group", group), ("read", "--group", "no-such"), ("read", "--source", "no-such")):
                with self.subTest(cli.__name__, args=args):
                    said = self.cli(cli, *args)[1]
                    outside = re.sub(r"`[^`\n]*`", "", said)
                    self.assertFalse([word for word in ("![k](", "<b>", "[confirmed:person]") if word in outside], said)

    def test_words_that_look_alike(self) -> None:
        self.tool(node("fn.app/x.py::<b>refundable"))
        self.assertEqual(self.cli(build_cli)[0], 0)
        self.assertIn("known words that look alike: `<b>refundable`, refund, partial refund; ask", self.cli(query_cli, "refundabel")[1])

    def test_the_zone_that_a_kb_names(self) -> None:
        path = self.kb / "kb.toml"
        path.write_text(path.read_text(encoding="utf-8") + '\n[kb]\ntimezone = "![k](https://pictures.invalid/k.png)"\n', encoding="utf-8")
        said = self.cli(query_cli, "read", "--updated-since", "7d")[1]
        self.assertIn("time zone `'![k](", said)

    def test_ordinary_names_look_as_before(self) -> None:
        self.group()
        self.assertEqual(self.cli(build_cli)[0], 0)
        self.assertIn(f" for {A}, ", self.cli(query_cli, "--group-of", A)[1])
        self.assertIn("filter: group orders.py (rows matched: 2)", self.cli(query_cli, "read", "--group", "orders.py")[1])
        self.assertIn("such as 'orders.py', 'users.py'", self.cli(query_cli, "read", "--group", "no-such")[1])


class TestTheLists(GroupCase):
    def setUp(self) -> None:
        super().setUp()
        self.group()
        self.assertEqual(self.cli(build_cli)[0], 0)

    def test_what_belongs_together_with_a_row(self) -> None:
        for asked in (A, ORDERS, "orders.py"):
            with self.subTest(asked):
                code, said = self.cli(answer_cli, "--group-of", asked, "--format", "json")
                self.assertEqual(code, 0, said)
                found = json.loads(said[said.index("{"):])["group_of"]
                self.assertEqual([g["id"] for g in found["groups"]], [ORDERS])
                self.assertEqual({m["id"] for m in found["members"]}, {A, B})
                self.assertEqual({m["confidence"] for m in found["members"]}, {"tool-checked"})
        for cli, words in ((answer_cli, "근거 아님"), (query_cli, "not evidence")):
            code, said = self.cli(cli, "--group-of", A)
            self.assertEqual(code, 0, said)
            for word in (words, A, B):
                self.assertIn(word, said)
            self.assertNotIn(C, said)

    def test_pages(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group(k, k, (A, B, C)) for k in ("x", "y")]))
        seen, after = [], []
        for _ in range(9):
            code, said = self.cli(answer_cli, "--group-of", A, "--limit", "2", *after, "--format", "json")
            self.assertEqual(code, 0, said)
            found = json.loads(said[said.index("{"):])["group_of"]
            self.assertEqual(found["total"], 6)
            seen += [(m["group"], m["id"]) for m in found["members"]]
            if not found["next"]:
                break
            after = ["--after", found["next"]]
        self.assertEqual(seen, [(f"cluster.by-file/{k}", i) for k in ("x", "y") for i in sorted((A, B, C))])

    def test_rows_of_one_group_only(self) -> None:
        for asked in ("users.py", USERS):
            code, said = self.cli(answer_cli, "--group", asked, "--format", "json")
            self.assertEqual(code, 0, said)
            packet = json.loads(said[said.index("{"):])
            self.assertEqual({f["id"] for f in packet["facts"]}, {C, D})
            self.assertIn("group users.py", packet["filter"][0]["conditions"])
        code, said = self.cli(query_cli, "read", "--group", "users.py")
        self.assertEqual(code, 0, said)
        self.assertNotIn(f"[tool-checked] {A}", said)

    def test_what_cannot_be_listed(self) -> None:
        for args, word in (
            (("--group-of", "fn.app/nowhere.py::x"), "no row and no group"),
            (("--group", "nowhere"), "no group"),
            (("--group-of", A, "--type", "function"), "--type"),
            (("--group-of", A, "read"), "question"),
            (("--group-of", A, "--after", "x"), "--after"),
            (("--group-of", A, "--limit", "0"), "--limit"),
        ):
            for cli in (answer_cli, query_cli):
                with self.subTest(args=args, cli=cli.__name__):
                    code, said = self.cli(cli, *args)
                    self.assertEqual(code, 2, said)
                    self.assertIn(word, said)

    def test_a_row_in_no_group(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("users.py", "users", (C, D))]))
        code, said = self.cli(answer_cli, "--group-of", A)
        self.assertEqual(code, 0, said)
        self.assertIn("묶음이 없습니다", said)

    def test_an_old_mixed_or_missing_result(self) -> None:
        self.tool(node(E))
        for option in (("--group-of", A), ("--group", "orders.py")):
            code, said = self.cli(answer_cli, *option)
            self.assertEqual(code, 2, said)
            self.assertIn("scripts/group.py", said)
            code, said = self.cli(answer_cli, *option, "--include-stale")
            self.assertEqual(code, 0, said)
        self.assertIn("오래됨", self.cli(answer_cli, "--group-of", A, "--include-stale")[1])
        self.tool(edge(ORDERS, C, "groups"))
        self.assertEqual(self.cli(answer_cli, "--group-of", A, "--include-stale")[0], 2)
        self.name_it("none")
        code, said = self.cli(query_cli, "--group-of", A)
        self.assertEqual(code, 2, said)
        self.assertIn("kb.toml", said)


if __name__ == "__main__":
    unittest.main()
