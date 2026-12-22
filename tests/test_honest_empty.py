"""Found, nothing and undecided are told apart, and unrelated rows are not offered."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unicodedata
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.gateway import apply_gateway_changes  # noqa: E402
from kagkit.application.missed_uc import KEEP, note_missed  # noqa: E402
from kagkit.domain.alignment import fitting, nearest  # noqa: E402
from kagkit.domain.model import Change, KBConfig  # noqa: E402
from scripts import answer, query  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
SHIP = "rule.cancel_before_ship"


class FittingTest(unittest.TestCase):
    def fit(self, total: int, *held: tuple[int, set[str]], words: int = 0) -> set[str]:
        holders = {f"w{i}": h for i, h in enumerate(held)}
        return fitting([f"w{i}" for i in range(max(words, len(held)))], total, holders, {"a", "b"})

    def test_one_rare_word_is_enough_and_one_common_word_is_not(self) -> None:
        self.assertEqual(self.fit(1000, (3, {"a"}), (600, {"b"}), words=5), {"a"})

    def test_a_row_with_every_word_is_kept_however_common(self) -> None:
        self.assertEqual(self.fit(1000, (900, {"a", "b"})), {"a", "b"})

    def test_a_small_kb_asks_for_less(self) -> None:
        self.assertEqual(self.fit(2, (1, {"a"}), words=4), {"a"})

    def test_nothing_held(self) -> None:
        self.assertEqual(self.fit(0), set())
        self.assertEqual(self.fit(10, (0, set())), set())


class NearestTest(unittest.TestCase):
    def test_words_that_look_alike_come_closest_first(self) -> None:
        self.assertEqual(nearest("환불기한 알려줘", {"환불 기간", "환불", "배송비", "쿠폰"}), ["환불 기간", "환불"])
        self.assertEqual(nearest("주차 등록", {"환불", "쿠폰"}), [])


class HonestEmptyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb, self.store, _ = _shop_kb_copy(self)
        accept_places(self, self.kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        self.missed = self.kb / ".state" / "missed" / "questions.json"

    def ask(self, command, question: str, *more: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([question, "--kb", str(self.kb), *more])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def test_a_question_the_kb_does_not_hold_returns_no_rows(self) -> None:
        shown = self.ask(query, "우주선 연료 어디서 사요?")
        self.assertIn("RESULT nothing", shown)
        self.assertNotIn("  - ", shown)
        packet = json.loads(self.ask(answer, "우주선 연료 어디서 사요?", "--format", "json"))
        self.assertEqual((packet["facts"], packet["result"], packet["near"]), ([], "nothing", []))
        self.assertTrue(packet["warnings"][0].startswith("맞는 기록이 없습니다"), packet["warnings"])
        kept = json.loads(self.missed.read_text(encoding="utf-8"))
        self.assertEqual([(q["question"], q["times"]) for q in kept], [("우주선 연료 어디서 사요?", 2)])
        self.assertEqual((self.missed.parent / ".gitignore").read_text(encoding="utf-8"), "*\n")

    def test_known_words_that_look_alike_are_named(self) -> None:
        packet = json.loads(self.ask(answer, "재환불신청", "--format", "json"))
        self.assertEqual(packet["result"], "nothing")
        self.assertIn("환불", " ".join(packet["near"]))
        self.assertIn(packet["near"][0], packet["warnings"][0])

    def test_a_found_answer_says_what_was_widened_and_is_not_kept(self) -> None:
        shown = self.ask(query, "부분환불은 어떻게 계산해?")
        self.assertIn('searched "부분환불" as ', shown)
        self.assertNotIn("RESULT", shown)
        packet = json.loads(self.ask(answer, "부분환불은 어떻게 계산해?", "--format", "json"))
        self.assertEqual((packet["result"], packet["near"]), ("found", []))
        self.assertEqual(packet["warnings"], [])  # a warning would hide what the grades mean
        self.assertEqual([line.split(":")[0] for line in packet["about"]], ["넓혀 찾은 말", "읽은 원본"])
        self.assertFalse(self.missed.exists())

    def test_korean_in_pieces_is_the_same_question(self) -> None:
        pieces = unicodedata.normalize("NFD", "부분환불은 어떻게 계산해?")
        self.assertIn('searched "부분환불" as ', self.ask(query, pieces))
        self.assertIn("부분환불", self.ask(answer, pieces))

    def test_the_list_can_be_switched_off(self) -> None:
        config = self.kb / "kb.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text + '\nmissed = "off"\n', encoding="utf-8")
        self.assertIn("RESULT nothing", self.ask(query, "우주선 연료"))
        self.assertFalse(self.missed.exists())
        config.write_text(text + '\nmissed = "maybe"\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            LocalFS(ROOT).read_kb_config(str(self.kb))

    def test_an_undecided_row_says_so(self) -> None:
        codec, folder = SqlDumpCodec(), str(self.kb / "dumps")
        rows, done = apply_gateway_changes(codec.read(folder), [
            Change("upsert", "concept", {"key": "undecided", "phrase": "미정", "confidence": "heuristic"}),
            Change("upsert", "node_concept", {"node_id": SHIP, "concept": "undecided", "evidence": "", "confidence": "heuristic"}),
        ], PACK)
        self.assertTrue(done.ok, done.error)
        codec.write(folder, rows)
        shown = self.ask(query, "미정인 것은?")
        self.assertIn("RESULT undecided", shown)
        self.assertRegex(shown, rf"{SHIP} .*\[undecided\]")
        self.assertIn("정해지지 않은", self.ask(answer, "미정인 것은?"))
        self.assertEqual(json.loads(self.ask(answer, "미정인 것은?", "--format", "json"))["result"], "undecided")


class MissedListTest(unittest.TestCase):
    def test_it_stays_short_masks_keys_and_survives_damage(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        fs, clock, cfg = LocalFS(ROOT), FixedClock(datetime(2026, 1, 2, tzinfo=timezone.utc)), KBConfig(pack="p")
        path = Path(folder) / ".state" / "missed" / "questions.json"
        self.assertTrue(note_missed(fs, clock, cfg, folder, "first"))
        fake = "Zk39fQp2" + "LmX7vRt5"
        many = [{"question": f"q{i}", "times": 1, "last": "2026-01-01"} for i in range(KEEP)]
        path.write_text(json.dumps(many), encoding="utf-8")
        note_missed(fs, clock, cfg, folder, f"the api_key = '{fake}'  now")
        kept = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(kept), KEEP)
        self.assertNotIn(fake, kept[-1]["question"])
        path.write_text("{", encoding="utf-8")
        self.assertTrue(note_missed(fs, clock, cfg, folder, "again"))
        self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))), 1)
        self.assertFalse(note_missed(fs, clock, KBConfig(pack="p", cache="null"), folder, "x"))


if __name__ == "__main__":
    unittest.main()
