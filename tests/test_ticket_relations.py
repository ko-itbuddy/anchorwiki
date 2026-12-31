"""The links that Jira gives between tickets are stored as relations, with their direction and the line that says so."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import urllib.parse
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.connectors.jira import JiraConnector
from scripts import add_source, answer, build, extract, fetch, ingest, init, query
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows

SITE = "https://example.atlassian.net"
BLOCKS = {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}
RELATES = {"name": "Relates", "inward": "relates to", "outward": "relates to"}
DUPLICATE = {"name": "Duplicate", "inward": "is duplicated by", "outward": "duplicates"}
FEEDS = {"name": "Feeds", "inward": "is fed by", "outward": "feeds"}
DONE, DOING, TODO = ("Done", "done"), ("In Progress", "indeterminate"), ("To Do", "new")


def out(kind: dict, key: str) -> dict:
    return {"type": kind, "outwardIssue": {"key": key}}


def into(kind: dict, key: str) -> dict:
    return {"type": kind, "inwardIssue": {"key": key}}


class Wiki(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.units, self.kb = tmp / "units", str(tmp / "kb")
        self.units.mkdir()

    def ticket(self, key: str, status: tuple[str, str] = TODO, links: tuple = (), **more) -> None:
        fields = {"summary": f"일 {key}", "updated": "2026-01-01T00:00:00.000+0000", "issuelinks": list(links),
                  "status": {"name": status[0], "statusCategory": {"key": status[1]}}, **more}

        def get(url: str, headers: dict) -> dict:
            wanted = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["fields"][0].split(",")
            return {"key": key, "fields": {name: value for name, value in fields.items() if name in wanted or "*all" in wanted}}

        JiraConnector(base_url=SITE, token="fake", http_get_json=get).sync_unit(
            {"ticket_key": key}, source_name="tickets", source_dir=str(self.units))

    def script(self, script, *args: str) -> str:
        code, written, err = run_script(script.main, *args, "--kb", self.kb)
        self.assertEqual(code, 0, written + err)
        return written

    def start(self) -> None:
        self.script(init, "--pack", "packs/jira-tickets")
        self.script(add_source, "tickets", str(self.units), "--kind", "design")
        self.take_in()

    def take_in(self) -> None:
        self.script(fetch)
        self.script(ingest, "--source", "tickets")
        self.script(extract, "--source", "tickets")
        self.script(build)

    def rows(self):
        ctx = load_kb_context(self.kb, sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def relations(self) -> list[tuple[str, str, str]]:
        short = lambda node: node.removeprefix("ticket.jira-").upper()  # noqa: E731
        return sorted((short(e["src"]), e["rel"], short(e["dst"])) for e in self.rows().table("edge"))


class Stored(Wiki):
    def three(self) -> None:
        self.ticket("SHOP-7", DOING, (out(BLOCKS, "SHOP-8"), out(RELATES, "SHOP-9")))
        self.ticket("SHOP-8", TODO, (into(BLOCKS, "SHOP-7"), into(DUPLICATE, "SHOP-9")))
        self.ticket("SHOP-9", TODO, (into(RELATES, "SHOP-7"), out(DUPLICATE, "SHOP-8")))
        self.start()

    def test_each_link_is_one_relation_whichever_end_says_it(self) -> None:
        self.three()
        self.assertEqual(self.relations(), [("SHOP-7", "blocks", "SHOP-8"), ("SHOP-7", "relates_to", "SHOP-9"), ("SHOP-9", "duplicates", "SHOP-8")])
        self.take_in()
        self.assertEqual(len(self.relations()), 3)

    def test_the_evidence_is_the_line_of_each_snapshot_that_says_it(self) -> None:
        self.three()
        said = [json.loads(e["locator_json"]) for e in self.rows().table("evidence") if e["row_key"] == "edge:ticket.jira-shop-7|blocks|ticket.jira-shop-8"]
        self.assertEqual(sorted(where["ticket_key"] for where in said), ["SHOP-7", "SHOP-8"])
        for where in said:
            line = (self.units / where["file"]).read_text(encoding="utf-8").split("\n")[where["line"] - 1]
            self.assertTrue(line.startswith("link_"), line)
            self.assertIn("SHOP-8" if where["ticket_key"] == "SHOP-7" else "SHOP-7", line)

    def test_parent_subtask_and_a_word_of_the_company(self) -> None:
        self.ticket("SHOP-9", links=(out(FEEDS, "SHOP-40"),), parent={"key": "SHOP-1"}, subtasks=[{"key": "SHOP-10"}])
        self.start()
        self.assertEqual(self.relations(), [("SHOP-1", "contains", "SHOP-9"), ("SHOP-9", "contains", "SHOP-10"), ("SHOP-9", "links_to", "SHOP-40")])
        rows = self.rows()
        said = [json.loads(e["locator_json"]).get("said") for e in rows.table("evidence") if "|links_to|" in e["row_key"]]
        self.assertEqual(said, ["SHOP-9 feeds SHOP-40"])
        labels = {n["id"]: n["label"] for n in rows.table("node")}
        self.assertEqual(labels["ticket.jira-shop-40"], "[SHOP-40] 아직 가져오지 않음")

    def test_a_ticket_that_is_read_later_takes_the_place_of_its_name(self) -> None:
        self.ticket("SHOP-7", links=(out(BLOCKS, "SHOP-8"),))
        self.start()
        self.ticket("SHOP-8", links=(into(BLOCKS, "SHOP-7"),))
        self.take_in()
        self.assertEqual(self.relations(), [("SHOP-7", "blocks", "SHOP-8")])
        self.assertEqual([n["label"] for n in self.rows().table("node") if n["id"].endswith("shop-8")], ["[SHOP-8] 일 SHOP-8"])

    def test_a_link_that_is_taken_away_at_the_source_goes(self) -> None:
        self.ticket("SHOP-7", links=(out(BLOCKS, "SHOP-8"),))
        self.start()
        self.ticket("SHOP-7", updated="2026-01-02T00:00:00.000+0000")
        self.take_in()
        self.assertEqual(self.relations(), [])
        self.assertEqual([n["id"] for n in self.rows().table("node")], ["ticket.jira-shop-7"])


class Asked(Wiki):
    def waiting(self, question: str, script=query) -> str:
        """The part of the answer about what waits for what."""
        written = self.script(script, question)
        lines, inside = [], 0
        for line in written.splitlines():
            if inside and len(line) - len(line.lstrip()) <= inside:
                inside = 0
            if not inside and line.strip().lstrip("-* ").startswith(("waits for", "once this is done", "기다리는 일", "이 일이 끝나면")):
                inside = len(line) - len(line.lstrip())
                lines.append(line.strip())
            elif inside:
                lines.append(line.strip())
        return "\n".join(lines)

    def chain(self, first: tuple[str, str] = DOING) -> None:
        self.ticket("SHOP-6", first, (out(BLOCKS, "SHOP-7"),))
        self.ticket("SHOP-7", DOING, (into(BLOCKS, "SHOP-6"), out(BLOCKS, "SHOP-8")))
        self.ticket("SHOP-8", TODO, (into(BLOCKS, "SHOP-7"),))
        self.start()

    def test_the_key_of_a_ticket_names_it_and_the_chain_is_followed(self) -> None:
        self.chain()
        said = self.waiting("SHOP-8 누가 막고 있어?")
        self.assertRegex(said, r"SHOP-7\W+not done \(In Progress\)")
        self.assertRegex(said, r"SHOP-6\W+not done \(In Progress\)")
        korean = self.waiting("SHOP-8 왜 기다려?", answer)
        self.assertRegex(korean, r"SHOP-7\W+아직 안 끝남")

    def test_a_ticket_that_is_done_or_given_up_blocks_no_more(self) -> None:
        self.ticket("SHOP-7", ("Won't Do", "done"), (out(BLOCKS, "SHOP-8"),))
        self.ticket("SHOP-8", TODO, (into(BLOCKS, "SHOP-7"),))
        self.start()
        said = self.waiting("SHOP-8 누가 막고 있어?")
        self.assertIn("nothing that is not done", said)
        self.assertRegex(said, r"SHOP-7\W+done \(Won't Do\)")

    def test_a_blocker_that_is_read_again_as_done_blocks_no_more(self) -> None:
        self.ticket("SHOP-7", DOING, (out(BLOCKS, "SHOP-8"),))
        self.ticket("SHOP-8", TODO, (into(BLOCKS, "SHOP-7"),))
        self.start()
        self.assertNotIn("only one of the two", self.waiting("SHOP-8 누가 막고 있어?"))
        self.ticket("SHOP-7", DONE, (out(BLOCKS, "SHOP-8"),), updated="2026-01-02T00:00:00.000+0000")
        self.take_in()
        self.assertIn("nothing that is not done", self.waiting("SHOP-8 누가 막고 있어?"))

    def test_a_link_that_only_one_of_two_snapshots_has_is_said_so(self) -> None:
        self.ticket("SHOP-7", DOING, (out(BLOCKS, "SHOP-8"),))
        self.ticket("SHOP-8", TODO, (into(BLOCKS, "SHOP-7"),))
        self.start()
        self.ticket("SHOP-7", DOING, updated="2026-01-02T00:00:00.000+0000")
        self.take_in()
        self.assertRegex(self.waiting("SHOP-8 누가 막고 있어?"), r"SHOP-7.*only one of the two")

    def test_tickets_that_block_each_other_are_told_and_the_walk_ends(self) -> None:
        self.ticket("SHOP-7", links=(out(BLOCKS, "SHOP-8"), into(BLOCKS, "SHOP-8")))
        self.ticket("SHOP-8", links=(out(BLOCKS, "SHOP-7"), into(BLOCKS, "SHOP-7")))
        self.start()
        self.assertIn("block each other", self.waiting("SHOP-8 누가 막고 있어?"))

    def test_a_blocker_that_was_never_read_is_not_taken_for_none(self) -> None:
        self.ticket("SHOP-8", links=(into(BLOCKS, "SHOP-7"),))
        self.start()
        said = self.waiting("SHOP-8 누가 막고 있어?")
        self.assertRegex(said, r"SHOP-7\W+not read")
        self.assertNotIn("nothing that is not done", said)

    def test_what_can_start_once_this_is_done(self) -> None:
        self.ticket("SHOP-6", links=(out(BLOCKS, "SHOP-10"),))
        self.ticket("SHOP-7", links=(out(BLOCKS, "SHOP-8"), out(BLOCKS, "SHOP-10")))
        self.ticket("SHOP-8", links=(into(BLOCKS, "SHOP-7"),))
        self.ticket("SHOP-10", links=(into(BLOCKS, "SHOP-6"), into(BLOCKS, "SHOP-7")))
        self.start()
        said = self.waiting("SHOP-7 끝나면 뭐 할 수 있어?")
        self.assertRegex(said, r"SHOP-8\W+can start")
        self.assertRegex(said, r"SHOP-10\W+also waits for\W+SHOP-6")


if __name__ == "__main__":
    unittest.main()
