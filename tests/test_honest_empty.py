"""Found, nothing and undecided are told apart, and unrelated rows are not offered."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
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

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.application.gateway import apply_gateway_changes  # noqa: E402
from gungye_wiki.application.missed_uc import KEEP, note_missed  # noqa: E402
from gungye_wiki.domain.alignment import content_words, forms, judge, names_in, nearest, shared_pairs, telling  # noqa: E402
from gungye_wiki.domain.model import Change, KBConfig, Rows  # noqa: E402
from scripts import answer, query  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
SHIP, GIFT = "rule.cancel_before_ship", "decision.gift_wrap"


class TellingTest(unittest.TestCase):
    def test_words_that_carry_a_question_name_no_subject(self) -> None:
        for question, wanted in (
            ("나무소프트에서 무슨 일을 했어?", ["나무소프트"]), ("환불 관련해서 알려 줘", ["환불"]), ("what did I do at Namusoft?", ["namusoft"]),
            ("할 일 목록", ["목록"]), ("일은 있어?", []), ("하네스 일정", ["하네스", "일정"]), ("건물 있는 곳", ["건물", "곳"]),
        ):
            with self.subTest(question):
                self.assertEqual(telling(content_words(question)), wanted)


    def test_a_name_that_begins_like_such_a_word_is_a_name(self) -> None:
        for name in ("없는회사", "있는그대로", "알려줌컴퍼니", "했다상회", "됐나요식당", "돼지고기", "돼지", "있다컴퍼니", "없음연구소", "있어빌리티"):
            for particle in ("에서", "에게", "은", ""):
                with self.subTest(name + particle):
                    self.assertTrue(telling(content_words(f"{name}{particle} 무슨 일을 했어?")))

    def test_the_forms_of_these_words_name_nothing(self) -> None:
        for word in (
            "있나요 있어 있어요 있는 있는지 있는데 있었는데 있었던 있을까요 있다고 있으면 있으니까 있습니까 있던가요 있으세요 있으신가요 있다가 있거든요 있잖아요 있음 있기 있네요 있죠 있는데도 "
            "있는거 있는것은 있을때 있었을까 있었다면 있었습니다 있더라고요 있을지도 있었는지를 있는가 있도록 있게 "
            "없어 없는 없이 없나요 없던걸로 없으면 없었던 없어서 없다면 없습니다만 없애는 없앴어 없어진 없어졌어요 없을텐데 없냐고 "
            "했어 했어요 했나요 했는지 했던 했더라 했지 했다고 했는데요 했었지 했을까 했습니까 했으면 했다가 했을때 했더니 했네 했고 했니 했음 "
            "됐어요 됐는데 됐나 됐다 됐을까요 됐으면 됐는지 됐던 됐습니다 돼 돼요 돼서 돼도 돼야 돼야만 돼야지 돼있어 돼있는 돼있나요 돼버렸어 "
            "알려 알려줘 알려줘요 알려주세요 알려줄래 알려줄래요 알려주실래요 알려주시겠어요 알려주는 알려주고 알려줬어 알려준 알려진 알려졌어 알려달라고 알려드려요 알려주나요 알려주면 알려줌 알려줬던"
        ).split():
            with self.subTest(word):
                self.assertEqual(telling(content_words(word)), [])

    def test_a_noun_before_such_a_particle_is_a_name_however_it_ends(self) -> None:
        for question, wanted in (
            ("하나투어에서 무슨 일을 했어?", ["하나투어"]), ("하나투어에서는 뭐 했어", ["하나투어"]), ("하늘여행사로부터 온 메일", []), ("모두의마을에게 보낸 것", ["모두의마을"]),
            ("푸른은행에서 무슨 일을 했어?", ["푸른은행"]), ("있는그대로에서 무슨 일을 했어?", ["있는그대로"]), ("없는회사에서 무슨 일을 했어?", ["없는회사"]),
            ("알려줌컴퍼니에서 뭐 했어?", ["알려줌컴퍼니"]), ("어디에서 하나요", []), ("그쪽에서 언제 해요", []), ("들어오면 알려 줘", []), ("있는데에서 봤어", []),
        ):
            with self.subTest(question):
                self.assertEqual(names_in(question), wanted)

    def test_what_looks_like_a_name(self) -> None:
        for question, wanted in (
            ("가나다상사 환불 기간은 며칠이야?", ["가나다상사"]), ("별빛상회에서 무슨 일이 있었는지 알려 줘", ["별빛상회"]), ("카카오페이로 되나요", ["카카오페이"]),
            ("Elasticsearch 색인은 얼마마다 만들어?", ["Elasticsearch"]), ("What did we do with Kubernetes on this crawler?", ["Kubernetes"]),
            ("How does 되돌리기 work here?", []), ("물건이 들어오면 처음에 어떻게 해야 하나요", []), ("환불했던 주문", []),
        ):
            with self.subTest(question):
                self.assertEqual(names_in(question), wanted)
        self.assertIn("정산배치", forms("정산배치들"))
        self.assertIn("refund", forms("refunds"))


class JudgeTest(unittest.TestCase):
    def judged(self, *args, **more) -> set[str]:
        strong, self.weak = judge(*args, **more)
        return set(strong)

    def fit(self, total: int, *held: tuple[int, set[str]], words: int = 0) -> set[str]:
        holders = {f"w{i}": [h] for i, h in enumerate(held)}
        return self.judged([f"w{i}" for i in range(max(words, len(held)))], total, holders, {"a", "b"})

    def test_one_rare_word_is_enough_and_one_common_word_is_not(self) -> None:
        self.assertEqual(self.fit(1000, (3, {"a"}), words=5), {"a"})
        self.assertEqual(self.fit(1000, (600, {"b"}), words=5), set())

    def test_of_a_longer_question_one_word_is_weak_when_the_kb_knows_others(self) -> None:
        self.assertEqual(self.fit(1000, (3, {"a"}), (600, {"b"}), words=5), set())
        self.assertEqual(self.weak, {"a": ["w0"], "b": ["w1"]})
        self.assertEqual(self.judged(["x", "y", "z"], 1000, {"x": [(3, {"a"})], "y": [(3, set())]}, {"a"}, both=False), {"a"})

    def test_less_than_half_of_what_the_kb_knows_is_weak(self) -> None:
        held = {"p": [(3, {"a", "b"})], "q": [(3, {"a", "b"})], "r": [(3, {"a"})], "s": [(3, {"a"})], "t": [(3, {"a"})]}
        self.assertEqual(self.judged(list("pqrst"), 1000, held, {"a", "b"}), {"a"})
        self.assertEqual(self.weak, {"b": ["p", "q"]})
        self.assertEqual(self.judged(list("pqrst"), 1000, held, {"a", "b"}, {"b"}), {"a", "b"})  # a concept names it

    def test_a_row_with_every_word_is_kept_however_common(self) -> None:
        self.assertEqual(self.fit(1000, (900, {"a", "b"})), {"a", "b"})

    def test_one_word_of_a_longer_question_is_weak_unless_it_is_really_rare(self) -> None:
        self.assertEqual(self.fit(40, (6, {"a"}), words=4), set())
        self.assertEqual(self.weak, {"a": ["w0"]})
        self.assertEqual(self.fit(40, (1, {"a"}), words=4), {"a"})
        self.assertEqual(self.fit(40, (6, {"a"}), (6, {"a"}), words=4), {"a"})

    def test_a_row_of_a_named_concept_is_weak_and_not_gone(self) -> None:
        self.assertEqual(self.judged(["x", "y", "z"], 40, {"x": [(30, {"a", "b"})]}, {"a", "b"}, {"a"}), set())
        self.assertEqual(self.weak, {"a": ["x"]})

    def test_of_two_words_the_rare_one_alone_is_weak_and_so_is_the_common_one(self) -> None:
        self.assertEqual(self.fit(40, (1, {"a"}), (30, {"b"})), set())
        self.assertEqual(self.weak, {"a": ["w0"], "b": ["w1"]})
        self.assertEqual(self.fit(40, (1, {"a"}), words=2), set())
        self.assertEqual(self.judged(["x", "y"], 40, {"x": [(1, {"a"})]}, {"a"}, both=False), {"a"})

    def test_a_row_with_both_words_leaves_the_others_as_they_were(self) -> None:
        self.assertEqual(self.judged(["x", "y"], 40, {"x": [(2, {"a", "b"})], "y": [(30, {"a", "c"})]}, {"a", "b", "c"}), {"a", "b"})
        self.assertEqual(self.weak, {})

    def test_one_of_two_words_is_enough_when_a_concept_names_the_row(self) -> None:
        self.assertEqual(self.judged(["x", "y"], 40, {"x": [(2, {"a", "b"})]}, {"a", "b"}, {"a"}), {"a"})
        self.assertEqual(self.weak, {"b": ["x"]})

    def test_a_small_kb_asks_for_less(self) -> None:
        self.assertEqual(self.fit(2, (1, {"a"}), words=4), {"a"})

    def test_nothing_held(self) -> None:
        self.assertEqual(self.fit(0), set())
        self.assertEqual(self.fit(10, (0, set())), set())


class NearestTest(unittest.TestCase):
    def test_words_that_look_alike_come_closest_first(self) -> None:
        self.assertEqual(self.near("환불기한 알려줘", "환불 기간", "환불", "배송비", "쿠폰"), ["환불 기간", "환불"])
        self.assertEqual(self.near("주차 등록", "환불", "쿠폰"), [])

    def test_a_typing_mistake_in_any_place(self) -> None:
        words = ["refund_order", "cancel_order", "shipping fee", "Coupon", "환불 기간", "배송비", "회원 등급", "대출 기간", "a", "환"]
        for asked, meant in (
            ("xefund_order", "refund_order"), ("refudn_order", "refund_order"), ("cancle_order", "cancel_order"), ("shiping", "shipping fee"),
            ("cuopon", "Coupon"), ("한불기간", "환불 기간"), ("배송미", "배송비"), ("회원등굽", "회원 등급"), ("배숑비", ""), ("대츌 기간", ""),
        ):
            with self.subTest(asked):
                found = self.near(asked, *words)
                self.assertEqual(found, by_all_words(asked, words))
                if meant:
                    self.assertEqual(found[0], meant)

    def near(self, question: str, *words: str) -> list[str]:
        """Through a store that holds rows of these names."""
        rows = Rows.empty()
        for at, word in enumerate(words):
            rows.upsert("node", dict(id=f"n{at}", type="function", label=word, summary="", attrs_json=json.dumps({"path": "a.py", "symbol": "a"}), origin="agent", confidence="heuristic"))
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteStore(str(Path(tmp) / "kb.db"))
            store.rebuild(rows, TomlPackLoader().load(str(ROOT / "packs" / "code-repo")), "x")
            return nearest(question, store.sharing)


def by_all_words(question: str, words: list[str]) -> list[str]:
    """What a comparison with every known word finds."""
    score = {}
    for word in words:
        mine = shared_pairs(word)
        best = max((2 * len(mine & p) / (len(mine) + len(p)) for p in map(shared_pairs, content_words(question)) if p), default=0.0)
        if mine and best >= 0.3:
            score[word] = best
    return sorted(score, key=lambda w: (-score[w], len(w), w))[:5]


class HonestEmptyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb, self.store, _ = _shop_kb_copy(self)
        accept_places(self, self.kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        config = self.kb / "kb.toml"
        config.write_text('missed = "on"\n' + config.read_text(encoding="utf-8"), encoding="utf-8")
        self.missed = self.kb.resolve() / ".state" / "missed" / "questions.json"

    def ask(self, command, question: str, *more: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([question, "--kb", str(self.kb), *more])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def test_a_question_the_kb_does_not_hold_returns_no_rows(self) -> None:
        shown = self.ask(query, "우주선 연료 어디서 사요?")
        self.assertIn(f"kept this question in {self.missed}", shown)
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
        self.assertEqual([line.split(":")[0] for line in packet["about"]], ["넓혀 찾은 말", "질문에 덜 맞아 뺀 행", "읽은 원본"])
        self.assertFalse(self.missed.exists())

    def test_korean_in_pieces_is_the_same_question(self) -> None:
        pieces = unicodedata.normalize("NFD", "부분환불은 어떻게 계산해?")
        self.assertIn('searched "부분환불" as ', self.ask(query, pieces))
        self.assertIn("부분환불", self.ask(answer, pieces))

    def test_the_list_is_off_unless_it_is_switched_on(self) -> None:
        config = self.kb / "kb.toml"
        text = config.read_text(encoding="utf-8").replace('missed = "on"\n', "")
        for line in ("", 'missed = "off"\n'):
            config.write_text(line + text, encoding="utf-8")
            shown = self.ask(query, "우주선 연료")
            self.assertIn("RESULT nothing", shown)
            self.assertNotIn("kept this question", shown)
            self.assertFalse(self.missed.exists())
        config.write_text('missed = "maybe"\n' + text, encoding="utf-8")
        with self.assertRaises(ValueError):
            LocalFS(ROOT).read_kb_config(str(self.kb))

    def test_one_shared_word_is_not_an_answer(self) -> None:
        shown = self.ask(query, "주문 점심 메뉴 추천")
        self.assertIn("RESULT weak", shown)
        self.assertRegex(shown, r"left out: \d+ weaker match")
        rows = [line for line in shown.splitlines() if re.match(r"  - \[\w+", line)]
        self.assertTrue(rows)
        self.assertEqual([line for line in rows if "[weak" not in line], [])
        packet = json.loads(self.ask(answer, "주문 점심 메뉴 추천", "--format", "json"))
        self.assertEqual(packet["result"], "weak")
        self.assertGreater(packet["left_out"], 0)
        self.assertTrue(packet["facts"] and all(f["weak"] for f in packet["facts"]))
        self.assertIn("**[weak", self.ask(answer, "주문 점심 메뉴 추천"))

    def test_an_undecided_row_says_so(self) -> None:
        codec, folder = WikiCodec(), str(self.kb / "dumps")
        rows, done = apply_gateway_changes(codec.read(folder), [
            Change("upsert", "node", {
                "id": GIFT, "type": "decision", "label": "선물 포장비 미정", "summary": "", "origin": "agent", "confidence": "heuristic",
                "attrs_json": json.dumps({"state": "open", "question": "포장비는 누가 내나?", "owner": "재무 담당", "default": "none"}),
            }),
        ], PACK, faults_of)
        self.assertTrue(done.ok, done.error)
        codec.write(folder, rows)
        shown = self.ask(query, "선물 포장비는?")
        self.assertIn("RESULT undecided", shown)
        self.assertRegex(shown, rf"{GIFT} .*\[undecided\]")
        self.assertIn("정해지지 않은", self.ask(answer, "선물 포장비는?"))
        self.assertEqual(json.loads(self.ask(answer, "선물 포장비는?", "--format", "json"))["result"], "undecided")
        # Also when another row comes first, and each row for itself.
        packet = json.loads(self.ask(answer, "부분 환불하고 선물 포장비", "--format", "json"))
        self.assertEqual(packet["undecided"], [GIFT])
        self.assertEqual({f["id"] for f in packet["facts"] if (f["decision"] or {}).get("state") == "open"}, {GIFT})


class MissedListTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.folder) / ".state" / "missed" / "questions.json"

    def note(self, question: str, **config: object) -> str:
        cfg = KBConfig(pack="p", **{"missed": True, **config})
        return note_missed(LocalFS(ROOT), FixedClock(datetime(2026, 1, 2, tzinfo=timezone.utc)), cfg, self.folder, question)

    def kept(self) -> dict[str, int]:
        return {q["question"]: q["times"] for q in json.loads(self.path.read_text(encoding="utf-8"))}

    def test_it_stays_short_and_is_off_by_default(self) -> None:
        self.assertEqual((self.note("x", missed=False), self.note("x", cache="null")), ("", ""))
        self.assertFalse(KBConfig(pack="p").missed)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.note("first"), str(self.path))
        self.path.write_text(json.dumps([{"question": f"q{i}", "times": 1, "last": "2026-01-01"} for i in range(KEEP)]), encoding="utf-8")
        self.note("again")
        self.assertEqual(len(self.kept()), KEEP)

    def test_what_is_masked_and_what_is_not(self) -> None:
        """The words in design.md and in kb.toml's description say no more than this."""
        masked = ("AKIA" + "ABCDEFGHIJKLMNOP", "ghp_" + "a1B2" * 9, "https://u:" + "hunter2abc@git.example.invalid/x")
        for value in masked:
            self.note(f"why {value} now")
            self.assertNotIn(value, self.path.read_text(encoding="utf-8"))
        self.note("비번 hunter2abc")
        self.assertIn("비번 hunter2abc", self.kept())

    def test_any_damage_starts_it_again(self) -> None:
        good = {"question": "good", "times": 2, "last": "2026-01-01"}
        for text in (b"{", b"\xff\xfe", b"7", b"null", b"[1, null, []]", b'[{"question": "a", "times": "z"}]', b'[{"question": 1, "times": 1}]',
                     b'[{"times": 1}]', b"[" * 100_000):
            self.note("x")
            self.path.write_bytes(text)
            self.note("again")
            self.assertEqual(self.kept(), {"again": 1}, text[:40])
        self.path.write_text(json.dumps([good, {"question": "bad"}]), encoding="utf-8")
        self.note("good")
        self.assertEqual(self.kept(), {"good": 3})

    @unittest.skipIf(os.name == "nt", "the profile folder carries the access rules there")
    def test_only_this_user_can_read_it(self) -> None:
        self.path.parent.mkdir(parents=True, mode=0o755)
        self.path.write_text("[]", encoding="utf-8")
        self.path.chmod(0o644)
        self.note("x")
        self.assertEqual({p.name: p.stat().st_mode & 0o777 for p in (self.path.parent, *self.path.parent.iterdir())},
                         {"missed": 0o700, "questions.json": 0o600, ".gitignore": 0o600, ".lock": 0o600})

    def test_two_processes_lose_nothing(self) -> None:
        code = (
            "import sys; from datetime import datetime, timezone; from gungye_wiki.adapters.clock import FixedClock\n"
            "from gungye_wiki.adapters.fs import LocalFS; from gungye_wiki.application.missed_uc import note_missed\n"
            "from gungye_wiki.domain.model import KBConfig\n"
            "for i in range(60): note_missed(LocalFS(), FixedClock(datetime(2026, 1, 2, tzinfo=timezone.utc)), "
            "KBConfig(pack='p', missed=True), sys.argv[1], f'{sys.argv[2]} {i % 50}')"
        )
        running = [subprocess.Popen([sys.executable, "-c", code, self.folder, name], cwd=ROOT) for name in ("a", "b")]
        self.assertEqual([p.wait() for p in running], [0, 0])
        kept = self.kept()
        self.assertEqual((len(kept), sum(kept.values())), (100, 120))
        self.assertEqual([p.name for p in self.path.parent.glob("*.tmp")], [])


if __name__ == "__main__":
    unittest.main()
