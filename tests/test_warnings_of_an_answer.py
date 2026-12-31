"""An answer warns about what it shows and counts the rest: no warning is left out without a number."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
from gungye_wiki.domain.model import Source
from scripts import add_source, answer, build, ingest, init
from scripts._wiring import load_kb_context
from tests.test_peers import ROOT, run
from tests.living_codec import read_rows, write_rows

ARTICLES = {1: ("sprocket", "week", "day"), 2: ("flange", "month", "week"), 3: ("gasket", "year", ""), 4: ("washer", "decade", "")}
OF_A_ROW = ("`heuristic` 으로 취급", "대체된 구판 근거")
COUNTED = re.compile(r"^이 답에 나오지 않은 항목의 경고가 (\d+)개 더 있습니다\. 같은 명령에 --all-warnings 를 붙이면 모두 보입니다\.$")


def law(title: str, since: str, version: str, texts: dict[int, str], amends: str = "") -> str:
    head = f"# {title}\neffective_from: {since}\nversion: {version}\n" + (f"amends: {amends}\n" if amends else "")
    return head + "".join(f"\n## 제{n}조 ({ARTICLES[n][0]})\n{text}\n" for n, text in texts.items())


class Depot(unittest.TestCase):
    """Three rows that no review backs as they stand (sprocket, gasket, washer), two pieces of replaced evidence (sprocket, flange)."""

    backed_by_none = ("sprocket", "gasket", "washer")
    replaced = {1: True, 2: True}

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.template = Path(folder.name).resolve()
        kb, rules = cls.template / "kb", cls.template / "rules"
        rules.mkdir()
        old = {n: f"A {name} is counted every {often}." for n, (name, often, _) in ARTICLES.items()}
        (rules / "base.md").write_text(law("Depot rules", "2020-01-01", "v1", old), encoding="utf-8")
        newer = {n: f"A {ARTICLES[n][0]} is counted every {ARTICLES[n][2]}." for n in cls.replaced}
        if newer:
            (rules / "amendment.md").write_text(law("Depot rules amendment", "2025-01-01", "v2", newer, "Depot rules"), encoding="utf-8")
        for command, *args in ((init, "--pack", str(ROOT / "packs/policy-docs"), "--name", "depot", "--visibility", "private"),
                               (add_source, "rules", "../rules", "--kind", "law"), (build,)):
            code, said = run(command, *args, "--kb", str(kb))
            assert code == 0, said
        cls.write_rows(kb, rules)

    @classmethod
    def write_rows(cls, kb: Path, rules: Path) -> None:
        codec, adapter = load_kb_context(str(kb), sources="skip").codec, LawEvidenceAdapter()
        rows = read_rows(codec, str(kb / "dumps"))
        source = Source(name="rules", kind="law", location=str(rules))
        for n, (name, _, _) in ARTICLES.items():
            loc = adapter.parse(f"Depot rules 제{n}조 (effective_from 2020-01-01, v=v1)")
            anchor = adapter.anchor(source, loc)
            rows.upsert("node", {"id": f"art.{name}", "type": "article", "label": name, "summary": f"{name} counting", "attrs_json": json.dumps({"number": str(n)}),
                                 "origin": "agent", "confidence": "confirmed" if name in cls.backed_by_none else "heuristic"})
            rows.upsert("evidence", {"row_key": f"node:art.{name}", "seq": 1, "kind": "law", "source": "rules", "locator_json": loc.to_json(), "anchor_json": anchor.to_json()})
        assert write_rows(codec, str(kb / "dumps"), rows) == ()

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        shutil.copytree(self.template, folder.name, dirs_exist_ok=True)
        self.kb = Path(folder.name).resolve() / "kb"

    def packet(self, question: str, *args: str) -> dict:
        code, said = run(answer, question, "--kb", str(self.kb), "--format", "json", *args)
        self.assertEqual(code, 0, said)
        return json.loads(said[said.index("{"):])

    def about_rows(self, packet: dict) -> list[str]:
        return [w for w in packet["warnings"] if any(part in w for part in OF_A_ROW)]

    def counted(self, packet: dict) -> list[int]:
        return [int(m[1]) for w in packet["warnings"] if (m := COUNTED.match(w))]


class TestWarningsOfAnAnswer(Depot):
    def test_the_row_asked_for_has_its_warnings_and_the_rest_is_counted(self) -> None:
        packet = self.packet("sprocket")
        self.assertEqual(len(self.about_rows(packet)), 2, packet["warnings"])
        self.assertTrue(all("art.sprocket" in w for w in self.about_rows(packet)))
        self.assertEqual(self.counted(packet), [3])

    def test_all_warnings_writes_every_one_and_no_number(self) -> None:
        packet = self.packet("sprocket", "--all-warnings")
        self.assertEqual(len(self.about_rows(packet)), 5, packet["warnings"])
        self.assertEqual(self.counted(packet), [])

    def test_the_numbers_agree(self) -> None:
        for question, *args in (("sprocket",), ("zeppelin",), ("sprocket", "--include-stale")):
            with self.subTest(question=question, args=args):
                packet, whole = self.packet(question, *args), self.about_rows(self.packet(question, *args, "--all-warnings"))
                mine = self.about_rows(packet)
                self.assertLessEqual(set(mine), set(whole))
                self.assertEqual(len(mine) + sum(self.counted(packet)), len(whole))
                self.assertEqual(len(whole), 5)

    def test_the_text_of_the_answer_names_the_number_and_the_command(self) -> None:
        code, said = run(answer, "sprocket", "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.assertIn("- 이 답에 나오지 않은 항목의 경고가 3개 더 있습니다. 같은 명령에 --all-warnings 를 붙이면 모두 보입니다.", said.splitlines())


class TestNothingToWarnAbout(Depot):
    backed_by_none = ()
    replaced = {}

    def test_no_line_with_a_number(self) -> None:
        packet = self.packet("sprocket")
        self.assertEqual((self.about_rows(packet), self.counted(packet)), ([], []))


class TestShownBesideTheRows(Depot):
    """A passage and a relation on a written line are part of the answer as a row is."""

    def test_a_passage_that_is_shown_has_its_warning(self) -> None:
        (self.kb.parent / "rules" / "extra.md").write_text("# Yard rules\neffective_from: 2020-01-01\nversion: v1\n\n## 제9조 (zeppelin)\nA zeppelin is tied down.\n", encoding="utf-8")
        for script in (ingest, build):
            code, said = run(script, "--kb", str(self.kb))
            self.assertEqual(code, 0, said)
        (self.kb.parent / "rules" / "extra2.md").write_text("# Yard rules amendment\neffective_from: 2025-01-01\nversion: v2\namends: Yard rules\n\n## 제9조 (zeppelin)\nBallast stays in the shed.\n", encoding="utf-8")
        packet = self.packet("zeppelin tied down")
        chunks = [f["id"] for f in packet["facts"] if f["type"] == "chunk"]
        self.assertTrue(chunks, packet["facts"])
        self.assertTrue(any(f"`{chunks[0]}#0`" in w for w in packet["warnings"]), packet["warnings"])


class TestRelationsOfTheNameAsked(Depot):
    """The relations of a name are all listed, also those that are beyond the rows of the search."""

    backed_by_none = ()
    replaced = {}
    parts = 260

    @classmethod
    def write_rows(cls, kb: Path, rules: Path) -> None:
        super().write_rows(kb, rules)
        codec, adapter = load_kb_context(str(kb), sources="skip").codec, LawEvidenceAdapter()
        rows = read_rows(codec, str(kb / "dumps"))
        loc = adapter.parse("Depot rules 제3조 (effective_from 2020-01-01, v=v1)")
        proof = {"kind": "law", "source": "rules", "locator_json": loc.to_json(), "anchor_json": adapter.anchor(Source(name="rules", kind="law", location=str(rules)), loc).to_json()}
        rows.upsert("node", {"id": "reg.depot", "type": "regulation", "label": "depot", "summary": "depot", "attrs_json": json.dumps({"effective_from": "2020-01-01"}),
                             "origin": "agent", "confidence": "heuristic"})
        rows.upsert("evidence", {**proof, "row_key": "node:reg.depot", "seq": 1})
        for n in range(cls.parts):
            part = f"art.part{n:03d}"
            rows.upsert("node", {"id": part, "type": "article", "label": part, "summary": "part", "attrs_json": json.dumps({"number": "3"}), "origin": "agent", "confidence": "heuristic"})
            rows.upsert("evidence", {**proof, "row_key": f"node:{part}", "seq": 1})
            rows.upsert("edge", {"src": "reg.depot", "rel": "contains", "dst": part, "origin": "agent", "confidence": "confirmed"})
            rows.upsert("evidence", {**proof, "row_key": f"edge:reg.depot|contains|{part}", "seq": 1})
        assert write_rows(codec, str(kb / "dumps"), rows) == ()

    def test_a_relation_on_a_line_has_its_warning_and_the_numbers_agree(self) -> None:
        packet, whole = self.packet("reg.depot"), self.about_rows(self.packet("reg.depot", "--all-warnings"))
        listed = [item["id"] for one in packet["relations"] for group in one["groups"] for item in group["items"]]
        self.assertEqual(len(listed), self.parts)
        mine = self.about_rows(packet)
        self.assertEqual([part for part in listed if not any(f"|{part}`" in w for w in mine)], [])
        self.assertEqual(len(mine) + sum(self.counted(packet)), len(whole))
