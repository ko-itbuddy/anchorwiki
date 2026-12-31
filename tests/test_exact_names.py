"""A name in one piece is one word, and one file or one rare word does not push the document out that answers. All texts are invented."""

from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.names import exact_names, words_with  # noqa: E402
from gungye_wiki.domain.passages import in_different_places, more_in_file, spread, two_sides  # noqa: E402
from scripts import add_source, answer, build, fetch, ingest, init, query, record  # noqa: E402
from test_peers import run  # noqa: E402

EN = """window garden harbor kettle ladder market summer copper silver marble timber pocket candle bridge feather engine basket mirror
ribbon anchor lantern orchard valley meadow pepper saddle button carpet cellar barrel bucket cabin canal cotton curtain falcon""".split()
KO = """창문 정원 주전자 사다리 시장 여름 구리 은화 대리석 목재 주머니 촛불 깃털 엔진 바구니 거울 리본 등불 과수원 골짜기 초원 후추 안장
단추 양탄자 지하실 물통 오두막 운하 커튼 매듭 전시실 망치 섬마을 외투 부엌""".split()
PLACES = {  # question -> the document that holds the name
    "velvet-tunnel": "one.md", "velvet-tunnel은 뭐야": "one.md", "tram.sync": "one.md", "dock/isle": "two.md", "lemon_magnet": "two.md",
    "QuarryFalcon": "two.md", "re-use of trays": "two.md", "부두-터널에서 하는 일": "two.md", "ABC-1234": "two.md", "paper-crane": "paper-crane.md",
}
ONE = "# Rules\n\nThe velvet-tunnel starts at night.\n\nCall tram.sync once a day.\n"
JOINED = "# 기록\n\n기록에 없는 일은 적지 않는다.\n\n회사 소개를 먼저 읽는다.\n\n# 예약\n\n예약 서버는 밤에 켠다.\n\n예약 서버 주소는 표에 둔다.\n"
TWO = "# dock/isle\n\nHere lemon_magnet is set.\n\nQuarryFalcon reads.\n\nThe reuse of trays is allowed.\n\n# 부두-터널\n\n밤에 시작한다.\n\nABC-1234 is done.\n"
ABSENT = ["kettle-ladder", "what is copper-anchor?", "summer.falcon", "market_season", "LadderKettle", "kettle::ladder", '"garden kettle ladder"',
          "사다리-주전자", "copper-anchor는 어디에 쓰나요", "여름-정원이 뭐야", "ABC-9876"]


class NamesOfAQuestionTest(unittest.TestCase):
    def test_what_is_a_name(self) -> None:
        for question, names in {
            "what is copper-anchor?": ["copper-anchor"], "copper-anchor에서는 뭐": ["copper-anchor"], "등불-터널은 뭐야": ["등불-터널"], "정원/회의 규칙": [], "lunch and/or canteen": [], "src/refunds/": [], "src/a.py": ["src/a.py"], "a_b/c": ["a_b/c"],
            "src/a_b/run.py": ["src/a_b/run.py"], "Foo::bar 와 LadderKettle": ["Foo::bar", "LadderKettle"], "`git push` 막기": ["git push"],
            "ab-12는 뭐야": ["ab-12"], "what is A-1?": ["A-1"], "v2 규칙": ["v2"], "C3": ["C3"], "the 2nd of 3": [],
            "don't use the teams' rules": [], "2026-12-23 회의": [], "3-5개월": [], "plan - part": [], "끝났나요.그리고": [], "e.g. this": [], "0.3.0": [], "'Garden'": [],
        }.items():
            with self.subTest(question):
                self.assertEqual([n.typed for n in exact_names(question)], names)
        self.assertEqual(words_with("copper-anchor는 밤에 쉬나", exact_names("copper-anchor는 밤에 쉬나"))[0], "copper-anchor")

    def test_how_a_text_may_write_it(self) -> None:
        for typed, yes, no in (
            ("re-use", ["reuse", "re use", "RE-USE", "re-uses"], ["reused", "pre-use", "re, use", "re. Use"]),
            ("kettle-ladder", ["kettle_ladder", "kettleladder", "the kettle-ladder.", "a kettle ladder"], ["kettle and ladder", "ladder kettle", "kettle-ladders2"]),
            ("Foo::bar", ["foo.bar", "Foo#bar", "Foo->bar", "FooBar"], ["foo is bar", "Foo.barn"]), ("Node.js", ["NodeJS", "node.js"], ["nodes js"]), ("ABC-1234", ["(ABC-1234)"], ["ABC-12345", "XABC-1234"]),
            ("AB-12", ["(ab-12)", "AB12", "AB-12.", "AB 12"], ["AB-123", "XAB-12", "ab and 12", "AB-12.3"]), ("a-1", ["A-1"], ["A-12", "BA-1", "a 1 day"]),
            ("v2", ["V2,"], ["v20", "v2.1", "rev2", "v 2"]), ("python3", ["Python 3 and"], ["Python 31"]), ("http2", ["HTTP/2"], ["HTTP/1"]), ("C3", ["c3"], ["C3PO", "AC3"]), ("utf8", ["utf-8"], ["utf-16"]),
            ("등불-터널", ["큰등불-터널은", "등불 터널"], ["등불과 터널"]), ('"garden kettle"', ["garden **kettle**"], ["garden or kettle"]),
        ):
            (name,) = exact_names(typed)
            with self.subTest(typed):
                self.assertEqual([t for t in yes if not name.in_text(t)], [])
                self.assertEqual([t for t in no if name.in_text(t)], [])


def hit(key: str, doc: str, source: str = "docs", text: str = "text") -> dict:
    return {"chunk_id": key, "source": source, "locator_json": json.dumps({"doc_id": doc, "section": key}), "text": text}


class OrderTest(unittest.TestCase):
    def ids(self, *args) -> list[str]:
        return [h["chunk_id"] for h in spread(*args)]

    def test_a_file_has_three_places_until_the_others_had_theirs(self) -> None:
        hits = [*(hit(f"a{i}", "a") for i in range(6)), hit("b0", "b"), hit("c0", "c")]
        held = {h["chunk_id"]: ["w"] for h in hits}
        self.assertEqual(self.ids(hits, held, held, 10), ["a0", "a1", "a2", "b0", "c0", "a3", "a4", "a5"])
        self.assertEqual(more_in_file(hits[:3], hits, held), {"a2": 3})

    def test_the_document_that_holds_all_the_words_is_first_with_each_of_them(self) -> None:
        hits = [*(hit(f"a{i}", "a") for i in range(4)), hit("b0", "b"), hit("b1", "b"), hit("b2", "b"), hit("b3", "b")]
        held = {**{f"a{i}": ["x"] for i in range(4)}, "b0": ["x"], "b1": ["x"], "b2": ["y"], "b3": ["z"]}
        self.assertEqual(self.ids(hits, held, held, 10)[:3], ["b0", "b2", "b3"])
        self.assertEqual(in_different_places(hits[4], hits, held), [{"words": ["x"], "in": ["b#b0"]}, {"words": ["y"], "in": ["b#b2"]}, {"words": ["z"], "in": ["b#b3"]}])

    def test_beside_a_passage_that_fits_the_others_keep_their_order(self) -> None:
        hits = [hit("a0", "a"), hit("b0", "b"), hit("c0", "c"), hit("b1", "b"), hit("b2", "b")]
        held = {"a0": ["x", "y"], "b0": ["x"], "c0": ["x"], "b1": ["y"], "b2": ["z"]}
        self.assertEqual(self.ids(hits, {"a0"}, held, 10), ["a0", "b0", "c0", "b1", "b2"])

    def test_a_source_with_a_match_is_not_shut_out_by_a_bigger_one(self) -> None:
        hits = [*(hit(f"a{i:02}", f"a{i}", "big") for i in range(40)), hit("z", "z", "small")]
        held = {h["chunk_id"]: ["w"] for h in hits}
        self.assertIn("z", self.ids(hits, held, held, 10)[:10])

    def test_a_name_in_one_file_has_half_of_the_places(self) -> None:
        named = [hit(f"n{i}", "one") for i in range(10)]
        rest = [hit(f"r{i:02}", f"r{i:02}") for i in range(14)]
        held = {**{h["chunk_id"]: ["a-b"] for h in named}, **{h["chunk_id"]: ["x", "y"] for h in rest}}
        ids = self.ids([*rest, *named], held, held, 10, {h["chunk_id"] for h in named})
        self.assertEqual(ids[:10], ["r00", "n0", "r01", "n1", "r02", "n2", "r03", "n3", "r04", "n4"])
        self.assertEqual(sorted(ids), sorted(held))

    def test_the_name_with_one_of_the_words_comes_before_the_words_without_it(self) -> None:
        rest = [hit(f"r{i}", f"r{i}") for i in range(5)]
        named = [hit("n0", "n"), hit("n1", "m")]
        held = {**{h["chunk_id"]: ["x", "y"] for h in rest}, "n0": ["a-b", "x"], "n1": ["a-b"]}
        self.assertEqual(self.ids([*rest, *named], held, held, 10, {"n0", "n1"})[:4], ["n0", "r0", "n1", "r1"])
        held["n0"] = ["a-b"]  # the name alone answers less than all the rest
        self.assertEqual(self.ids([*rest, *named], held, held, 10, {"n0", "n1"})[0], "r0")

    def test_a_name_and_the_rest_stand_apart_only_when_nothing_holds_both(self) -> None:
        held = {"n": {"a-b": 5.0}, "t": {"x": 3.0, "y": 3.0}}
        self.assertEqual(two_sides(["a-b"], ["a-b", "x", "y"], held, ["n", "t"]), (["n"], ["t"]))
        self.assertIsNone(two_sides(["a-b"], ["a-b", "x", "y"], {**held, "both": {"a-b": 5.0, "x": 3.0, "y": 3.0}}, ["n", "t", "both"]))
        self.assertIsNone(two_sides(["a-b"], ["a-b"], held, ["n", "t"]))


class SearchTest(unittest.TestCase):
    """70 documents: a name in 6 of them, and `right.md` with 45 paragraphs that answers the topic and never says the name."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        docs, pick = top / "docs", random.Random(11)
        docs.mkdir()
        topics = {"en": ("tariff", "rebate", "procedure"), "ko": ("요금", "환급", "절차")}

        nowhere = [name for question in ABSENT for name in exact_names(question)]

        def say(lang: str, *held: str) -> str:
            while True:  # the words of the absent names stand here and there, never side by side
                text = " ".join(pick.sample([*pick.sample(EN if lang == "en" else KO, 7), *held], 7 + len(held))) + "."
                if not any(name.in_text(text) for name in nowhere):
                    return text

        for n in range(68):
            lang = ("en", "ko")[n % 2]
            name = {"en": "lakeside-portal", "ko": "호수-관문"}[lang]
            lines = [f"# {say(lang)[:-1]}", ""]
            for part in range(6):
                lines += [f"## Part {part}", ""]
                for k in range(2):
                    held = [name] if n < 12 and part < 3 and not k else [pick.choice(topics[lang])] if pick.random() < 0.06 else []
                    lines += [say(lang, *held), ""]
            (docs / f"{lang}-{n:02}.md").write_text("\n".join(lines), encoding="utf-8")
        for lang, topic in topics.items():
            many = [3] * 5 + [2] * 18 + [1] * 11 + [0] * 11
            pick.shuffle(many)
            lines = [f"# {' '.join(topic)}", ""]
            for n, count in enumerate(many):
                lines += [*([f"## {' '.join(topic) if n % 15 == 0 else 'Part'}", ""] if n % 5 == 0 else []), say(lang, *pick.sample(topic, count)), ""]
            (docs / f"right-{lang}.md").write_text("\n".join(lines), encoding="utf-8")
        for name, text in {"one.md": ONE, "two.md": TWO, "paper-crane.md": "# List\n\nNothing of it is said here.\n", "keys.md": "# Keys\n\nSee QX-41 and K7 here.\n\nNot AB-123 nor XAB-12 nor a 1 or C35.\n", "joined.md": JOINED, "login.md": "# Login\n\nThe login asks for a card.\n"}.items():
            (docs / name).write_text(text, encoding="utf-8")
        cls.kb = str(top / "kb")
        term = {"concept": "login", "term": "sign-in", "confidence": "heuristic", "origin": "agent", "evidence": ""}
        for command, *args in (
            (init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "docs", str(docs), "--kind", "doc"),
            (record, "concept", "--json", json.dumps({"key": "login", "phrase": "login", "confidence": "heuristic"})), (record, "term", "--json", json.dumps(term)), (fetch,), (ingest,), (build,),
        ):
            code, out = run(command, *args, "--kb", cls.kb)[:2]
            if code:
                raise AssertionError((command.__name__, args, code, out))

    def ask(self, *args: str) -> tuple[dict, list[str]]:
        code, out = run(answer, *args, "--format", "json", "--kb", self.kb)[:2]
        self.assertEqual(code, 0, out)
        found = json.loads(out[out.index("{"):])
        return found, [f["evidence"][0]["locator"].split("#")[0] for f in found["facts"]]

    def test_a_name_that_stands_nowhere_is_not_found(self) -> None:
        for question in ABSENT:
            with self.subTest(question):
                found, _ = self.ask(question)
                self.assertIn(found["result"], ("weak", "nothing"))
                self.assertEqual(found["missing"], [exact_names(question)[0].typed])
                self.assertTrue(all(f["weak"] for f in found["facts"]))
        self.assertIn("not in this knowledge base: kettle-ladder", run(query, "kettle-ladder", "--kb", self.kb)[1])

    def test_a_short_key_is_a_name_too(self) -> None:
        for key in ("A-1", "a-1", "AB-12", "ab-12", "ABD-1234", "v2", "C3", "c3"):
            with self.subTest(key):
                found, _ = self.ask(key)
                self.assertEqual([f for f in found["facts"] if not f["weak"]], [])
                self.assertIn(found["result"], ("weak", "nothing"))
        for key in ("QX-41", "qx-41", "k7"):
            with self.subTest(key):
                found, docs = self.ask(key)
                self.assertEqual((found["result"], docs[0]), ("found", "keys.md"))

    def test_a_korean_word_written_together(self) -> None:
        """People write one word together or apart: side by side in a text is held, here and there is not."""
        for question, missing, said in (
            ("없는회사에서 예약 서버", ["없는회사"], "없는회사 (조각으로만 있음: 없는, 회사)"), ("구름물산에서 예약 서버", ["구름물산"], "낱말: 구름물산"),
            ("예약서버", [], "예약서버 은(는) 여기서 이렇게 적음: 예약 서버"), ("예약서버주소", [], "예약 서버 주소"),
        ):
            with self.subTest(question):
                found, docs = self.ask(question)
                self.assertEqual((found["missing"], found["result"], docs[0]), (missing, "found", "joined.md"))
                self.assertTrue(any(line.endswith(said) for line in found["about"]), found["about"])
        self.assertIn("없는회사 (only in parts: 없는, 회사)", run(query, "없는회사에서 예약 서버", "--kb", self.kb)[1])

    def test_a_name_that_stands_somewhere_is_first(self) -> None:
        for question, doc in PLACES.items():
            with self.subTest(question):
                found, docs = self.ask(question)
                self.assertEqual((found["result"], docs[0], found["missing"]), ("found", doc, []))

    def test_another_spelling_and_another_word_of_the_kb_are_said(self) -> None:
        self.assertTrue(any("re-use" in line and "reuse" in line for line in self.ask("re-use of trays")[0]["about"]))
        found, docs = self.ask("sign-in")
        self.assertEqual((found["result"], docs[0], found["missing"]), ("found", "login.md", []))
        self.assertTrue(any("sign-in" in line and "login" in line for line in found["about"]), found["about"])

    def test_a_name_elsewhere_does_not_push_the_answer_out(self) -> None:
        for lang, name, topic in (("en", "lakeside-portal", "tariff rebate procedure"), ("ko", "호수-관문", "요금 환급 절차")):
            for words in (topic, " ".join(topic.split()[:2])):
                with self.subTest(words):
                    alone, docs = self.ask(words)
                    self.assertEqual((alone["result"], docs[0]), ("found", f"right-{lang}.md"))
                    both, docs = self.ask(f"{name} {words}")
                    self.assertEqual((both["result"], docs[0]), ("weak", f"right-{lang}.md"))
                    self.assertTrue(any(d.startswith(f"{lang}-") for d in docs))  # the rows with the name are there too
                    self.assertEqual([one["words"] for one in both["stands"]], [[name], words.split()])
                    self.assertIn(f"right-{lang}.md", both["stands"][1]["in"])
                    self.assertIn("no place holds all of it", run(query, f"{name} {words}", "--kb", self.kb)[1])

    def test_all_that_is_not_shown_is_counted(self) -> None:
        few, _ = self.ask("tariff rebate procedure")
        self.assertGreater(few["left_out"], 10)
        self.assertGreater(sum(f.get("same_file", 0) for f in few["facts"]), 10)
        more, _ = self.ask("tariff rebate procedure", "--limit", "200")
        every = [len(one["facts"]) + one["left_out"] + sum(f.get("same_heading", 0) for f in one["facts"]) for one in (few, more)]
        self.assertEqual(*every)


class OrdinaryWordsTest(unittest.TestCase):
    """Words with a sign in them that a text writes in another way, or that mean one or the other."""

    DOCS = {
        "refund.md": "# 환불과 취소\n\n환불과 취소 규정은 고객 센터가 정합니다.\n\n# 권한\n\n읽기와 쓰기 권한은 팀장이 줍니다.\n",
        "tools.md": "# Tools\n\nWe build with Python 3 and Java 17. The site speaks HTTP/2.\n\n# Speed\n\nPrices are shown in real time.\n\n"
                    "The library is open source.\n\nThe mirror is read only.\n\nNodeJS runs the small jobs.\n",
        "menu.md": "# Menu\n\nPick salad/soup here.\n\n# Kitchen\n\nThe soup is hot and the salad is cold.\n",
        "lunch.md": "# Lunch\n\nLunch is at noon and the canteen is closed on Friday.\n",
        "both.md": "# Tides\n\nThe low tide gauge is old and stands beside the pier.\n\n# Gauge\n\nThe tide-gauge is new.\n",
        "apart.md": "# Cases\n\nFew real cases end in time. An open door is a source of cold.\n",
    }

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        cls.kbs = {}
        for name, docs in (("all", cls.DOCS), ("apart", {"apart.md": cls.DOCS["apart.md"]})):
            (top / name).mkdir()
            for file, text in docs.items():
                (top / name / file).write_text(text, encoding="utf-8")
            cls.kbs[name] = str(top / f"kb-{name}")
            for command, *args in (
                (init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "docs", str(top / name), "--kind", "doc"), (fetch,), (ingest,), (build,),
            ):
                code, out = run(command, *args, "--kb", cls.kbs[name])[:2]
                if code:
                    raise AssertionError((command.__name__, args, code, out))

    ask = SearchTest.ask

    def test_they_are_found_and_nothing_false_is_said(self) -> None:
        self.kb = self.kbs["all"]
        for question, doc, way in (
            ("환불/취소 규정", "refund.md", ""), ("읽기/쓰기 권한", "refund.md", ""), ("lunch and/or canteen", "lunch.md", ""),
            ("real-time prices", "tools.md", "real time"), ("open-source library", "tools.md", "open source"), ("read-only mirror", "tools.md", "read only"),
            ("Node.js small jobs", "tools.md", "NodeJS"), ("python3 build", "tools.md", "Python 3"), ("java17", "tools.md", "Java 17"), ("http2", "tools.md", "HTTP/2"),
        ):
            with self.subTest(question):
                found, docs = self.ask(question)
                self.assertEqual((found["result"], found["missing"], docs[0]), ("found", [], doc))
                self.assertEqual([line.split(": ")[1] for line in found["about"] if "이렇게 적음" in line], [way] if way else [])

    def test_what_is_written_as_typed_comes_first(self) -> None:
        self.kb = self.kbs["all"]
        facts = self.ask("tide-gauge")[0]["facts"]
        self.assertEqual([f["evidence"][0]["locator"].split("#")[1].split(":")[0] for f in facts if not f["weak"]], ["Gauge", "Tides"])

    def test_either_or_is_two_words_and_as_typed_first(self) -> None:
        self.kb = self.kbs["all"]
        found, _ = self.ask("salad/soup")
        self.assertEqual([f["evidence"][0]["locator"].split("#")[1].split(":")[0] for f in found["facts"] if not f["weak"]], ["Menu", "Kitchen"])
        self.assertEqual(found["missing"], [])

    def test_the_parts_here_and_there_are_not_the_word(self) -> None:
        self.kb = self.kbs["apart"]
        for word in ("real-time", "open-source", "windows11"):
            with self.subTest(word):
                found, _ = self.ask(word)
                self.assertEqual(found["missing"], [word])
                self.assertNotEqual(found["result"], "found")

if __name__ == "__main__":
    unittest.main()
