"""A part of a wiki becomes a new one: only the texts that a person approved go over, and a person can find their way."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import gungye_wiki.adapters  # noqa: F401  the reader of Markdown
from gungye_wiki.adapters.codec.sqldump6 import DETAIL_SHA_TABLES, detail_digest
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.peers import read_identity, read_list
from gungye_wiki.application import split_uc
from gungye_wiki.domain.chosen_items import FILE, Chosen, Item, Relation, read
from gungye_wiki.domain.chunking import chunk_markdown_sections
from gungye_wiki.domain.model import SIDE_SPECS, TABLE_SPECS, Rows
from gungye_wiki.domain.pack_schema import lint_pack
from gungye_wiki.domain.peers import Identity
from gungye_wiki.domain.row_hash import compute_row_sha256, row_key_for_row
from gungye_wiki.domain.row_time import TIMED_TABLES, said_by
from scripts import delete, fetch, split
from scripts import peers as split_peers
from tests.living_codec import WikiCodec, plant_rows, read_rows
from tests.test_fresh_read import git
from tests.test_peers import PeersCase, run

WHO = "[user]\n\tname = Kim\n\temail = kim@example.com\n"
WORD = re.compile(r"\w+")
MOMENT = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+(?:Z|[+-]\d\d:\d\d)")
UID = re.compile(r"[0-9A-HJKMNP-TV-Z]{13}")
# What the person chose: every word of it is one that no other row of the old wiki has.
SAID = {
    "policy": ("Refund in a day", "Show the receipt"), "newer": ("Buy two ovens", "Larger than planned"), "older": ("Buy one oven", "Small kitchen"),
    "option": ("Rent an oven", ""),
}
ATTRS = {
    "newer": {"state": "valid", "decided_on": "2031-02-03", "decided_by": "head baker", "question": "How many ovens"},
    "older": {"state": "valid", "decided_on": "2030-01-02", "decided_by": "founder"}, "option": {"rejected_because": "Too dear"},
}


def row_of(node_id: str, kind: str, label: str, summary: str, attrs: dict[str, object], **more: str) -> dict[str, str]:
    return {"id": node_id, "type": kind, "label": label, "summary": summary, "attrs_json": json.dumps(attrs), "origin": "agent", "confidence": "heuristic", **more}


def files_of(folder: Path) -> list[Path]:
    """And its folders. What git keeps beside them is looked at by the test of the commit."""
    return [path for path in folder.rglob("*") if ".git" not in path.relative_to(folder).parts]


def words_in(folder: Path, *, names: bool = True) -> set[str]:
    """Every word of every file, and of the names of the files and folders."""
    found: set[str] = set()
    for path in files_of(folder):
        found |= set(WORD.findall(path.relative_to(folder).as_posix())) if names else set()
        if path.is_file():
            found |= set(WORD.findall(MOMENT.sub(" ", path.read_text(encoding="utf-8"))))
    return found


class SplitCase(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        cache = mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache")})
        cache.start()
        self.addCleanup(cache.stop)

    def old_wiki(self, rows: Rows, *args: str) -> Path:
        old = self.new_kb("old", "--name", "zzoldname", "--visibility", "private", *args)
        for row in read_rows(WikiCodec(), str(old / "dumps")).table("schema_migration"):
            rows.upsert("schema_migration", row)
        plant_rows(str(old / "dumps"), rows)
        return old

    def simple(self, *more: dict[str, str]) -> Path:
        rows = Rows.empty()
        rows.upsert("source", {"name": "papers", "kind": "doc", "location": "../papers", "main_branch": None, "settings_json": "{}"})
        for row in (row_of("rule.b", "policy_rule", "Cakes stay sold", "", {"doc_id": "x.md"}), row_of("rule.a", "policy_rule", "Bread comes back", "", {"doc_id": "x.md"}), *more):
            rows.upsert("node", row)
            if row["type"] == "route":  # its place is one of code
                continue
            rows.upsert("evidence", {"row_key": f"node:{row['id']}", "seq": 1, "kind": "doc", "source": "papers",
                                     "locator_json": '{"doc_id":"x.md","paragraph":1,"section":"X"}', "anchor_json": json.dumps({"sha256": "0" * 64})})
        (self.tmp / "papers").mkdir()
        return self.old_wiki(rows)

    def file(self, old: Path, *choice: str, name: str = "chosen.md") -> Path:
        self.said = self.ok(split, *choice, "--out", str(self.tmp / name), "--kb", str(old))
        return self.tmp / name

    def apply(self, old: Path, file: Path, to: str = "new", *more: str) -> tuple[int, str]:
        return run(split, "--apply", str(file), "--to", str(self.tmp / to), "--kb", str(old), *more)


class MarksTest(SplitCase):
    """The old wiki has a word of its own in every text of every table; the new one may hold no word but the approved ones, those of its
    format, and values that were made today."""

    def marked(self) -> Path:
        """Ids, keys, places, hashes, times, names, reviews and terms: every text beside the chosen ones begins with `zz`."""
        count = iter(range(10**6))
        self.ids = {who: f"zzid{next(count)}.app/zzpath{next(count)}/zzfile{next(count)}.md::zzname{next(count)}" for who in SAID}
        rows, kinds = Rows.empty(), {"policy": "policy_rule", "newer": "decision", "older": "decision", "option": "option"}

        def z(what: str) -> str:
            return f"zz{what}{next(count)}"

        def digest() -> str:
            return hashlib.sha256(z("hash").encode()).hexdigest()

        def more(said: dict) -> str:  # with a field that no table of the format names: it lies in a file of its own
            return json.dumps({**said, z("field"): z("fieldvalue")})

        rows.upsert("source", {"name": "zzpapers", "kind": "doc", "location": f"../{z('folder')}/{z('folder')}", "main_branch": z("branch"),
                               "settings_json": json.dumps({"repository": {"address": f"https://{z('host')}.example/{z('team')}/{z('repo')}"}, z("key"): z("setting")})})
        stay = [row_of(z("id"), "policy_rule", z("label"), z("summary"), {"doc_id": z("doc"), "section": z("section")}) for _ in range(2)]
        stay.append(row_of("route.zzapp/GET zzpath", "route", z("label"), z("summary"), {"method": z("method"), "path": z("path")}, origin="extract", confidence="tool-checked"))
        chosen = [row_of(self.ids[who], kinds[who], *SAID[who], {**ATTRS.get(who, {}), **({"doc_id": z("doc"), "section": z("section")} if who == "policy" else {})})
                  for who in SAID]
        for number, row in enumerate((*stay, *chosen)):
            rows.upsert("node", row)
            rows.upsert("evidence", {
                "row_key": f"node:{stay[0]['id'] if row['type'] == 'route' else row['id']}", "seq": 7 + number, "kind": "doc", "source": "zzpapers", "anchor_json": more({"sha256": digest(), "revision": z("rev")}),
                "locator_json": more({"doc_id": f"{z('folder')}/{z('doc')}.md", "section": f"{z('head')} > {z('head')}", "paragraph": 9100 + number})})
            rows.upsert("review", {
                "row_key": f"node:{row['id']}", "round": 1, "verdict": "pass", "row_sha256": digest(), "reason": z("reason"),
                "reviewer_checklist_version": z("list"), "reviewed_at": "2029-05-06T07:08:09+00:00"})
            key = f"say.{row['id']}"
            rows.upsert("concept", {"key": key, "phrase": z("phrase"), "confidence": "heuristic"})
            rows.upsert("term", {"term": z("term"), "concept": key, "origin": "agent", "evidence": z("evidence"), "confidence": "heuristic"})
            rows.upsert("node_concept", {"node_id": row["id"], "concept": key, "evidence": z("evidence"), "confidence": "heuristic"})
            rows.upsert("chunk", {"chunk_id": z("chunk"), "source": "zzpapers", "locator_json": more({"doc_id": z("doc"), "section": z("head"), "paragraph": 1}),
                                  "anchor_json": more({"sha256": digest()}), "parent_id": None, "text": z("text")})
            rows.upsert("chunk_node", {"chunk_id": rows.table("chunk")[-1]["chunk_id"], "node_id": row["id"], "origin": "agent", "confidence": "heuristic"})
            rows.upsert("former_name", {"name": z("former"), "node": row["id"]})
        rows.upsert("concept_rel", {"src": f"say.{self.ids['policy']}", "rel": "isA", "dst": f"say.{self.ids['newer']}", "evidence": z("evidence"), "confidence": "heuristic"})
        for src, rel, dst in (("newer", "replaces", "older"), ("option", "option_of", "newer")):
            rows.upsert("edge", {"src": self.ids[src], "rel": rel, "dst": self.ids[dst], "origin": "agent", "confidence": "confirmed"})
        rows.upsert("edge", {"src": self.ids["newer"], "rel": "decides", "dst": stay[0]["id"], "origin": "agent", "confidence": "heuristic"})
        self.assertEqual({t for t in TABLE_SPECS if not rows.table(t)}, {"schema_migration"}, "a table that holds no mark")
        old = self.old_wiki(rows)
        self.ok(delete, f"node:{stay[1]['id']}", "--reason", z("deleted"), "--apply", "--kb", str(old))
        for name in ("evidence_locator_extra", "evidence_anchor_extra", "chunk_locator_extra", "chunk_anchor_extra", "deleted_row_field"):
            self.assertIn("zz", (old / "dumps" / f"{name}.sql").read_text(encoding="utf-8"), name)  # the marks are there to get through
        return old

    def of_the_format(self) -> set[str]:
        """The words of a new wiki that holds one invented item of each kind and was made without any old wiki."""
        plain = Chosen("en", ("code-repo",), (
            Item("decision.1", "decision", "qq", "", {"state": "open", "question": "qq", "owner": "qq", "default": "qq"}),
            Item("policy_rule.1", "policy_rule", "qq", ""), Item("option.1", "option", "qq", "", {"rejected_because": "qq"})),
            (Relation("decision.1", "decides", "policy_rule.1"), Relation("option.1", "option_of", "decision.1")))
        place = self.tmp / "plain" / "wiki"
        if place.exists():
            return self.plain
        split._build(place, self.tmp / "plain", plain, Identity("0" * 32, "plain", "private"))
        self.plain = words_in(place) | {name for table in (*TABLE_SPECS, *SIDE_SPECS) for name in (table, *(TABLE_SPECS | SIDE_SPECS)[table][0])}
        return self.plain

    def approved(self) -> set[str]:
        """What the person asked for, taken from here and not from the file: texts, types, relations and the new ids."""
        texts = [t for pair in SAID.values() for t in pair] + [t for some in ATTRS.values() for pair in some.items() for t in pair]
        return set(WORD.findall(" ".join([*texts, "policy_rule option decision relation replaces option_of 1 2 new"])))

    def strange(self, new: Path) -> set[str]:
        """The words of the new wiki that are neither approved, nor of its format, nor made today."""
        there, file = words_in(new), new / "documents" / FILE  # first: to read the rows leaves a lock in the folder
        made = {hashlib.sha256(c.text.encode()).hexdigest() for c in chunk_markdown_sections("", "", file.read_text(encoding="utf-8"))}
        rows = read_rows(WikiCodec(), str(new / "dumps"))
        for table in TIMED_TABLES:
            for row in rows.table(table):  # the hash beside the times is one of what the new row says
                key = row_key_for_row(table, row)
                made.add(said_by(table, row, [e for e in rows.table("evidence") if e["row_key"] == key]))
        made |= {next(kb.id for kb in read_list() if kb.path == str(new))}
        # The digest beside a row is one of what the new row says; that of an old row is not among these.
        digests = {digest for table in DETAIL_SHA_TABLES if table != "deleted_row" for row in rows.table(table) if (digest := detail_digest(table, row))}
        for path in new.rglob("*.sql"):
            for at in MOMENT.findall(path.read_text(encoding="utf-8")):
                self.assertGreater(at, "2026", path)
                self.assertNotIn("2029-05-06", at)
        rest = there - self.approved() - self.of_the_format() - made - digests
        old = words_in(self.tmp / "old" / "dumps") | set(WORD.findall((self.tmp / "old" / "kb.toml").read_text(encoding="utf-8")))
        return {word for word in rest if not UID.fullmatch(word)} | (there & old - self.approved() - self.of_the_format() - digests)

    def new_wiki(self, old: Path, *more: str) -> tuple[Path, Path]:
        file = self.file(old, *(x for one in self.ids.values() for x in ("--row", one)), *more)
        self.ok(split, "--apply", str(file), "--to", str(self.tmp / "new"), "--kb", str(old))
        return file, self.tmp / "new"

    def test_no_word_goes_over_that_was_not_approved(self) -> None:
        file, new = self.new_wiki(self.marked())
        self.assertEqual(self.strange(new), set())
        self.assertNotIn("zz", file.read_text(encoding="utf-8"))
        self.assertEqual([p for p in files_of(new) if "zz" in p.name or p.is_file() and b"zz" in p.read_bytes()], [])
        self.assertEqual((new / "documents" / FILE).read_bytes(), file.read_bytes())  # nothing was corrected: it is what was read

    def test_the_marks_are_seen_when_one_gets_through(self) -> None:
        old, attributes = self.simple(row_of("rule.c", "policy_rule", "Refund in a day", "", {"doc_id": "x.md", "section": "zzsection1"})), split_uc._attributes

        def all_of_them(spec, attrs, also):  # noqa: ANN001, ANN202
            return attributes(spec, attrs, [*also, "section"])

        self.ids = {"policy": "rule.c"}
        with mock.patch.object(split_uc, "_attributes", all_of_them), mock.patch.object(split_uc, "of_the_place", return_value=set()):
            _, new = self.new_wiki(old)
        self.assertEqual({word for word in words_in(new) - self.approved() if word.startswith("zz")}, {"zzsection1"})


class ReadableTest(unittest.TestCase):
    def test_a_pack_marks_only_fields_that_its_type_has(self) -> None:
        pack = TomlPackLoader().load(str(split.ROOT / "packs" / "code-repo"))
        self.assertEqual(lint_pack(pack), [])
        wrong = replace(pack, node_types={**pack.node_types, "decision": replace(pack.node_types["decision"], readable=("state", "nowhere"))})
        self.assertEqual(lint_pack(wrong), ["node type 'decision' says that 'nowhere' is readable, which is none of its fields"])


class WayTest(SplitCase):
    """What a person does and is told between the choice and the new wiki."""

    def changed(self, file: Path, old: str, new: str) -> None:
        text = file.read_text(encoding="utf-8")
        self.assertIn(old, text)
        file.write_text(text.replace(old, new), encoding="utf-8")

    def two_decisions(self, rel: str, **more: str) -> Path:
        said = {"state": "valid", "decided_on": "2026-01-02", "decided_by": "founder"}
        old = self.simple(row_of("dec.1", "decision", "One oven", "", said), row_of("dec.2", "decision", "Two ovens", "", {**said, **more}))
        rows = read_rows(WikiCodec(), str(old / "dumps"))
        rows.upsert("edge", {"src": "dec.2", "rel": rel, "dst": "dec.1", "origin": "agent", "confidence": "heuristic"})
        rows.upsert("evidence", {**rows.table("evidence")[0], "row_key": f"edge:dec.2|{rel}|dec.1", "seq": 1})
        plant_rows(str(old / "dumps"), rows)
        return old

    def without(self, file: Path, *words: str) -> None:
        """The file after a person deleted the sections that hold these words."""
        first, *sections = file.read_text(encoding="utf-8").split("## ")
        file.write_text("## ".join([first, *(one for one in sections if not any(word in one for word in words))]), encoding="utf-8")

    def test_the_older_item_does_not_go_when_the_newer_one_is_taken_out(self) -> None:
        old = self.two_decisions("replaces")
        file = self.file(old, "--row", "dec.1", "--row", "dec.2")
        self.assertIn("--apply cannot see that the older one was replaced", self.said)
        self.without(file, "Two ovens")
        code, said = self.apply(old, file)
        self.assertEqual((code, "decision.1 (One oven): the item that replaces it was taken out" in said, (self.tmp / "new").exists()), (1, True, False), said)

    def test_an_item_changed_in_part_goes_with_a_word(self) -> None:
        old = self.two_decisions("amends", changed="the number")
        file = self.file(old, "--row", "dec.1", "--row", "dec.2")
        self.without(file, "Two ovens")
        code, said = self.apply(old, file)
        self.assertEqual((code, "'One oven' was changed in part by an item that you left out" in said), (0, True), said)
        self.assertIn("1 item(s) were changed in part by an item that you left out", self.file(old, "--row", "dec.1", name="b.md") and self.said)

    def test_the_older_item_stays_when_the_newer_one_may_not_go(self) -> None:
        old = self.two_decisions("replaces", owner="kim@bakery.kr")
        self.assertIn("a decision that does not go", run(split, "--row", "dec.1", "--row", "dec.2", "--out", str(self.tmp / "b.md"), "--kb", str(old))[1])

    def test_every_item_may_be_corrected(self) -> None:
        old = self.simple()
        file = self.file(old, "--row", "rule.a")
        self.changed(file, "Bread comes back", "Bread returns")
        code, said = self.apply(old, file)
        self.assertEqual((code, "you corrected every one" in said), (0, True), said)

    def test_the_patterns_of_the_wiki_count_for_the_corrected_file_too(self) -> None:
        old = self.simple()
        with (old / "kb.toml").open("a", encoding="utf-8") as out:
            out.write('\n[personal_data]\npatterns = { customer = "KD-[0-9]{4}" }\n')
        file = self.file(old, "--row", "rule.a")
        self.changed(file, "- summary:", "- summary: KD-1234")
        self.assertIn("personal data", self.apply(old, file)[1])
        self.changed(file, "- summary: KD-1234", "- summary:")
        code, said = self.apply(old, file)
        self.assertEqual((code, "1 pattern(s) of its own" in said), (0, True), said)
        self.assertNotIn("KD-", (self.tmp / "new" / "kb.toml").read_text(encoding="utf-8") + said)

    def test_a_person_is_told_which_items_to_look_at(self) -> None:
        old = self.simple()
        rows = read_rows(WikiCodec(), str(old / "dumps"))
        row = rows.get("node", ("rule.a",))
        cited = [e for e in rows.table("evidence") if e["row_key"] == "node:rule.a"]
        rows.upsert("review", {"row_key": "node:rule.a", "round": 1, "verdict": "refuted", "row_sha256": compute_row_sha256("node", row, cited),
                               "reason": "x", "reviewer_checklist_version": "1", "reviewed_at": "2026-01-01T00:00:00+00:00"})
        plant_rows(str(old / "dumps"), rows)
        self.file(old, "--row", "rule.a", "--row", "rule.b")
        self.assertIn("look at policy_rule.1: a review refuted it", self.said)
        self.assertIn("look at policy_rule.1, policy_rule.2: the original could not be checked", self.said)

    def test_what_a_filter_leaves_out_is_counted(self) -> None:
        old = self.simple()
        (self.tmp / "papers" / "x.md").write_text("# X\n\nx\n", encoding="utf-8")
        self.ok(fetch, "--kb", str(old))
        code, said = run(split, "--type", "policy_rule", "--out", str(self.tmp / "c.md"), "--kb", str(old))
        self.assertEqual((code, "2 item(s) that the filter finds stay: the original says something else now" in said), (1, True), said)

    def test_the_file_as_corrected_becomes_the_wiki(self) -> None:
        old = self.simple(row_of("dec.x", "decision", "One oven", "", {"state": "valid", "decided_on": "2026-01-02", "decided_by": "founder"}))
        file = self.file(old, "--row", "rule.a", "--row", "Cakes stay sold", "--row", "dec.x")
        text = file.read_text(encoding="utf-8")
        self.assertEqual([item.id for item in read(text).items], ["decision.1", "policy_rule.1", "policy_rule.2"])
        if os.name != "nt":
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        first, _, rest = text.partition("## policy_rule.1")
        file.write_text((first + "## " + rest.partition("## ")[2]).replace("One oven", "One small oven"), encoding="utf-8")
        code, said = self.apply(old, file, "new", "--name", "partner")
        self.assertEqual(code, 0, said)
        self.assertIn("1 item(s) with words of yours", said)
        rows = read_rows(WikiCodec(), str(self.tmp / "new" / "dumps"))
        self.assertEqual({n["id"]: (n["label"], n["confidence"], n["origin"]) for n in rows.table("node")}, {
            "decision.1": ("One small oven", "heuristic", "agent"), "policy_rule.1": ("Cakes stay sold", "heuristic", "agent")})
        self.assertEqual({(e["source"], json.loads(e["locator_json"])["section"]) for e in rows.table("evidence")}, {
            ("chosen-items", f"From another wiki, not checked here > {one}") for one in ("decision.1", "policy_rule.1")})
        entry = next(kb for kb in read_list() if kb.name == "partner")
        self.assertEqual((entry.path, entry.split_from), (str(self.tmp / "new"), str(old)))
        self.assertNotIn(str(old), "".join(p.read_text(encoding="utf-8") for p in files_of(self.tmp / "new") if p.is_file()))

    def test_a_filter_of_query_chooses(self) -> None:
        old = self.simple(row_of("dec.x", "decision", "One oven", "", {"state": "valid", "decided_on": "2026-01-02", "decided_by": "founder"}))
        (self.tmp / "papers" / "x.md").write_text("# X\n\nx\n", encoding="utf-8")
        found = split.picked_ids(lambda after: (["c"], "") if after else (["a", "b"], "b"))
        self.assertEqual(found, ["a", "b", "c"])
        code, said = run(split, "--type", "no-such", "--out", str(self.tmp / "c.md"), "--kb", str(old))
        self.assertEqual((code, "unknown type" in said), (2, True), said)
        self.assertEqual(run(split, "--type", "decision", "--limit", "3", "--out", str(self.tmp / "c.md"), "--kb", str(old))[0], 2)

    def test_what_cannot_go_is_told_with_the_reason(self) -> None:
        old = self.simple(
            row_of("route.a/GET x", "route", "GET x", "", {"method": "GET", "path": "/x"}, origin="extract", confidence="tool-checked"),
            row_of("fn.a", "function", "charge", "", {"path": "a.py", "symbol": "charge"}),
            row_of("rule.m", "policy_rule", "Ask kim@bakery.kr", "", {"doc_id": "x.md"}),
            row_of("rule.s", "policy_rule", "Rolls are sold warm", "", {"doc_id": "x.md", "section": "X"}))
        asked = [x for one in ("route.a/GET x", "fn.a", "rule.m", "rule.a") for x in ("--row", one)]
        file = self.file(old, *asked)
        self.assertEqual([item.label for item in read(file.read_text(encoding="utf-8")).items], ["Bread comes back"])
        for words in ("route is written by tools alone", "function is known by the place of its original (path, symbol)", "personal data"):
            self.assertIn(words, self.said)
        self.assertNotIn("kim@", self.said + file.read_text(encoding="utf-8"))
        self.file(old, "--row", "rule.s", name="warm.md")
        self.assertIn("the attribute section of 1 policy_rule item(s) stays; it says where the original lies", self.said)
        for name in ("path", "doc_id", "section"):
            code, said = run(split, "--row", "rule.a", "--attribute", name, "--out", str(self.tmp / "b.md"), "--kb", str(old))
            self.assertEqual((code, "that can go over" in said), (2, True), said)
            self.changed(file, "- summary:", f"- summary:\n- {name}: x")
            self.assertEqual(self.apply(old, file)[0], 1)
            self.changed(file, f"- summary:\n- {name}: x", "- summary:")

    def test_a_replaced_decision_does_not_go_alone(self) -> None:
        old = self.simple(*(row_of(f"dec.{n}", "decision", f"Oven {n}", "", {"state": "valid", "decided_on": "2026-01-02", "decided_by": "founder"}) for n in (1, 2, 3)))
        rows = read_rows(WikiCodec(), str(old / "dumps"))
        for new, before in ((2, 1), (3, 2)):
            rows.upsert("edge", {"src": f"dec.{new}", "rel": "replaces", "dst": f"dec.{before}", "origin": "agent", "confidence": "heuristic"})
        plant_rows(str(old / "dumps"), rows)
        for chosen, goes in (((1, 2), 0), ((1, 2, 3), 3), ((3,), 1)):
            with self.subTest(chosen):
                name = f"c{len(chosen)}.md"
                code, said = run(split, *(x for n in chosen for x in ("--row", f"dec.{n}")), "--out", str(self.tmp / name), "--kb", str(old))
                self.assertEqual((code, (self.tmp / name).exists()), (0, True) if goes else (1, False), said)
                self.assertEqual(goes, (self.tmp / name).read_text(encoding="utf-8").count("- type:") if goes else 0)

    def test_places_that_would_take_both_along_are_refused(self) -> None:
        old = self.simple()
        file = self.tmp / "chosen.md"
        self.assertIn("lies in a wiki", self.refused(split, "--row", "rule.a", "--out", str(old / "c.md"), "--kb", str(old)))
        self.file(old, "--row", "rule.a")
        self.assertIn("is there already", self.refused(split, "--row", "rule.a", "--out", str(file), "--kb", str(old)))
        self.assertIn("repository of the old wiki", self.apply(old, file, "old/part")[1])
        with mock.patch.object(split, "shared_git_folder", return_value=self.tmp / ".git"):  # another worktree of the same repository
            self.assertIn("repository of the old wiki", self.apply(old, file, "beside")[1])
        (self.tmp / "code" / ".git").mkdir(parents=True)
        self.assertIn("git repository", self.refused(split, "--row", "rule.a", "--out", str(self.tmp / "code" / "c.md"), "--kb", str(old)))
        code, said = self.apply(old, file, "code/wiki")
        self.assertEqual((code, "lies in another git repository" in said), (0, True), said)
        self.assertIn("lies in another wiki", self.apply(old, file, "code/wiki/part")[1])
        (self.tmp / "used").mkdir()
        (self.tmp / "used" / ".hidden").touch()
        self.assertIn("in use", self.apply(old, file, "used")[1])
        self.assertIn("--name", self.apply(old, file, "new", "--name", "Not A Name")[1])
        self.assertEqual([p.name for p in self.tmp.glob("*new*")], [])

    def test_a_run_that_was_stopped_is_taken_up(self) -> None:
        old = self.simple()
        file = self.file(old, "--row", "rule.a")
        with mock.patch.object(split, "write_list", side_effect=OSError("stopped")):
            self.assertEqual(self.apply(old, file)[0], 1)
        self.assertEqual(read_list(), ())
        code, said = self.apply(old, file, "new", "--visibility", "public", "--name", "partner")
        self.assertIn("made of this file already; private;", said)
        self.assertIn("it stays private", said)
        self.assertEqual((code, [kb.name for kb in read_list()], read_identity(self.tmp / "new").name), (0, ["partner"], "partner"), said)
        self.assertIn("in use", self.apply(old, file, "new", "--name", "again")[1])

    def test_the_same_items_go_to_another_place_too(self) -> None:
        old = self.simple()
        self.ok(split_peers, "add", str(old))
        file = self.file(old, "--row", "rule.a")
        for to in ("one", "two"):
            code, said = self.apply(old, file, to)
            self.assertEqual(code, 0, said)

    def test_a_split_wiki_can_be_split_again(self) -> None:
        old = self.simple()
        file = self.file(old, "--row", "rule.a")
        self.assertEqual(self.apply(old, file, "one")[0], 0)
        again = self.file(self.tmp / "one", "--row", "policy_rule.1", name="again.md")
        self.assertEqual(again.read_text(encoding="utf-8"), file.read_text(encoding="utf-8"))

    def test_only_a_person_makes_one_that_anyone_may_read(self) -> None:
        old = self.simple(row_of("rule.c", "policy_rule", "Nobody hears of the cellar", "", {"doc_id": "x.md"}))
        self.ok(split_peers, "add", str(old))
        file = self.file(old, "--row", "rule.a")
        for answer in (None, False):
            with mock.patch.object(split, "may_declare_public", return_value=answer):
                self.assertEqual(self.apply(old, file, "new", "--visibility", "public")[0], 4)
        self.assertFalse((self.tmp / "new").exists())
        with mock.patch.object(split, "may_declare_public", return_value=True) as asked:
            wrong = self.tmp / "wrong.md"
            wrong.write_text(file.read_text(encoding="utf-8").replace("- summary:", "- summary: Nobody hears of the cellar"), encoding="utf-8")
            text = wrong.read_text(encoding="utf-8")
            wrong.write_text(text + text[text.index("## policy_rule.1"):].replace(".1", ".2").replace(" Nobody hears of the cellar", ""), encoding="utf-8")
            code, said = self.apply(old, wrong, "new", "--visibility", "public")  # the guard between wikis holds after the yes as before
            self.assertEqual((code, "of the knowledge base zzoldname" in said, (self.tmp / "new").exists()), (1, True, False), said)
            code, said = self.apply(old, file, "new", "--visibility", "public")
        self.assertEqual((code, asked.call_count), (0, 2), said)
        self.assertIn('visibility = "public"', (self.tmp / "new" / "kb.toml").read_text(encoding="utf-8"))


class RepositoryTest(SplitCase):
    """The new wiki is a git repository of its own, with the author that the user's git names."""

    def setUp(self) -> None:
        super().setUp()
        self.settings, self.new = self.tmp / "gitconfig", self.tmp / "new"
        self.enterContext(mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(self.settings), "GIT_CONFIG_NOSYSTEM": "1"}))

    def split(self, settings: str) -> str:
        self.settings.write_text(settings, encoding="utf-8")
        old = self.simple()
        code, said = self.apply(old, self.file(old, "--row", "rule.a"))
        self.assertEqual(code, 0, said)
        self.assertEqual([kb.name for kb in read_list()], ["new"])
        self.assertTrue((self.new / "dumps" / "node.sql").is_file())
        return said

    def commits(self, folder: Path) -> str:
        return git(folder, "rev-list", "--all", "--count")

    def test_one_commit_with_every_file_and_no_remote(self) -> None:
        said = self.split(WHO)
        self.assertEqual(git(self.new, "log", "--format=%an %ae %cn %ce|%B"), "Kim kim@example.com Kim kim@example.com|Chosen items")
        self.assertEqual((git(self.new, "remote"), git(self.new, "status", "--porcelain")), ("", ""))
        kept = set(git(self.new, "ls-files").split())
        self.assertLessEqual({"kb.toml", f"documents/{FILE}", "dumps/node.sql"}, kept)
        self.assertEqual([name for name in kept if ".state" in name or "kb.db" in name], [])
        left = said.split("Nothing was pushed.")[1]
        self.assertIn("with one commit and no remote. Have it read", left)
        self.assertNotIn("git -C", left)
        self.assertNotIn("public", left)
        self.assertTrue((self.new / ".git" / "hooks" / "pre-push").is_file(), "the check before a push")

    def test_what_only_the_user_can_do_is_left_to_them(self) -> None:
        hooks, ignored = self.tmp / "hooks", self.tmp / "ignore-file"
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (hooks / "pre-commit").chmod(0o755)
        ignored.write_text("node.sql\n", encoding="utf-8")
        old = self.simple()
        file = self.file(old, "--row", "rule.a")
        for name, settings, why, more in (
            ("nobody", "", "user.name and user.email not set", 'git config --global user.name "<your name>"'),
            ("no address", "[user]\n\tname = Kim\n", "who you are: user.email not set", 'git config --global user.email "<your email>"'),
            ("a hook", f"{WHO}[core]\n\thooksPath = {hooks.as_posix()}\n", "a pre-commit hook", "commit -m"),
            ("signed", f"{WHO}[commit]\n\tgpgsign = true\n", "signs commits", "commit -m"),
            ("ignored", f"{WHO}[core]\n\texcludesFile = {ignored.as_posix()}\n", "your git ignores dumps/node.sql", "commit -m"),
        ):
            with self.subTest(name):
                self.settings.write_text(settings, encoding="utf-8")
                new = self.tmp / name.replace(" ", "-")
                code, said = self.apply(old, file, new.name)
                self.assertEqual(code, 0, said)
                self.assertIn(new.name, [kb.name for kb in read_list()])
                self.assertIn(why, said)
                left = said.split("Nothing was pushed.")[1]
                self.assertIn(more, left)
                self.assertNotIn(" init", left)
                self.assertEqual(self.commits(new), "0")

    def test_a_folder_in_a_repository_gets_none_of_its_own(self) -> None:
        self.settings.write_text(WHO, encoding="utf-8")
        old = self.simple()
        file = self.file(old, "--row", "rule.a")
        code = self.tmp / "code"
        code.mkdir()
        git(code, "init", "-q")
        done, said = self.apply(old, file, "code/wiki")
        self.assertEqual(done, 0, said)
        self.assertFalse((code / "wiki" / ".git").exists())
        self.assertEqual(self.commits(code), "0")
        self.assertIn("Commit the folder", said)


if __name__ == "__main__":
    unittest.main()
