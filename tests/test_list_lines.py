"""One item of a list is one block with its line: only where a pack asks for it, and nothing else moves by a byte."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter, DocLinesAdapter  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.ingest_uc import chunk_rows  # noqa: E402
from kagkit.domain.answer_schema import extract_version_and_locator  # noqa: E402
from kagkit.domain.chunking import chunk_list_lines, chunk_markdown_sections  # noqa: E402
from kagkit.domain.model import Anchor, DriftStatus, Locator, Rows, Source  # noqa: E402
from kagkit.domain.pack_schema import lint_pack  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402

PACKS = ROOT / "packs"
DAY = "2026-12-14.md"
LOG = """# 2026-12-14

## 한 일
- [shop] 환불 기한 계산을 고침 ^a001
- [shop] 주문 화면 글자 크기를 맞춤 ^a002
- [library] 연체 알림 문구를 바꿈 ^a003

## 답 대기
- [shop] 부분 환불도 받나? ^b001
- [library] 휴관일은 언제 정하나? ^b002
- [library] 새 서가 번호는? ^b003
"""


def cut(text: str) -> list[tuple[int, int, str, str]]:
    return [(c.locator["line"], c.locator.get("line_end", c.locator["line"]), c.locator["section"].rpartition(" > ")[2], c.text)
            for c in chunk_list_lines("log", DAY, text)]


class TestTheCutting(unittest.TestCase):
    def test_six_lines_give_six_blocks_with_their_lines(self) -> None:
        found = cut(LOG)
        self.assertEqual([(a, b, s) for a, b, s, _ in found], [
            (4, 4, "한 일"), (5, 5, "한 일"), (6, 6, "한 일"), (9, 9, "답 대기"), (10, 10, "답 대기"), (11, 11, "답 대기")])
        lines = LOG.split("\n")
        for first, _, _, text in found:
            self.assertEqual(text, lines[first - 1])

    def test_what_is_written_below_an_item_belongs_to_it(self) -> None:
        text = "- one\n  more of one\n  - a detail\n- two\nstill two\n\nplain text\nof two lines\n1. first\n2) second\n"
        self.assertEqual([(a, b, t.split("\n")[0]) for a, b, _, t in cut(text)], [
            (1, 3, "- one"), (4, 5, "- two"), (7, 8, "plain text"), (9, 9, "1. first"), (10, 10, "2) second")])

    def test_a_heading_stands_below_the_bigger_ones_only(self) -> None:
        text = "## A\n- a\n## B\n- b\n#### C\n- c\n### D\n- d\n# E\n- e\n"
        self.assertEqual([c.locator["section"] for c in chunk_list_lines("log", DAY, text)], ["A", "B", "B > C", "B > D", "E"])

    def test_code_is_not_a_list(self) -> None:
        text = "- one\n```\n- no item\n# no heading\n\n- none either\n```\n- two\n"
        self.assertEqual([(a, b) for a, b, _, _ in cut(text)], [(1, 7), (8, 8)])

    def test_line_ends_and_a_mark_at_the_start_change_nothing(self) -> None:
        for other in (LOG.replace("\n", "\r\n"), "\ufeff" + LOG, LOG.rstrip("\n")):
            self.assertEqual(cut(other), cut(LOG))
        self.assertEqual(cut("\ufeff## 한 일\n- a\n"), [(2, 2, "한 일", "- a")])

    def test_the_name_of_a_block_does_not_depend_on_its_line(self) -> None:
        moved = LOG.replace("## 한 일\n", "## 한 일\n- [shop] 새 줄 ^a000\n")
        before, after = ({c.chunk_id for c in chunk_list_lines("log", DAY, t)} for t in (LOG, moved))
        self.assertEqual(len(before), 6)
        self.assertLess(before, after)


class TestTheEvidence(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.adapter, self.src = DocLinesAdapter(), Source("log", "log", str(self.folder))
        self.write(LOG)
        self.place = self.adapter.parse(f"{DAY}#2026-12-14 > 한 일:5")
        self.anchor = self.adapter.anchor(self.src, self.place)

    def write(self, text: str) -> None:
        (self.folder / DAY).write_text(text, encoding="utf-8", newline="")

    def test_editing_a_neighbour_leaves_the_line_cited(self) -> None:
        self.assertEqual(self.adapter.is_current(self.src, self.place, self.anchor).status, DriftStatus.SAME)
        self.write(LOG.replace("환불 기한 계산을 고침", "환불 기한 계산을 다시 고침"))
        self.assertEqual(self.adapter.is_current(self.src, self.place, self.anchor).status, DriftStatus.SAME)

    def test_a_line_that_moved_is_found_and_read_where_it_is_now(self) -> None:
        self.write(LOG.replace("## 한 일\n", "## 한 일\n- [shop] 새 줄 ^a000\n"))
        found = self.adapter.is_current(self.src, self.place, self.anchor)
        self.assertEqual((found.status, found.new_locator.data["line"]), (DriftStatus.MOVED, 6))
        self.assertIn("^a002", self.adapter.read(self.src, self.place, self.anchor))

    def test_changed_removed_or_below_another_heading(self) -> None:
        line = "- [shop] 주문 화면 글자 크기를 맞춤 ^a002\n"
        for text in (LOG.replace("글자 크기를", "단추 크기를"), LOG.replace(line, ""), LOG.replace(line, "") + line):
            self.write(text)
            self.assertEqual(self.adapter.is_current(self.src, self.place, self.anchor).status, DriftStatus.CHANGED)
        (self.folder / DAY).unlink()
        self.assertEqual(self.adapter.is_current(self.src, self.place, self.anchor).status, DriftStatus.GONE)

    def test_servable_only_as_a_line(self) -> None:
        self.assertTrue(self.adapter.is_servable(self.src, self.anchor))
        self.assertFalse(DocEvidenceAdapter().is_servable(self.src, self.anchor))

    def test_an_answer_names_file_heading_and_line(self) -> None:
        where, version = extract_version_and_locator("doc_lines", self.place.data, self.anchor.data)
        self.assertEqual(where, f"{DAY}#2026-12-14 > 한 일:5")
        self.assertTrue(version.startswith("sha:"))
        self.assertTrue(self.adapter.format(self.place, self.anchor).startswith(where + "@"))


class TestNothingElseMoves(unittest.TestCase):
    def test_the_old_cutting_of_a_list_is_as_it_was(self) -> None:
        # Written out from the version before this cutting existed (679b224).
        text = "# Guide\n\n- one\n- two\n\n1. three\ntext\n"
        self.assertEqual([(c.chunk_id, json.dumps(c.locator, sort_keys=True), c.text) for c in chunk_markdown_sections("docs", "g.md", text)], GOLDEN)

    def test_only_the_work_log_asks_for_it(self) -> None:
        asks = {p.name for p in PACKS.iterdir() if p.is_dir() for c in TomlPackLoader().load(str(p)).chunkers if c.strategy == "list_lines"}
        self.assertEqual(asks, {"work-log"})

    def test_the_examples_are_cut_as_they_are_stored(self) -> None:
        looked_at = 0
        for name in ("shop", "town-library"):
            ctx = load_kb_context(ROOT / "examples" / name / "kb")
            rows = ctx.codec.read(str(ctx.dump_dir))
            for source in rows.table("source"):
                if ctx.pack.evidence_kinds[source["kind"]].adapter == "code":
                    continue
                again, done = chunk_rows(
                    ctx.fs, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir), rows, kb_dir=str(ctx.kb_dir),
                    source_filter=str(source["name"]), only_if_changed=True)
                self.assertEqual((done.ok, done.errors), (True, []))
                self.assertIs(again, rows, source["name"])
                looked_at += sum(c["source"] == source["name"] for c in rows.table("chunk"))
        self.assertGreater(looked_at, 0)


class TestThePack(unittest.TestCase):
    def test_the_shipped_pack_is_sound(self) -> None:
        self.assertEqual(lint_pack(TomlPackLoader().load(str(PACKS / "work-log"))), [])

    def test_cutting_and_evidence_go_together(self) -> None:
        for file, old, new in (("extract.toml", "list_lines", "markdown_sections"), ("evidence.toml", '"doc_lines"', '"doc"')):
            with self.subTest(file), tempfile.TemporaryDirectory() as tmp:
                pack = Path(tmp) / "work-log"
                shutil.copytree(PACKS / "work-log", pack)
                path = pack / file
                text = path.read_text(encoding="utf-8")
                self.assertEqual(text.count(old), 1)
                path.write_text(text.replace(old, new), encoding="utf-8")
                self.assertIn("list_lines", " ".join(lint_pack(TomlPackLoader().load(str(pack)))))

    def test_ingest_cuts_by_the_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "log").mkdir()
            (Path(tmp) / "log" / DAY).write_text(LOG, encoding="utf-8")
            rows = Rows.empty()
            rows.upsert("source", {"name": "log", "kind": "log", "location": "log", "main_branch": None, "settings_json": "{}"})
            rows, done = chunk_rows(
                LocalFS(ROOT), TomlPackLoader().load(str(PACKS / "work-log")), make_vcs_by_kind(), make_evidence_adapters(Path(tmp)), rows, kb_dir=tmp)
            self.assertEqual((done.ok, done.chunks_written), (True, 6), done.errors)
            adapter, src = DocLinesAdapter(), Source("log", "log", str(Path(tmp) / "log"))
            for chunk in rows.table("chunk"):
                place, anchor = Locator("doc_lines", json.loads(chunk["locator_json"])), Anchor("doc_lines", json.loads(chunk["anchor_json"]))
                self.assertEqual(adapter.is_current(src, place, anchor).status, DriftStatus.SAME)
                self.assertEqual(adapter.read(src, place, anchor), chunk["text"])


GOLDEN = [
    ('chk.8e2ecacf9a252d24', '{"doc_id": "g.md", "paragraph": 1, "section": "Guide"}', '- one\n- two'),
    ('chk.bcff662d1a6b8317', '{"doc_id": "g.md", "paragraph": 2, "section": "Guide"}', '1. three\ntext'),
]

if __name__ == "__main__":
    unittest.main()
