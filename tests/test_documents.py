"""One row for each document, what it names, and what becomes of both when files change, move or go."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.application.changed_evidence_uc import Piece
from gungye_wiki.domain.documents import blocks_of, linked_paths, quoted_names, ticket_keys, title_of
from gungye_wiki.domain.pack_schema import lint_pack
from scripts import add_source, answer, init, record, restore, update
from scripts._wiring import load_kb_context
from scripts.update import _then_and_now
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows, whole_state, write_rows

GUIDE = "# 반품 안내\n\n반품은 7일 안에 받는다. [배송](ship/fees.md)을 본다.\n\n## 예외\n\n식품은 받지 않는다.\n"
FEES = "# 배송비\n\n기본은 3,000원이다.\n"


WRITTEN = {  # what a document holds -> (files its links lead to from /d, ticket keys, names in backticks)
    "a link, an image, a web address, the root": ("[b](../b.md#x) ![c](c.md) [w](https://e.com/e.md) [h](//e.com/x.md) [r](/root.md)", ["/b.md"], [], []),
    "an image in a link, brackets, an escape": ("[![i](i.png)](p.md) [a [b]](q(1).md) [c](r\\_s.md)", ["/d/p.md", "/d/q(1).md", "/d/r_s.md"], [], []),
    "a link in backticks or in a block of code": ("`[d](d.md)`\n\n```\n[f](f.md)\n\n[g](g.md) SHOP-1 `Card`\n```\n\n    [c](c.md) SHOP-2\n", [], [], []),
    "comments": ("<!-- [h](h.md) SHOP-1\n\n[i](i.md) `Card` -->\n\ntext <!-- SHOP-2\nSHOP-3 --> SHOP-4 <!---->[y](y.md)", ["/d/y.md"], ["SHOP-4"], []),
    "comments in a quote, a list and a table": ("> - a <!-- SHOP-1\n> SHOP-2 --> SHOP-3\n\n| SHOP-4<!--x--> | SHOP-5 <!-- SHOP-6 --> |\n|--|--|\n", [], ["SHOP-3", "SHOP-4", "SHOP-5"], []),
    "a comment that is only named": ("`<!--` SHOP-1 [y](y.md) -->", ["/d/y.md"], ["SHOP-1"], []),
    "link definitions": ("[ref]: j.md\n\n> [q]: <k l.md>\n\n[^1]: n.md\n\nsee [it][ref]\n[not]: m.md", ["/d/j.md", "/d/k l.md"], [], []),
    "an address that is none": ("[x](//[y) [z](z.md)", ["/d/z.md"], [], []),
    "ticket keys": ("SHOP-7은 끝, XSHOP-7a, SHOP-8-fix, x-SHOP-1, A_B2-30-, (SHOP-9) SHOP- 7-1", [], ["SHOP-7", "A_B2-30", "SHOP-9"], []),
    "names": ("`save()`와 `Card.save`, `a b`, ``x``, `ab`, `1st`, \\`no` `a\nb`", [], [], ["save", "Card.save"]),
}


class Texts(unittest.TestCase):
    def test_what_a_text_certainly_names(self) -> None:
        for name, (text, files, keys, names) in WRITTEN.items():
            with self.subTest(name):
                found = blocks_of("s", "a.md", text)
                self.assertEqual([p for b in found for p in linked_paths(b.links, "/d")], files)
                self.assertEqual([k for b in found for k in ticket_keys(b.said)], keys)
                self.assertEqual([n for b in found for n in quoted_names(b.spans)], names)
        self.assertEqual(title_of("```\n# no\n```\n# yes\n"), "yes")

    def test_each_passage_says_what_stands_in_it(self) -> None:
        text = "---\ntask: SHOP-1\n---\n# A SHOP-2\n\n```sh\n# install\nrun [x](x.md)\n```\n\nsee [y](y.md) `Card`\n"
        found = [(b.section, b.links, b.spans, ticket_keys(b.said)) for b in blocks_of("s", "a.md", text)]
        self.assertEqual(found, [("root", (), (), ["SHOP-1"]), ("A SHOP-2", (), (), []), ("A SHOP-2", ("y.md",), ("Card",), [])])


class Wiki(unittest.TestCase):
    in_git = True
    pack = "packs/code-repo"

    def setUp(self) -> None:
        self.top = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.top, True)
        self.docs, self.kb = self.top / "texts" / "docs", str(self.top / "wiki" / "kb")
        self.write("guide.md", GUIDE)
        self.write("ship/fees.md", FEES)
        for n in range(4):
            self.write(f"more/{n}.md", f"# 안내 {n}\n\n{n}번 창구에서 받는다.\n")
        if self.in_git:
            self.git("init", "-q", "-b", "main")
        self.commit()
        self.assertEqual(run_script(init.main, "--pack", self.pack, "--kb", self.kb)[0], 0)
        done = run_script(add_source.main, "docs", str(self.docs), "--kind", "doc", "--kb", self.kb)
        self.assertEqual(done[0], 0, done)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=self.top / "texts", check=True, capture_output=True)

    def commit(self) -> None:
        if self.in_git:
            self.git("add", "-A")
            self.git("commit", "-qm", "x")

    def write(self, path: str, text: str) -> None:
        (self.docs / path).parent.mkdir(parents=True, exist_ok=True)
        (self.docs / path).write_text(text, encoding="utf-8")

    def update(self, *args: str, code: int = 0) -> str:
        ended, out, err = run_script(update.main, "--no-map", "--kb", self.kb, *args)
        self.assertEqual(ended, code, out + err)
        return out + err

    def state(self):
        ctx = load_kb_context(self.kb, sources="skip")
        return whole_state(ctx.codec, str(ctx.dump_dir))

    def documents(self) -> dict[str, dict]:
        return {n["id"].removeprefix("document.docs/"): n for n in self.state().rows.table("node") if n["type"] == "document"}

    def links(self) -> list[tuple[str, str]]:
        short = lambda i: i.split("/", 1)[1]  # noqa: E731
        return sorted((short(e["src"]), short(e["dst"])) for e in self.state().rows.table("edge") if e["rel"] == "references")

    def number(self, path: str) -> str:
        return self.state().uids[("node", (f"document.docs/{path}",))]

    def dumps(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (Path(self.kb) / "dumps").glob("*.sql")}

    def rule(self, path: str, section: str, name: str = "policy_rule.food") -> None:
        row = {"id": name, "type": "policy_rule", "label": "식품", "summary": "식품은 받지 않는다", "attrs_json": json.dumps({"doc_id": path}), "origin": "agent", "confidence": "heuristic"}
        done = run_script(record.main, "node", "--json", json.dumps(row, ensure_ascii=False), "--evidence", f"docs:{path}#{section}:1", "--kb", self.kb)
        self.assertEqual(done[0], 0, done)


class Drawn(Wiki):
    def test_one_row_for_each_document_and_a_second_update_changes_nothing(self) -> None:
        self.assertIn("documents: 6 new", self.update())
        found = self.documents()
        self.assertEqual(sorted(found), ["guide.md", "more/0.md", "more/1.md", "more/2.md", "more/3.md", "ship/fees.md"])
        self.assertEqual((found["guide.md"]["label"], found["guide.md"]["origin"]), ("반품 안내", "extract"))
        self.assertEqual(self.links(), [("guide.md", "ship/fees.md")])
        before = self.dumps()
        self.assertNotIn("documents:", self.update())
        self.update("--full")
        self.assertEqual(self.dumps(), before)

    def test_only_the_file_that_changed_is_drawn_anew(self) -> None:
        self.update()
        number = self.number("guide.md")
        self.write("guide.md", GUIDE.replace("[배송](ship/fees.md)을 본다.", "").replace("# 반품 안내", "# 반품과 교환", 1))
        self.commit()
        self.assertIn("documents: 1 changed", self.update())
        self.assertEqual((self.documents()["guide.md"]["label"], self.links(), self.number("guide.md")), ("반품과 교환", [], number))

    def test_the_pack_may_say_which_way_a_type_takes_and_nothing_else(self) -> None:
        ctx = load_kb_context(self.kb, sources="skip")
        self.assertEqual((ctx.pack.node_types["document"].original, ctx.pack.node_types["policy_rule"].original), ("follow", "keep"))
        from dataclasses import replace
        import sqlite3
        from gungye_wiki.adapters.store.sqlite_store import SqliteStore
        from gungye_wiki.adapters.store.rows import Writing
        types = {**ctx.pack.node_types, "policy_rule": replace(ctx.pack.node_types["policy_rule"], original="burn")}
        wrong = replace(ctx.pack, node_types=types)
        self.assertTrue([e for e in lint_pack(wrong) if "original" in e])
        with sqlite3.connect(":memory:") as conn, self.assertRaises(sqlite3.IntegrityError):
            SqliteStore._make_tables(Writing(conn), wrong)


class Asked(Wiki):
    def test_the_row_of_a_document_is_not_searched_its_passages_are(self) -> None:
        for n in range(9):
            parts = "".join(f"\n## Part {s}\n\n{f'It answered after 740ms in trial {n}-{s}.' if s in (3, 6) else 'Only weather.'}\n" for s in range(8))
            self.write(f"trials/{n}.md", f"# {'Lantern' if n < 5 else 'Other'} report {n}\n\nGeneral matters of {n}.\n{parts}")
        self.commit()
        self.update()

        def shown(*args: str) -> tuple[int, str]:
            code, out, err = run_script(answer.main, *args, "--kb", self.kb)
            self.assertEqual(code, 0, err)
            table = "\n".join(line for line in out.splitlines() if line.startswith("| `["))
            return table.count("It answered after 740ms"), table

        for source in ((), ("--source", "docs")):
            with self.subTest(source):
                few, _ = shown("740ms lantern", "--limit", "4", *source)
                more, table = shown("740ms lantern", "--limit", "20", *source)
                self.assertGreaterEqual(few, 4)
                self.assertGreater(more, few)
                self.assertNotIn("(document)", table)
                self.assertNotIn("General matters", table)
        self.assertIn("trials/2.md#Lantern report 2", shown("Lantern report 2")[1])


class InGit(Wiki):
    def test_a_renamed_document_keeps_its_number_and_what_cites_it(self) -> None:
        self.update()
        self.rule("ship/fees.md", "배송비")
        number = self.number("ship/fees.md")
        self.git("mv", "docs/ship/fees.md", "docs/cost.md")
        self.commit()
        out = self.update()
        self.assertIn("1 renamed", out)
        self.assertNotIn("need a look", out)
        self.assertNotIn("ship/fees.md", self.documents())
        self.assertEqual(self.number("cost.md"), number)
        rows = self.state().rows
        self.assertIn({"name": "document.docs/ship/fees.md", "node": "document.docs/cost.md"}, rows.table("former_name"))
        cited = [json.loads(e["locator_json"])["doc_id"] for e in rows.table("evidence") if e["row_key"] == "node:policy_rule.food"]
        self.assertEqual(cited, ["cost.md"])

    def test_a_rename_is_read_only_once_it_is_committed_and_is_still_one_row(self) -> None:
        self.update()
        number = self.number("ship/fees.md")
        (self.docs / "ship/fees.md").rename(self.docs / "cost.md")
        self.assertIn("아직 커밋 안 한 파일은 빠졌습니다, 1개: cost.md", self.update())
        self.assertIn("ship/fees.md", self.documents())
        self.assertNotIn("cost.md", self.documents())
        self.commit()
        self.update()
        self.assertNotIn("ship/fees.md", self.documents())
        self.assertEqual(self.number("cost.md"), number)

    def test_a_deleted_document_goes_with_a_trace_and_comes_back(self) -> None:
        self.update()
        self.rule("guide.md", "반품 안내 > 예외")
        number = self.number("guide.md")
        (self.docs / "guide.md").unlink()
        self.commit()
        out = self.update(code=1)  # C8: what the model read can no longer be shown
        self.assertIn("1 deleted", out)
        self.assertRegex(out, r"need a look.*: 1\n  node:policy_rule\.food: .*the document is gone")
        self.assertNotIn("guide.md", self.documents())
        self.assertEqual(self.links(), [])
        state = self.state()
        self.assertEqual(state.deletions.status("node:document.docs/guide.md"), "deleted")
        self.assertEqual([e.line["reason"] for e in state.deletions.holding("node:document.docs/guide.md")], ["the document is gone"])
        self.assertIsNotNone(state.rows.get("node", ("policy_rule.food",)))
        before = self.dumps()
        self.update(code=1)
        self.assertEqual(self.dumps(), before)
        self.write("guide.md", GUIDE)
        self.commit()
        self.assertIn("1 back again", self.update())
        self.assertEqual((self.number("guide.md"), self.links()), (number, [("guide.md", "ship/fees.md")]))

    def test_restore_brings_it_back_by_hand(self) -> None:
        self.update()
        (self.docs / "guide.md").unlink()
        self.commit()
        self.update()
        done = run_script(restore.main, "node:document.docs/guide.md", "--apply", "--kb", self.kb)
        self.assertEqual(done[0], 0, done)
        self.assertIn("guide.md", self.documents())

    def test_a_document_that_a_relation_by_hand_needs_stays(self) -> None:
        self.update()
        self.rule("guide.md", "반품 안내 > 예외")
        (self.docs / "ship/fees.md").unlink()
        self.commit()
        ctx = load_kb_context(self.kb, sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.set_table("edge", [{**e, "origin": "owner"} for e in rows.table("edge")])
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        self.assertIn("1 gone and kept", self.update())
        self.assertIn("ship/fees.md", self.documents())

    def test_a_changed_passage_leaves_what_a_model_read_and_reports_it(self) -> None:
        self.update()
        self.rule("guide.md", "반품 안내 > 예외")
        self.write("guide.md", GUIDE.replace("7일", "9일"))
        self.commit()
        self.assertNotIn("need a look", self.update())
        self.write("guide.md", GUIDE.replace("식품은 받지", "식품과 화분은 받지"))
        self.commit()
        for out in (self.update(code=1), self.update(code=1)):  # and again while nobody has looked
            last = out[out.index("need a look"):]
            self.assertRegex(last, r"^need a look.*: 1\n  node:policy_rule\.food")
            self.assertRegex(last, r"\n    before: .*식품은 받지.*\n    now: .*식품과 화분은 받지")
            self.assertRegex(last, r"\n    see the old and the new text.*: uv run scripts/review\.py changed --row-key .?node:policy_rule\.food.? --kb ")
            self.assertNotIn("left for a person", last)

    def test_the_texts_begin_shortly_before_the_place_where_they_part(self) -> None:
        def said(then: str, now: str | None) -> list[str]:
            return list(_then_and_now(Piece(1, "docs", "doc", "a.md:1", then, "", now, "changed", "", False)))

        same = "word " * 100
        before, now = said(f"{same}seven days", f"{same}nine\ndays")
        self.assertTrue(before.startswith("    before: ... ") and before.endswith(" seven days"), before)
        self.assertTrue(now.startswith("    now: ... ") and now.endswith(" nine days"), now)
        self.assertEqual(said("", None), ["    before: (cannot be read any more)", "    now: (nothing stands there)"])
        self.assertEqual(said("a", "a"), ["    before: a", "    now: a"])
        self.assertLess(len(said("x" * 5000, "y" * 5000)[0]), 200)

    def test_most_documents_at_once_go_only_when_somebody_says_so(self) -> None:
        self.update()
        before = self.documents()
        shutil.rmtree(self.docs / "more")
        (self.docs / "ship/fees.md").unlink()
        self.commit()
        out = self.update(code=1)
        self.assertIn("--let-documents-go docs", out)
        self.assertEqual(self.documents(), before)
        self.assertEqual(len([c for c in self.state().rows.table("chunk")]), 7)
        self.update("--let-documents-go", "docs")
        self.assertEqual(sorted(self.documents()), ["guide.md"])

    def test_a_source_whose_whole_folder_was_moved_is_followed(self) -> None:
        (self.top / "texts" / "wiki").mkdir()
        self.kb = str(self.top / "texts" / "wiki" / "kb")
        self.assertEqual(run_script(init.main, "--pack", "packs/code-repo", "--kb", self.kb)[0], 0)
        self.assertEqual(run_script(add_source.main, "docs", "../../docs", "--kind", "doc", "--kb", self.kb)[0], 0)
        self.update()
        self.commit()
        before, number = self.documents(), self.number("guide.md")
        self.docs.rename(self.top / "texts" / "manual")
        self.commit()
        self.assertIn("../../docs -> ../../manual", self.update())
        self.assertEqual((self.documents(), self.number("guide.md")), (before, number))
        self.assertEqual([s["location"] for s in self.state().rows.table("source") if s["name"] == "docs"], ["../../manual"])

    def test_a_folder_that_was_split_or_lies_where_the_wiki_may_not_read_is_only_named(self) -> None:
        self.update()
        before = self.documents()
        self.docs.rename(self.top / "texts" / "manual")
        self.commit()
        ended, out, err = run_script(update.main, "--no-map", "--kb", self.kb)
        self.assertEqual(ended, 4, out + err)
        self.assertRegex(out, r'its folder is gone, and nothing was changed(.|\n)*add_source\.py docs "?\S*manual"? --kind doc')
        self.assertEqual(self.documents(), before)

    def test_a_folder_that_cannot_be_read_deletes_nothing(self) -> None:
        self.update()
        before = self.documents()
        (self.top / "texts").rename(self.top / "elsewhere")
        ended, out, err = run_script(update.main, "--no-map", "--kb", self.kb)
        self.assertNotEqual(ended, 0, out + err)
        self.assertEqual(self.documents(), before)


class OutsideGit(Wiki):
    in_git = False

    def test_nothing_is_followed_or_deleted_and_changes_are_read(self) -> None:
        self.update()
        (self.docs / "ship/fees.md").rename(self.docs / "cost.md")
        self.write("guide.md", GUIDE.replace("# 반품 안내", "# 반품", 1))
        out = self.update()
        self.assertIn("ship/fees.md is not there, and no commit says", out)
        self.assertNotRegex(out, r"documents:.*(deleted|renamed)")
        found = self.documents()
        self.assertEqual(found["guide.md"]["label"], "반품")
        self.assertTrue({"cost.md", "ship/fees.md"} <= set(found))


if __name__ == "__main__":
    unittest.main()
