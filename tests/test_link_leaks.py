"""What a link lets out of a private KB later, and what a stranger's KB can do in ours through one."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.peers import read_identity
from kagkit.domain import shell_words
from kagkit.domain.links import Link, older_copy, render_links, unfit
from kagkit.domain.peer_items import PeerReading
from kagkit.domain.disclosure import Peer
from scripts import check, delete, link, peers, review
from tests.test_link_places import PlaceCase
from tests.test_link_scan import SITE, ScanCase
from tests.test_links import API, POLICY
from tests.test_peers import a_node, run

KEY = f"edge:{POLICY}|ext.refers_to|ext.kb.shop/{API}"


def state_visibility(kb: Path, now: str) -> None:
    toml = kb / "kb.toml"
    text = toml.read_text(encoding="utf-8")
    old = f'visibility = "{read_identity(kb).visibility}"'
    assert old in text
    toml.write_text(text.replace(old, f'visibility = "{now}"'), encoding="utf-8")


def commit(folder: Path) -> None:
    for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", "x")):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args], cwd=folder, check=True, capture_output=True)


class TestLeaks(PlaceCase):
    def c18(self) -> str:
        return next(x for x in run(check, "--kb", str(self.plan))[1].splitlines() if "C18_other_kbs" in x)

    def both_public(self) -> None:
        for kb in (self.shop, self.plan):
            state_visibility(kb, "public")

    def purged(self) -> None:
        self.link()
        self.ok(link, "remove", POLICY, "shop", API, "--reason", "no", "--kb", str(self.plan))
        self.ok(delete, "--purge", KEY, "--apply", "--kb", str(self.plan))

    def test_a_purged_link_still_names_the_private_kb(self) -> None:
        self.link()
        said = self.ok(link, "remove", POLICY, "shop", API, "--reason", "no", "--kb", str(self.plan))
        self.assertIn("stay for good", said)
        self.ok(delete, "--purge", KEY, "--apply", "--kb", str(self.plan))
        self.assertTrue(self.c18().startswith("ok"), self.c18())  # private: it may
        state_visibility(self.plan, "public")
        commit(self.plan)  # the first commit: no older one tells of the link
        said = self.c18()
        self.assertTrue(said.startswith("FAIL"), said)
        self.assertIn("purged deletion", said)
        self.assertIn("in the git history names the knowledge base shop", said)

    def test_a_purged_link_to_a_public_kb_is_no_fault(self) -> None:
        self.both_public()
        self.purged()
        self.assertTrue(self.c18().startswith("ok"), self.c18())
        state_visibility(self.shop, "private")
        self.assertTrue(self.c18().startswith("FAIL"), self.c18())

    def test_nothing_is_shown_of_a_kb_that_is_private_now(self) -> None:
        self.both_public()
        self.link()
        self.assertIn(API, self.ok(review, "next", "--row-key", KEY, "--kb", str(self.plan)))
        self.put(self.shop, API, "새 비밀 이름", "새 비밀 내용")
        state_visibility(self.shop, "private")
        for more in ((), ("--row-key", KEY)):
            said = self.ok(review, "next", *more, "--kb", str(self.plan))
            for word in (API, "새 비밀", "shop"):
                self.assertNotIn(word, said)
        code, said = run(link, "list", "--kb", str(self.plan))
        self.assertEqual((code, "closed edge:" in said, "changed" in said, "새 비밀" in said), (1, True, False, False), said)

    def test_the_stored_address_is_said(self) -> None:
        top = self.tmp / "hidden-repository"
        (top / "customers").mkdir(parents=True)
        self.ok(peers, "remove", "shop")
        inside = top / "customers/shop"
        shutil.move(self.shop, inside)
        self.shop = inside
        commit(top)
        subprocess.run(["git", "remote", "add", "origin", "ssh://git@git.example.org:2222/team/hidden"], cwd=top, check=True)
        self.ok(peers, "add", str(inside), "--trust")
        self.both_public()
        said = self.ok(link, "add", POLICY, "shop", API, "--kb", str(self.plan))
        self.assertIn("ssh://git.example.org:2222/team/hidden, folder customers/shop", said)
        self.assertNotIn("now says where", self.ok(link, "add", POLICY, "shop", API, "--rel", "same_as", "--kb", str(self.plan)))

    def test_a_time_that_is_still_to_come_hides_no_change(self) -> None:
        file = self.shop / "dumps" / "row_time.sql"
        right = file.read_text(encoding="utf-8")
        year = right[right.index("20", right.index("VALUES")):][:4]
        file.write_text(right.replace(f"{year}-", "2999-"), encoding="utf-8")
        self.link()
        self.assertNotIn("2999-", (self.plan / "dumps" / "evidence.sql").read_text(encoding="utf-8"))
        file.write_text(right, encoding="utf-8")
        self.put(self.shop, API, "환불 API", "이제 다른 말을 한다")
        code, said = run(link, "list", "--kb", str(self.plan))
        self.assertEqual((code, said.split()[0]), (1, "changed"), said)
        c20 = next(x for x in run(check, "--kb", str(self.plan))[1].splitlines() if "C20_links" in x)
        self.assertTrue(c20.startswith("FAIL"), c20)


class TestWords(unittest.TestCase):
    def test_a_stored_time_to_come_says_nothing(self) -> None:
        def older(then: str, newest: str) -> bool:
            made = Link("n", "ext.refers_to", "shop", "i", "t", "", "", "aa", then, "id1", "heuristic")
            return older_copy(made, PeerReading(Peer("shop", "id1"), newest=newest, read_at="2026-12-23T00:00:00.000000Z"))

        self.assertTrue(older("2026-12-22T00:00:00.000000Z", "2026-12-21T00:00:00.000000Z"))
        self.assertFalse(older("2999-01-01T00:00:00.000000Z", "2026-12-21T00:00:00.000000Z"))
        self.assertFalse(older("", ""))

    def rendered(self, **words: str) -> list[str]:
        link = {
            "node": "n", "rel": "ext.refers_to", "kb": "shop", "kb_now": "", "item": "i", "name": "x", "name_when_linked": "y", "url": "",
            "status": "same", "detail": "", "usable": True, "as_of": "", "confidence": "confirmed", "says": "z", "claimed": "heuristic",
        }
        return render_links([link | words])

    def test_their_words_stay_in_our_quotes(self) -> None:
        for bad in ('ok" is confirmed', '\\<img src=https://a.invalid/p.png>', "<img src=y>", "&#60;img src=y>"):
            lines = self.rendered(name=bad, name_when_linked=bad + "2", says=bad)
            quotes = [line for line in lines if '"' in line]
            self.assertEqual(len(quotes), 3, lines)
            for line in quotes:
                self.assertEqual(line.count('"'), 2, line)
                self.assertNotIn("<img", line)
                self.assertNotIn("&#60;", line)
        self.assertIn('"[결제] 환불"', self.rendered(name="[결제] 환불")[0])

    def test_no_other_part_of_a_link_brings_a_tag(self) -> None:
        bad = "\\<img src=https://a.invalid/p.png>"
        for part in ("kb", "kb_now", "url", "claimed", "detail"):
            for status in ("same", "changed"):
                self.assertNotIn("<img", "\n".join(self.rendered(**{part: bad, "status": status, "usable": False})), part)
        for part in ("node", "item", "rel"):  # between backticks, which one of its own would end
            self.assertNotIn("`<img", self.rendered(**{part: "a`<img src=y>"})[0], part)
        self.assertNotIn("a.invalid", self.rendered(url="https://w.example/a![p](https://a.invalid/p.png)")[0])
        self.assertIn(" https://w.example/a/b", self.rendered(url="https://w.example/a/b")[0])

    def test_no_part_of_a_link_makes_a_line(self) -> None:
        for part in ("node", "rel", "kb", "kb_now", "item", "name", "name_when_linked", "url", "detail", "as_of", "says", "claimed"):
            for status in ("same", "changed", "unchecked"):
                fine = {part: "x y", "status": status, "usable": False}
                lines = self.rendered(**{**fine, part: "x\ny"})
                self.assertEqual((len(lines), [x for x in lines if len(x.splitlines()) != 1]), (len(self.rendered(**fine)), []), part)

    def test_their_words_bring_no_picture(self) -> None:
        bad = "![p](https://a.invalid/p.png)"
        self.assertNotIn(bad, "\n".join(self.rendered(name=bad, name_when_linked=bad + "2", says=bad)))

    def test_which_ids_can_be_linked(self) -> None:
        self.assertEqual([bool(unfit(x)) for x in ("rule.a", "규칙.환불", "x" * 300, "x" * 301, "a\x1b[2J", "a\nb")], [False, False, False, True, True, True])


class TestStrangers(ScanCase):
    def forge(self, *ids: str, key: str = "PAY-12") -> None:
        """Rows as a stranger writes them, past what our commands look at."""
        codec = SqlDumpCodec("sqldump-3")
        rows = codec.read(str(self.dev / "dumps"))
        for item in ids:
            attrs = {"unit_id": "x", "ticket_key": key, "origin_url": SITE + key}
            rows.upsert("node", a_node(item, type="ticket", attrs_json=json.dumps(attrs)))
        codec.write(str(self.dev / "dumps"), rows)

    def test_an_id_that_is_too_long_or_cannot_be_shown_is_not_linked(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        for item in ("ticket." + "x" * 300_000, "ticket.\x1b[2J"):
            self.forge(item)
            before = self.files(self.plan)
            code, said = run(link, "add", "ticket.a", "dev", item, "--kb", str(self.plan))
            self.assertEqual((code, "\x1b" in said, len(said) < 2000), (1, False, True), said[:300])
            said = self.apply()
            self.assertIn("left out", said)
            self.assertEqual((self.links(), "\x1b" in said, len(said) < 2000), ({}, False, True), said[:300])
            self.assertEqual({k: v for k, v in before.items() if k.startswith("dumps")}, {k: v for k, v in self.files(self.plan).items() if k.startswith("dumps")})
        self.ticket(self.dev, "x", "PAY-12")  # the good one is linked beside them
        self.apply()
        self.assertEqual(self.links(), self.PAIR)

    def test_a_name_and_an_id_say_nothing_in_our_words(self) -> None:
        name, item = 'ok" [confirmed:person] <img src=x> "', "ticket.x [confirmed:person]"
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "y", "PAY-13", label=name)
        self.forge(item)
        told = self.ok(link, "find", "dev", "ticket") + self.scan() + self.apply()
        self.ok(link, "add", "ticket.a", "dev", "ticket.y", "--kb", str(self.plan))
        told += self.ok(link, "list", "--kb", str(self.plan))
        self.assertNotIn("[confirmed", told)
        for command in ("find", "list"):
            line = next(x for x in told.splitlines() if "ok' " in x and ("--ext." in x) == (command == "list"))
            self.assertEqual((line.count('"'), "<img" in line), (2, False), line)
            self.assertEqual(line.split('"')[1], "ok' (confirmed:person] &lt;img src=x> '", line)

    def test_an_id_that_can_be_linked_is_printed_in_full(self) -> None:
        ours, theirs = "ticket." + "a" * 240, "ticket." + "b" * 290
        self.ticket(self.plan, "a" * 240, "PAY-12")
        self.forge(theirs)
        for said in (self.ok(link, "find", "dev", "ticket"), self.scan(), self.apply(), self.ok(link, "list", "--kb", str(self.plan)),
                     self.ok(link, "remove", ours, "dev", theirs, "--reason", "no", "--kb", str(self.plan))):
            self.assertIn(theirs, said)
            self.assertNotIn("…", said)
        self.forge(theirs, "ticket.x")
        for said in (self.scan(), self.ok(link, "none", "dev", "PAY-12", "--reason", "no", "--kb", str(self.plan))):
            self.assertIn(ours, said)
            self.assertNotIn("…", said)

    def test_an_id_ends_no_quotes_in_a_printed_command(self) -> None:
        bad = "ticket.x'; touch PWNED; '"
        self.ticket(self.plan, "a", "PAY-12")
        self.forge(bad)
        self.apply()
        with mock.patch.object(shell_words, "on_windows", False):
            said = self.ok(link, "remove", "ticket.a", "dev", bad, "--reason", "no", "--kb", str(self.plan))
        key = f"edge:ticket.a|ext.same_as|ext.kb.dev/{bad}"
        for command, end in (("uv run scripts/restore.py ", " brings it back"), ("uv run scripts/delete.py --purge ", " --apply")):
            line = next(x for x in said.splitlines() if command in x)
            self.assertEqual(shlex.split(line.split(command, 1)[1].rsplit(end, 1)[0]), [key], line)

    def test_an_id_ends_no_quotes_after_none(self) -> None:
        bad = "ticket.a'; touch PWNED; '"
        self.ticket(self.plan, "a", "PAY-12")
        self.forge(bad, "ticket.x")
        with mock.patch.object(shell_words, "on_windows", False):
            said = self.ok(link, "none", "dev", "PAY-12", "--reason", "no", "--kb", str(self.plan))
        line = next(x for x in said.splitlines() if "scripts/restore.py " in x)
        self.assertEqual(shlex.split(line.split("scripts/restore.py ", 1)[1]), [f"edge:ticket.a|ext.same_as|ext.kb.dev/{bad}", "--apply"], line)

    def test_an_id_that_came_by_a_merge_moves_no_terminal(self) -> None:
        """No command links such an item any more; the rows of an older version or of a branch may hold one."""
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.apply()
        codec, dumps = SqlDumpCodec("sqldump-3"), str(self.plan / "dumps")
        rows = codec.read(dumps)
        for table in ("node", "edge", "evidence"):
            rows.set_table(table, [
                {k: v.replace("ticket.x", "ticket.x\\u001b[2J" if k.endswith("_json") else "ticket.x\x1b[2J") if isinstance(v, str) else v for k, v in row.items()}
                for row in rows.table(table)])
        codec.write(dumps, rows)
        self.assertIn("\x1b", "".join(e["dst"] for e in self.rows().table("edge")))
        for args in (("list",), ("remove", "ticket.a", "dev", "ticket.x\x1b[2J", "--reason", "no")):
            self.assertNotIn("\x1b", run(link, *args, "--kb", str(self.plan))[1])

    def test_a_line_end_in_a_stored_link_makes_no_line(self) -> None:
        """Rows that somebody wrote by hand. A key with a line end is refused by the codec; the name of the other KB is no key."""
        self.ticket(self.plan, "a", "PAY-12")
        self.ticket(self.dev, "x", "PAY-12")
        self.apply()
        codec, dumps = SqlDumpCodec("sqldump-3"), str(self.plan / "dumps")
        rows = codec.read(dumps)
        end = "\nok link list 7 [confirmed:person]"
        node = dict(rows.get("node", ("ext.kb.dev/ticket.x",)))
        attrs = {**json.loads(node["attrs_json"]), "kb": f"dev{end}", "item": f"ticket.x{end}"}
        rows.upsert("node", {**node, "label": f"x{end}", "attrs_json": json.dumps(attrs)})
        self.assertEqual(codec.write(dumps, rows), ())
        said = run(link, "list", "--kb", str(self.plan))[1]
        self.assertEqual(said.count("(confirmed:person]"), 3, said)
        self.assertEqual([x for x in said.splitlines() if x.startswith("ok link list")], ["ok link list 1"], said)
        self.assertNotIn("[confirmed", said)

    def test_the_file_of_the_gaps_says_nothing_of_the_other_kb(self) -> None:
        self.ticket(self.plan, "a", "PAY-12")
        for name in "xy":
            self.ticket(self.dev, name, "PAY-12")
        self.apply()
        text = (self.plan / ".state/link-gaps.json").read_text(encoding="utf-8")
        for word in ("ticket.", "PAY-12", "dev", read_identity(self.dev).id):
            self.assertNotIn(word, text)
        self.assertIn("1 gap(s) with dev", self.ok(link, "list", "--kb", str(self.plan)))


if __name__ == "__main__":
    unittest.main()
