"""The proof of a fact, named the way a person names it or an answer prints it."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.application import cite_uc  # noqa: E402
from gungye_wiki.application.cite_uc import evidence_at
from gungye_wiki.domain.model import Anchor, Locator
from scripts import add_source, build, check, init, pack, query, record, update
from scripts._wiring import load_kb_context, make_evidence_adapters
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows

ROOT = Path(__file__).resolve().parents[1]


class CiteTickets(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp()).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.kb, units, notes = cls.tmp / "kb", cls.tmp / "units", cls.tmp / "notes"
        units.mkdir(), notes.mkdir()
        shutil.copytree(ROOT / "examples" / "shop" / "code", cls.tmp / "code")
        shutil.copytree(ROOT / "examples" / "shop" / "docs", cls.tmp / "docs")
        (notes / "plain.md").write_text("Refunds are paid within three days.\n", encoding="utf-8")
        for name in ("jira-tickets", "confluence-wiki", "ui-design"):
            for file in (ROOT / "packs" / name / "examples").glob("*.unit.md"):
                shutil.copy(file, units)
        for words in (("init", "-q", "-b", "main"), ("add", "-A"), ("-c", "user.name=n", "-c", "user.email=n@example.com", "commit", "-qm", "s")):
            subprocess.run(("git", "-c", "commit.gpgsign=false", *words), cwd=cls.tmp, check=True)
        for script, args in (
            (init, ("--pack", "packs/jira-tickets")), (pack, ("add", "packs/confluence-wiki")), (pack, ("add", "packs/ui-design")),
            (pack, ("add", "packs/code-repo")), (add_source, ("code", str(cls.tmp / "code"), "--kind", "code")),
            (add_source, ("docs", str(cls.tmp / "docs"), "--kind", "doc")), (add_source, ("notes", str(notes), "--kind", "doc")),
            (add_source, ("units", str(units), "--kind", "design")), (update, ("--no-map",)),
        ):
            code, out = cls.run_on(script, *args)
            assert code == 0, out

    @classmethod
    def run_on(cls, script, *args: str) -> tuple[int, str]:
        code, out, err = run_script(script.main, *args, "--kb", str(cls.kb))
        return code, out + err

    def rows(self):
        ctx = load_kb_context(str(self.kb), sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def record(self, name: str, place: str) -> tuple[int, str]:
        row = {"id": name, "type": "requirement", "label": name, "summary": name, "attrs_json": {}, "origin": "agent", "confidence": "heuristic"}
        return self.run_on(record, "node", "--json", json.dumps(row), "--evidence", place)

    def test_each_is_cited_by_its_number_or_name_like_the_program_does_it(self) -> None:
        read = {
            json.loads(e["locator_json"])["unit_id"]: (e["kind"], e["locator_json"], e["anchor_json"])
            for e in self.rows().table("evidence") if e["kind"] == "design"}
        self.assertGreaterEqual(len(read), 3)
        asked = 0
        for unit, stored in read.items():
            where = json.loads(stored[1])
            for key in ("ticket_key", "page_id", "node_id", "unit_id"):
                if not where.get(key):
                    continue
                asked += 1
                with self.subTest(place=where[key]):
                    code, out = self.record(f"req.{asked}", f"units:{str(where[key]).lower()}")
                    self.assertEqual(code, 0, out)
                    made = [e for e in self.rows().table("evidence") if e["row_key"] == f"node:req.{asked}"]
                    self.assertEqual([(e["kind"], e["locator_json"], e["anchor_json"]) for e in made], [stored])
        self.assertGreater(asked, len(read))
        self.assertEqual(self.run_on(build)[0], 0)
        code, out = self.run_on(check)
        self.assertEqual([line for line in out.splitlines() if line.startswith("FAIL") and "empty input" not in line], [])

    def test_only_places_that_begin_together_in_one_version_count_as_one(self) -> None:
        def key(first: int, last: int, commit: str = "c1", path: str = "a.py") -> tuple[str, str, str]:
            return "app", json.dumps({"path": path, "line": first, "line_end": last}), json.dumps({"commit": commit, "blob_sha": "b"})

        function, first_line = key(9, 15), key(9, 9)
        self.assertEqual(list(cite_uc._whole(dict.fromkeys((first_line, function), ("", "")))), [function])
        for other in (key(9, 9, "c2"), key(9, 9, path="b.py"), key(10, 12)):
            with self.subTest(other):
                self.assertEqual(len(cite_uc._whole(dict.fromkeys((other, function), ("", "")))), 2)

    def test_every_kind_of_place_is_taken_as_an_answer_prints_it(self) -> None:
        printed = set()
        for word in ("환불", "refund", "Refunds are paid", "PROJ-101", "서비스 아키텍처 개요"):
            for line in self.run_on(query, word)[1].splitlines():
                if line.startswith("  - ") and " · " in line:
                    printed.add(line[4:].split(" · ")[0].split(" — ")[-1])
        kinds, rows, ctx = set(), self.rows(), load_kb_context(str(self.kb), sources="skip")
        adapters = make_evidence_adapters(ctx.kb_dir)
        for place in sorted(printed):
            with self.subTest(place):
                (made,) = evidence_at([place], rows, ctx.pack, ctx.fs, str(ctx.kb_dir), adapters)
                where, anchor = json.loads(made["locator_json"]), json.loads(made["anchor_json"])
                name = ctx.pack.evidence_kinds[made["kind"]].adapter
                self.assertEqual(adapters[name].format(Locator(name, where), Anchor(name, anchor)), place.removeprefix("[heuristic:미확인] "))
                kinds.add(made["source"])
        self.assertEqual(kinds, {"code", "docs", "notes", "units"})
        for service in ("jira:", "confluence:", "figma:"):
            self.assertTrue([p for p in printed if service in p], service)
        for place in ("plain.md#root:1", "notes:plain.md#root:1", "units:jira:PROJ-101"):
            with self.subTest(place):
                self.assertEqual(len(evidence_at([place], rows, ctx.pack, ctx.fs, str(ctx.kb_dir), adapters)), 1)

    def test_a_law_is_taken_as_it_is_printed(self) -> None:
        ctx = load_kb_context("examples/town-library/kb", sources="skip")
        rows, adapters = read_rows(ctx.codec, str(ctx.dump_dir)), make_evidence_adapters(ctx.kb_dir)
        for row in rows.table("chunk"):
            place = adapters["law"].format(Locator("law", json.loads(row["locator_json"])), Anchor("law", json.loads(row["anchor_json"])))
            (made,) = evidence_at([place], rows, ctx.pack, ctx.fs, str(ctx.kb_dir), adapters)
            self.assertEqual((made["locator_json"], made["anchor_json"]), (row["locator_json"], row["anchor_json"]))

    def test_a_place_that_fits_two_versions_asks_which(self) -> None:
        ctx = load_kb_context("examples/town-library/kb", sources="skip")
        rows, adapters, versions = read_rows(ctx.codec, str(ctx.dump_dir)), make_evidence_adapters(ctx.kb_dir), {}
        for row in rows.table("chunk"):
            where = json.loads(row["locator_json"])
            versions.setdefault((row["source"], where["act"], where["article"]), []).append(row)
        first = next(iter(versions.values()))[0]
        where, anchor = json.loads(first["locator_json"]), json.loads(first["anchor_json"])
        rows.upsert("chunk", {
            **first, "chunk_id": "other", "locator_json": json.dumps({**where, "version": "v9"}),
            "anchor_json": json.dumps({**anchor, "version": "v9"})})
        with self.assertRaises(ValueError) as said:
            evidence_at([f"{first['source']}:{where['act']} {where['article']}"], rows, ctx.pack, ctx.fs, str(ctx.kb_dir), adapters)
        self.assertIn("v=v9", str(said.exception))
        self.assertIn(f"v={where['version']}", str(said.exception))

    def test_a_type_or_relation_of_another_pack_names_the_pack(self) -> None:
        kb = self.tmp / "small"
        self.assertEqual(run_script(init.main, "--kb", str(kb), "--pack", "packs/code-repo")[0], 0)
        some = {"origin": "agent", "confidence": "heuristic"}
        for table, row in (
            ("node", {"id": "t", "type": "ticket", "label": "t", "summary": "", "attrs_json": {}, **some}),
            ("edge", {"src": "a", "rel": "blocks", "dst": "b", **some}),
        ):
            code, out, err = run_script(record.main, table, "--json", json.dumps(row), "--kb", str(kb))
            self.assertEqual(code, 1)
            self.assertIn("packs/jira-tickets", err)
            self.assertIn("scripts/pack.py add", err)

    def test_what_cannot_be_cited_says_what_to_write(self) -> None:
        for place, said in (
            ("units:PROJ-101:배경 및 목적", "write 'units:PROJ-101'"), ("units:PROJ-102", "PROJ-101"), ("units:", "names no place"),
        ):
            with self.subTest(place):
                code, out = self.record("req.none", place)
                self.assertNotEqual(code, 0)
                self.assertIn(said, out)
                self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
