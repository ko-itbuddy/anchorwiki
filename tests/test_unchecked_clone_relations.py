"""A checkout without source folders can list stored relations with their status."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401
from scripts import add_source, answer, build, ddl, extract, fetch, init
from tests.living_codec import WikiCodec
from tests.test_map_kb import commit, git, run

ROOT = Path(__file__).resolve().parents[1]
WRITER = "fn.parcel-api/parcel.py::record_parcel"
CALLER = "fn.parcel-api/parcel.py::receive_parcel"
TABLE = "table.parcel-db/public/parcel_log"
QUESTION = "who writes parcel_log"


class UncheckedCloneRelationsTest(unittest.TestCase):
    def script(self, script, kb: Path, *args: str) -> str:
        code, out, err = run(script.main, "--kb", str(kb), *args)
        self.assertEqual(code, 0, out + err)
        return out

    def make_wiki(self, root: Path) -> Path:
        kb = root / "wiki" / "kb"
        self.script(init, kb, "--pack", str(ROOT / "packs" / "code-repo"))
        for name, file, body in (
            ("parcel-api", "parcel.py", 'def record_parcel(db):\n    db.execute("INSERT INTO parcel_log VALUES (1)")\n'
             "\ndef receive_parcel(db):\n    record_parcel(db)\n"),
            ("parcel-db", "V1__start.sql", "CREATE TABLE parcel_log (id bigserial PRIMARY KEY);\n"),
        ):
            source = kb.parent / "src" / name
            source.mkdir(parents=True)
            git(source, "init", "-b", "main")
            commit(source, {file: body})
            settings = {"ddl": {"dialect": "postgres", "schema": "public"}} if name == "parcel-db" else {}
            self.script(add_source, kb, name, f"../src/{name}", "--kind", "code", "--branch", "main",
                        "--settings", json.dumps(settings))
        self.script(fetch, kb)
        self.script(extract, kb)
        drawn = self.script(ddl, kb)
        codec, dumps = WikiCodec(), str(kb / "dumps")
        rows = codec.read(dumps)
        self.assertIn(TABLE, {row["id"] for row in rows.table("node")}, drawn)
        writer_proof, = [row for row in rows.table("evidence") if row["row_key"] == f"node:{WRITER}"]
        caller_proof, = [row for row in rows.table("evidence") if row["row_key"] == f"node:{CALLER}"]
        rows.upsert("edge", dict(src=WRITER, rel="creates", dst=TABLE, origin="extract", confidence="heuristic"))
        rows.upsert("evidence", {**writer_proof, "row_key": f"edge:{WRITER}|creates|{TABLE}"})
        rows.upsert("edge", dict(src=CALLER, rel="calls", dst=WRITER, origin="extract", confidence="heuristic"))
        rows.upsert("evidence", {**caller_proof, "row_key": f"edge:{CALLER}|calls|{WRITER}"})
        codec.write(dumps, rows)
        return kb

    def creates(self, kb: Path, *args: str) -> dict:
        packet = json.loads(self.script(answer, kb, QUESTION, "--format", "json", *args))
        self.assertNotIn("parcel_log", packet["missing"])
        table, = [one for one in packet["relations"] if one["id"] == TABLE]
        group, = [g for g in table["groups"] if g["rel"] == "creates"]
        return group

    def test_saved_relation_is_listed_with_status_until_the_original_returns(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        original = self.make_wiki(root)
        clone = root / "clone" / "kb"
        shutil.copytree(original, clone, ignore=tests.AS_IN_GIT)
        self.script(build, clone)
        for args in ((), ("--all-rows",)):
            with self.subTest(args=args):
                group = self.creates(clone, *args)
                self.assertEqual((group["shown"], group["total"]), (1, 1))
                item, = group["items"]
                self.assertEqual((item["id"], item["status"]), (WRITER, "unchecked"))
        markdown = self.script(answer, clone, QUESTION)
        self.assertTrue(any(WRITER in line and "원본 미확인" in line for line in markdown.splitlines()), markdown)
        self.assertNotIn("이 지식 베이스에 없는 낱말:", markdown)

        shutil.copytree(original.parent / "src", clone.parent / "src")
        group = self.creates(clone)
        self.assertEqual((group["shown"], group["total"]), (1, 1))
        item, = group["items"]
        self.assertNotIn("status", item)

    def test_impact_does_not_follow_an_unchecked_relation_to_a_second_hop(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        original = self.make_wiki(root)
        clone = root / "clone" / "kb"
        shutil.copytree(original, clone, ignore=tests.AS_IN_GIT)
        question = "what should I look at before I change parcel_log?"

        for kb, checked in ((original, True), (clone, False)):
            with self.subTest(checked=checked):
                self.script(build, kb)
                packet = json.loads(self.script(answer, kb, question, "--format", "json"))
                table, = [one for one in packet["relations"] if one["id"] == TABLE]
                group, = [g for g in table["groups"] if g["rel"] == "creates"]
                item, = group["items"]
                self.assertEqual(item["id"], WRITER)
                if checked:
                    self.assertTrue(item["look"])
                    calls, = [g for g in table["look"]["further"] if g["rel"] == "calls"]
                    self.assertIn((CALLER, WRITER), [(i["id"], i["via"]) for i in calls["items"]])
                else:
                    self.assertEqual(item["status"], "unchecked")
                    self.assertNotIn("look", item)
                    self.assertEqual(table["look"]["further"], [])


if __name__ == "__main__":
    unittest.main()
