"""`link.py scan`: a link only by an equal key of an outside system. Every other case is a gap or nothing."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from kagkit.adapters.peers import read_identity
from kagkit.domain.link_scan import Keyed, key_of, matched
from kagkit.domain.model import TABLE_ORDER, Rows
from scripts import answer, build, check, delete, init, link, peers, promote, record, restore, review
from scripts._wiring import load_kb_context
from tests.test_peers import PeersCase, a_node, run

SITE = "https://jira.example.org/browse/"
WIKI = "https://wiki.example.org"


def words(rows: Rows) -> str:
    return json.dumps({t: rows.table(t) for t in TABLE_ORDER}, ensure_ascii=False, sort_keys=True)


class TestKeys(unittest.TestCase):
    def key(self, kind: str, **attrs: object) -> tuple | None:
        found = key_of("x", kind, json.dumps(attrs))
        return found and (found.value, found.site, found.sure)

    def test_a_ticket(self) -> None:
        for url, key, wanted in (
            (SITE + "PAY-12", "PAY-12", ("PAY-12", "jira.example.org", True)),
            ("HTTP://Jira.Example.org:80/browse/pay-12?focused=1#c", " pay-12 ", ("PAY-12", "jira.example.org", True)),
            ("https://me:pw" + "@tools.example.org:8443/jira/browse/PAY-12", "PAY-12", ("PAY-12", "tools.example.org:8443/jira", True)),
            (SITE + "PAY-13", "PAY-12", ("PAY-12", "", False)),  # its address is of another one
            ("", "PAY-12", ("PAY-12", "", False)),
            ("https://jira.example.org/issues/PAY-12", "PAY-12", ("PAY-12", "", False)),
            ("https://[", "PAY-12", ("PAY-12", "", False)),
            (SITE + "PAY-12", "", None),
            (SITE, "see the board", None),
        ):
            with self.subTest(url=url, key=key):
                self.assertEqual(self.key("ticket", ticket_key=key, origin_url=url), wanted)
        self.assertIsNone(self.key("requirement", ticket_key="PAY-12", origin_url=SITE + "PAY-12"))  # it is no ticket
        for attrs in ({}, {"ticket_key": 12}, {"ticket_key": None}, {"ticket_key": ["PAY-12"]}):
            self.assertIsNone(self.key("ticket", **attrs))
        for text in ("", "[", "[]", "null", "3"):
            self.assertIsNone(key_of("x", "ticket", text))

    def test_a_page(self) -> None:
        for url, page, wanted in (
            (WIKI + "/wiki/spaces/PAY/pages/123/Refunds", "123", ("123", "wiki.example.org/wiki", True)),
            (WIKI + "/wiki/pages/viewpage.action?pageId=123", "123", ("123", "wiki.example.org/wiki", True)),
            (WIKI + "/display/PAY/Refunds", "123", ("123", "wiki.example.org", True)),
            (WIKI + "/pages/viewpage.action?pageId=124", "123", ("123", "", False)),
            (WIKI + "/pages/viewpage.action?pageId=123", "", ("123", "wiki.example.org", False)),  # only its address says it
            (WIKI + "/display/PAY/Refunds", "", None),
            ("", "123", ("123", "", False)),
            (WIKI + "/somewhere", "123", ("123", "", False)),
            (WIKI + "/display/PAY/Refunds", "Refunds", None),
        ):
            with self.subTest(url=url, page=page):
                self.assertEqual(self.key("page", page_id=page, origin_url=url), wanted)

    def test_a_frame(self) -> None:
        for file, node, wanted in (
            ("AbC", "12:34", "AbC/12:34"), ("AbC", "12-34", "AbC/12:34"), ("AbC", "AbC/12:34", "AbC/12:34"), ("AbC", "12%3A34", "AbC/12:34"),
            ("AbC", "I1:2;3:4", "AbC/I1:2;3:4"), ("abc", "12:34", "abc/12:34"),
            ("AbC", "XyZ/12:34", None), ("AbC", "", None), ("", "12:34", None), ("", "AbC/12:34", None),
        ):
            with self.subTest(file=file, node=node):
                found = self.key("screen", file_key=file, node_id=node)
                self.assertEqual(found and found[0], wanted)
        self.assertEqual(self.key("component", file_key="AbC", node_id="1:2"), self.key("screen", file_key="AbC", node_id="1:2"))


class TestMatching(unittest.TestCase):
    def pairs(self, mine: list[tuple], theirs: list[tuple]) -> tuple[list[tuple[str, str]], list[str]]:
        found = matched([Keyed(i, "ticket", *rest) for i, *rest in mine], [Keyed(i, "ticket", *rest) for i, *rest in theirs])
        return [(m.id, t.id) for m, t in found.pairs], [gap.why for gap in found.gaps]

    def test_one_on_each_side_is_a_link(self) -> None:
        self.assertEqual(self.pairs([("a", "P-1", "s", True), ("b", "P-2", "s", True)], [("x", "P-1", "s", True), ("y", "P-3", "s", True)]), ([("a", "x")], []))

    def test_everything_else_is_a_gap(self) -> None:
        one, two = ("a", "P-1", "s", True), ("x", "P-1", "s", True)
        for mine, theirs, why in (
            ([one], [two, ("y", "P-1", "s", True)], "several"), ([one, ("b", "P-1", "s", True)], [two], "several"),
            ([one], [two, ("y", "P-1", "", False)], "site"), ([one], [("x", "P-1", "", False)], "site"), ([("a", "P-1", "", False)], [("x", "P-1", "", False)], "site"),
            ([one], [("x", "P-1", "s", False)], "address"),
            ([one], [("x", "P-1", "other", True)], "sites"),
        ):
            with self.subTest(why=why, theirs=theirs):
                self.assertEqual(self.pairs(mine, theirs), ([], [why]))

    def test_the_same_key_elsewhere_does_not_disturb_an_equal_one(self) -> None:
        self.assertEqual(self.pairs([("a", "P-1", "s", True)], [("x", "P-1", "s", True), ("y", "P-1", "other", True)]), ([("a", "x")], []))

    def test_two_sites_are_one_question_however_many_keys(self) -> None:
        mine = [(f"a{n}", f"P-{n}", "one", True) for n in range(300)]
        theirs = [(f"x{n}", f"P-{n}", "two", True) for n in range(300)]
        found = matched([Keyed(i, "ticket", *r) for i, *r in mine], [Keyed(i, "ticket", *r) for i, *r in theirs])
        self.assertEqual((len(found.pairs), len(found.gaps), found.gaps[0].keys), (0, 1, 300))


class ScanCase(PeersCase):
    """`plan` is written to; `dev` is the other one. Both keep tickets."""

    def setUp(self) -> None:
        super().setUp()
        self.plan = self.new_kb("plan", "--name", "plan", "--visibility", "private")
        self.dev = self.new_kb("dev", "--name", "dev", "--visibility", "private")
        self.ok(peers, "add", str(self.dev), "--trust")

    def new_kb(self, folder: str, *args: str) -> Path:
        kb = self.tmp / folder
        self.ok(init, "--pack", "packs/jira-tickets", "--kb", str(kb), "--codec", "sqldump-3", *args)
        return kb

    def ticket(self, kb: Path, name: str, key: str, site: str = SITE, label: str = "환불 기능", **more: str) -> None:
        attrs = {"unit_id": name, "ticket_key": key, "origin_url": site + key if site else ""}
        row = a_node(f"ticket.{name}", **{"type": "ticket", "label": label, "attrs_json": json.dumps(attrs), **more})
        self.ok(record, "node", "--json", json.dumps(row), "--kb", str(kb))

    def rows(self, kb: Path | None = None) -> Rows:
        ctx = load_kb_context(str(kb or self.plan), sources="skip")
        return ctx.codec.read(str(ctx.dump_dir))

    def links(self) -> dict[tuple[str, str], tuple[str, str]]:
        return {(e["src"], e["dst"].removeprefix("ext.kb.dev/")): (e["origin"], e["confidence"]) for e in self.rows().table("edge") if e["rel"].startswith("ext.")}

    def scan(self, *more: str, code: int = 0) -> str:
        got, out = run(link, "scan", "dev", *more, "--kb", str(self.plan))
        self.assertEqual(got, code, out)
        return out

    def apply(self) -> str:
        out = self.scan("--apply")
        self.ok(build, "--kb", str(self.plan))
        return out

    def one(self) -> dict:
        _, out = run(answer, "환불 기능", "--kb", str(self.plan), "--format", "json")
        found = json.loads(out[out.index("{") : out.rindex("}") + 1])["links"]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def c20(self) -> str:
        return next(x for x in run(check, "--kb", str(self.plan))[1].splitlines() if "C20_links" in x)

    def files(self, kb: Path) -> dict[str, bytes]:
        return {p.relative_to(kb).as_posix(): p.read_bytes() for p in sorted(kb.rglob("*")) if p.is_file()}

    EDGE = "edge:ticket.a|ext.same_as|ext.kb.dev/ticket.x"
    PAIR = {("ticket.a", "ticket.x"): ("extract", "heuristic")}


class TestScan(ScanCase):
    def test_a_preview_writes_nothing_and_apply_writes_the_link(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.ticket(self.dev, "y", "PAY-13")
        mine, theirs = self.files(self.plan), self.files(self.dev)
        said = self.scan()
        self.assertIn("would link ticket.a", said)
        self.assertIn("PAY-12", said)
        self.assertEqual(self.files(self.plan), mine)
        self.assertIn("review.py", self.apply())
        self.assertEqual(self.links(), self.PAIR)
        stored = words(self.rows())
        self.assertIn("0 to link", self.scan())
        self.apply()
        self.assertEqual(words(self.rows()), stored)
        self.assertEqual(self.files(self.dev), theirs)

    def test_it_counts_only_after_a_review(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.apply()
        found = self.one()
        self.assertEqual((found["status"], found["usable"], found["waits_for_review"]), ("same", False, True))
        self.assertIn("검토 전", self.ok(answer, "환불 기능", "--kb", str(self.plan)))
        self.ticket(self.dev, "x", "PAY-12", label="환불 기능 v2")
        self.assertTrue(self.c20().startswith("WARN"), self.c20())  # nobody has claimed it yet, so nothing is lost
        self.assertIn("would update ticket.a", self.scan())
        self.apply()
        self.assertEqual(self.one()["status"], "same")
        self.ok(review, "add", "--row-key", self.EDGE, "--verdict", "pass", "--reason", "same key", "--kb", str(self.plan))
        self.ok(promote, self.EDGE, "--kb", str(self.plan))
        self.ok(build, "--kb", str(self.plan))
        self.assertFalse(self.one()["waits_for_review"])
        self.ticket(self.dev, "x", "PAY-12", label="환불 기능 v3")
        before = words(self.rows())
        self.apply()  # what was reviewed is for a person now
        self.assertEqual(words(self.rows()), before)
        self.assertTrue(self.c20().startswith("FAIL"), self.c20())

    def test_a_key_with_two_holders_stays_a_gap(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.ticket(self.dev, "y", "PAY-12")
        before = words(self.rows())
        said = self.apply()
        for part in ("gap", "PAY-12", "ticket.a", "ticket.x", "ticket.y"):
            self.assertIn(part, said)
        self.assertEqual(words(self.rows()), before)  # a gap is no row
        self.assertIn("1 gap", self.ok(link, "list", "--kb", str(self.plan)))
        self.ok(delete, "node:ticket.y", "--reason", "twice", "--apply", "--kb", str(self.dev))
        self.apply()
        self.assertEqual(self.links(), self.PAIR)
        self.ok(restore, "node:ticket.y", "--apply", "--kb", str(self.dev))
        self.assertIn("would remove ticket.a", self.scan())
        self.assertIn("gap", self.apply())
        self.assertEqual(self.links(), {})
        self.assertNotIn("ext.", words(self.rows()))  # nothing of it is left
        self.ok(link, "add", "ticket.a", "dev", "ticket.y", "--rel", "same_as", "--kb", str(self.plan))
        self.assertIn("0 gap", self.apply())  # a person has answered

    def none(self, *args: str, code: int = 0) -> str:
        got, out = run(link, "none", "dev", *args, "--kb", str(self.plan))
        self.assertEqual(got, code, out)
        return out

    def test_none_is_not_asked_again_until_there_is_a_new_holder(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.apply()  # one holder: a link of the scan
        self.ticket(self.dev, "y", "PAY-12")
        self.none("PAY-13", "--reason", "no such gap", code=1)
        said = self.none("pay-12", "--reason", "both are copies of an old board")
        self.assertIn("2 pair(s)", said)
        self.assertEqual(self.links(), {})  # also the one that the scan had found
        self.assertIn("0 gap", self.apply())
        self.assertNotIn("gap(s)", self.ok(link, "list", "--kb", str(self.plan)))
        self.ok(delete, "node:ticket.y", "--reason", "twice", "--apply", "--kb", str(self.dev))
        self.apply()
        self.assertEqual(self.links(), {})  # one holder is left, and a person said that it is not the same
        self.ticket(self.dev, "z", "PAY-12")
        self.assertIn("ticket.z", self.scan())  # nobody has said anything of this one
        self.ok(restore, self.EDGE, "--apply", "--kb", str(self.plan))
        self.assertEqual(self.links(), {("ticket.a", "ticket.x"): ("agent", "heuristic")})  # a person's word now
        self.assertNotIn("FAIL C", "".join(x for x in run(check, "--kb", str(self.plan))[1].splitlines(True) if "C20" in x or "C2_" in x))

    def test_two_systems_are_answered_once_for_all_keys(self) -> None:
        for name, key in (("a", "PAY-1"), ("b", "PAY-2")):
            self.ticket(self.plan, name, key)
            self.ticket(self.dev, name, key, site="https://other.example.org/browse/")
        self.assertIn("1 gap", self.scan())
        before = self.rows()
        self.none("PAY-1", "--reason", "two companies")
        after = self.rows()
        self.assertEqual([after.table(t) for t in TABLE_ORDER if t != "source"], [before.table(t) for t in TABLE_ORDER if t != "source"])
        for name in ("c", "a"):  # a new key at the same two sites
            self.ticket(self.plan, name, "PAY-3")
            self.ticket(self.dev, name, "PAY-3", site="https://other.example.org/browse/")
        self.assertIn("0 gap", self.apply())
        self.ticket(self.dev, "d", "PAY-2", site="https://third.example.org/browse/")
        self.assertIn("third.example.org", self.scan())  # another site is another question
        self.ok(delete, "node:ticket.d", "--reason", "x", "--apply", "--kb", str(self.dev))
        self.ticket(self.plan, "m", "PAY-9")  # a link that comes and goes takes the answer not along
        self.ticket(self.dev, "m", "PAY-9")
        self.apply()
        self.ticket(self.dev, "m", "PAY-8")
        self.apply()
        self.assertEqual(self.links(), {})
        self.assertIn("0 gap", self.scan())
        self.none("PAY-2", "--ask-again")
        self.assertIn("1 gap", self.scan())
        self.none("PAY-2", "--ask-again", code=1)

    def test_none_leaves_what_a_person_said(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        for name in "xy":
            self.ticket(self.dev, name, "PAY-12")
        self.ok(link, "add", "ticket.a", "dev", "ticket.x", "--kb", str(self.plan))  # refers to
        self.none("PAY-12", "--reason", "no")
        self.assertEqual(self.links(), {("ticket.a", "ticket.x"): ("agent", "heuristic")})
        self.assertIn("0 gap", self.scan())

    def test_none_writes_nothing_where_no_word_may_be_said(self) -> None:
        self.ticket(self.dev, "x", "PAY-12")
        self.ticket(self.dev, "y", "PAY-12")
        kb = self.new_kb("open")
        self.ticket(kb, "a", "PAY-12")
        before = self.files(kb)
        code, said = run(link, "none", "dev", "PAY-12", "--reason", "no", "--kb", str(kb))
        self.assertEqual((code, "ticket.x" in said, self.files(kb)), (1, False, before), said)

    def test_what_looks_equal_and_is_not(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12", site="https://other.example.org/browse/")
        self.ticket(self.plan, "empty", "", site="")
        self.ticket(self.dev, "empty", "", site="")
        self.ok(record, "node", "--json", json.dumps(a_node("req.r", type="requirement", label="PAY-12", summary="see PAY-12")), "--kb", str(self.dev))
        said = self.apply()
        self.assertEqual(self.links(), {})
        self.assertIn("other.example.org", said)
        self.assertNotIn("req.r", said)
        self.assertNotIn("ticket.empty", said)

    def test_what_a_person_decided_stays(self) -> None:
        for name, key in (("a", "PAY-1"), ("b", "PAY-2"), ("c", "PAY-3"), ("d", "PAY-4")):
            self.ticket(self.plan, name, key)
            self.ticket(self.dev, name, key)
        add = ("--kb", str(self.plan))
        self.ok(link, "add", "ticket.a", "dev", "ticket.a", *add)  # a person said: refers to
        self.ok(link, "add", "ticket.b", "dev", "ticket.b", "--rel", "same_as", *add)
        self.ok(link, "remove", "ticket.b", "dev", "ticket.b", "--reason", "no", *add)
        self.apply()
        self.assertEqual(self.links(), {
            ("ticket.a", "ticket.a"): ("agent", "heuristic"), ("ticket.c", "ticket.c"): ("extract", "heuristic"), ("ticket.d", "ticket.d"): ("extract", "heuristic")})
        self.ok(review, "add", "--row-key", "edge:ticket.c|ext.same_as|ext.kb.dev/ticket.c", "--verdict", "refuted", "--reason", "no", *add)
        self.ok(link, "add", "ticket.d", "dev", "ticket.d", "--rel", "same_as", *add)  # a person takes it over
        self.assertEqual(self.links()[("ticket.d", "ticket.d")], ("agent", "heuristic"))
        for name in "abcd":
            self.ticket(self.dev, name, "PAY-9")  # no key is equal any more
        before = words(self.rows())
        self.apply()
        self.assertEqual(words(self.rows()), before)

    def test_a_key_that_is_gone_takes_its_link_along(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.apply()
        self.ticket(self.plan, "a", "PAY-14")
        self.apply()
        self.assertEqual(self.links(), {})
        self.ticket(self.plan, "a", "PAY-12")
        self.apply()  # it was the scan's own, so it may come back
        self.assertEqual(self.links(), self.PAIR)

    def test_one_that_cannot_be_read_changes_nothing(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.apply()
        before, node = self.files(self.plan), self.dev / "dumps" / "node.sql"
        held = node.read_bytes()
        for broken in (b"", b"<<<<<<< HEAD\n", None):
            node.unlink() if broken is None else node.write_bytes(broken)
            self.scan("--apply", code=1)
            self.assertEqual(self.files(self.plan), before)
            node.write_bytes(held)
        self.ok(peers, "remove", "dev")
        self.assertNotEqual(run(link, "scan", "dev", "--apply", "--kb", str(self.plan))[0], 0)
        self.assertEqual(self.files(self.plan), before)

    def test_an_open_kb_says_and_writes_nothing_of_a_private_one(self) -> None:
        self.ticket(self.dev, "x", "PAY-12", label="hidden name")
        for visibility in (("--visibility", "public"), ()):
            kb = self.new_kb(f"open{len(visibility)}", *visibility)
            self.ticket(kb, "a", "PAY-12")
            before = self.files(kb)
            for more in ((), ("--apply",)):
                code, said = run(link, "scan", "dev", *more, "--kb", str(kb))
                self.assertEqual(code, 1, said)
                self.assertNotIn("hidden name", said)
                self.assertNotIn("ticket.x", said)
            self.assertEqual(self.files(kb), before)

    def test_many_gaps_are_counted_and_not_all_shown(self) -> None:
        for n in range(1, 26):
            self.ticket(self.plan, f"a{n}", f"PAY-{n}")
        dev = load_kb_context(str(self.dev), sources="skip")
        rows = dev.codec.read(str(dev.dump_dir))
        for n in range(1, 26):
            for copy in "xy":
                attrs = {"unit_id": f"{copy}{n}", "ticket_key": f"PAY-{n}", "origin_url": f"{SITE}PAY-{n}"}
                rows.upsert("node", a_node(f"ticket.{copy}{n}", type="ticket", attrs_json=json.dumps(attrs)))
        self.assertFalse(dev.codec.write(str(dev.dump_dir), rows))
        said = self.scan()
        self.assertEqual(sum(1 for line in said.splitlines() if line.startswith("gap ")), 20)
        self.assertIn("5 more", said)
        self.assertEqual(sum(1 for line in self.scan("--limit", "25").splitlines() if line.startswith("gap ")), 25)

    def test_itself_and_an_older_format(self) -> None:
        self.ok(peers, "add", str(self.plan))
        self.assertIn("this KB itself", run(link, "scan", "plan", "--kb", str(self.plan))[1])
        old = self.tmp / "old"
        self.ok(init, "--pack", "packs/jira-tickets", "--kb", str(old), "--codec", "sqldump-2", "--visibility", "private")
        self.assertIn("migrate.py --times", run(link, "scan", "dev", "--kb", str(old))[1])
        self.assertTrue(read_identity(self.dev).id)


if __name__ == "__main__":
    unittest.main()
