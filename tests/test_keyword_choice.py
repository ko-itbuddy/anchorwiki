"""Exercise keyword answers, rejected keywords, and the rows that are written."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

import tests  # noqa: F401
from gungye_wiki.adapters.chooser.files import FileChooser
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.keywords_uc import (
    Taken, given_when_saved, open_questions, take_in, waiting_line,
)
from gungye_wiki.application.words_first_uc import marked_words
from gungye_wiki.domain.alignment import expand, known_words, names_of_concepts
from gungye_wiki.domain.definition_text import plain_summary, with_comment
from gungye_wiki.domain.keyword_choice import Limits, refused_keyword
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.personal_data import Settings
from gungye_wiki.ports.protocols import DumpCodec
from scripts import words as words_script
from scripts._wiring import KBContext

ROOT = Path(__file__).resolve().parents[1]
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
LIMITS = Limits()


def _node(node_id: str, node_type: str, label: str) -> dict:
    return {"id": node_id, "type": node_type, "label": label, "summary": "", "attrs_json": "{}",
            "origin": "extract", "confidence": "heuristic"}


def _rows(files: dict[str, list[str]], keywords: dict[str, list[str]] | None = None) -> Rows:
    nodes = []
    for path, names in files.items():
        nodes.append(_node(f"mod.app/{path}", "module", path))
        nodes += [_node(f"fn.app/{path}::{name}", "function", name) for name in names]
    keywords = keywords or {}
    return Rows({
        "node": nodes,
        "concept": [{"key": k, "phrase": k, "confidence": "heuristic"} for k in keywords],
        "term": [{"term": w, "concept": k, "origin": "pack", "evidence": "", "confidence": "heuristic"}
                 for k, words in keywords.items() for w in words],
    })


def _shop() -> Rows:
    return _rows(
        {"pay.py": ["settle_chargeback", "read_chargeback"], "cart.py": ["add_coupon", "drop_coupon"],
         "desk.py": ["open_chargeback", "show_coupon"]},
        {"refund": ["환불"]},
    )


class _Held:
    """A store of rows that stands in for the files."""

    def __init__(self, rows: Rows) -> None:
        self.rows, self.writes = rows, 0

    @property
    def codec(self) -> DumpCodec:
        return cast(DumpCodec, self)

    def locked(self, dump_dir: str):
        return contextlib.nullcontext()

    def read(self, dump_dir: str) -> Rows:
        return self.rows.copy()

    @contextlib.contextmanager
    def look(self, dump_dir: str, *tables: str):
        yield _Unit(self)

    change = look

    def write(self, dump_dir: str, rows: Rows, **more: object) -> tuple:
        self.rows, self.writes = rows, self.writes + 1
        return ()


class _Unit:
    """A unit of work on a store that stands in for the files."""

    def __init__(self, store: _Held) -> None:
        self.store, self.rows = store, store.read("")

    def everything(self) -> Rows:
        return self.rows

    def get(self, table: str, key: tuple) -> dict | None:
        return self.rows.get(table, key)

    def mark(self) -> str:
        return ""

    def become(self, rows: Rows, *, of: str) -> None:
        self.rows = rows.copy()

    def keep(self, why: object = None) -> tuple:
        return self.store.write("", self.rows)


def _files(test: unittest.TestCase, text: str | None) -> FileChooser:
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / "answers.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return FileChooser(path)


def _say(test: unittest.TestCase, *choices: tuple[str, str], sure: bool = True, new: list | None = None) -> FileChooser:
    given = {"choices": [{"word": w, "choice": c, "sure": sure} for w, c in choices], "new": new or []}
    return _files(test, json.dumps(given, ensure_ascii=False))


def _take(store: _Held, chooser, **more) -> Taken:
    return take_in(store.codec, "dumps", PACK, faults_of, chooser, chooser.new if hasattr(chooser, "new") else (), limits=LIMITS, **more)


def _terms(store: _Held) -> dict[str, str]:
    return {t["term"]: t["concept"] for t in store.rows.table("term") if t["origin"] == "agent"}


class AnswersTest(unittest.TestCase):
    def test_the_words_of_names_that_lead_nowhere_are_asked_with_places(self) -> None:
        asked = {q.word: q for q in open_questions(_shop(), LIMITS)}
        self.assertEqual(list(asked), ["chargeback", "coupon"])
        self.assertEqual((asked["chargeback"].rows, asked["chargeback"].options), (3, ("refund",)))
        self.assertEqual(asked["chargeback"].places, ("open_chargeback (app/desk.py)", "read_chargeback (app/pay.py)"))

    def test_no_file_an_empty_one_and_a_broken_one_leave_the_words_waiting(self) -> None:
        for text in (None, "", "{not json", "[1]"):
            store = _Held(_shop())
            done = _take(store, _files(self, text))
            self.assertEqual((store.writes, done.joined, done.error), (0, 0, ""), text)
            self.assertEqual(len(open_questions(store.rows, LIMITS)), 2)

    def test_a_join_writes_the_word_and_links_no_row(self) -> None:
        store = _Held(_shop())
        done = _take(store, _say(self, ("chargeback", "refund")))
        self.assertEqual(done.joined, 1)
        self.assertEqual(_terms(store), {"chargeback": "refund"})
        self.assertEqual({t["evidence"] for t in store.rows.table("term") if t["origin"] == "agent"}, {"chosen by session: 3 rows"})
        self.assertEqual(store.rows.table("node_concept"), [])

    def test_a_wrong_answer_is_refused_by_itself(self) -> None:
        store = _Held(_shop())
        done = _take(store, _say(self, ("chargeback", "refund"), ("coupon", "discount"), ("invoice", "refund")))
        self.assertEqual(_terms(store), {"chargeback": "refund"})
        self.assertEqual(done.waits, (("coupon", "'discount' was not offered"),))
        self.assertEqual(done.refused, ("'invoice': was not asked",))

    def test_an_answer_that_is_not_sure_or_fits_nothing_offered_waits(self) -> None:
        for choice, sure, why in (("refund", False, "the chooser is not sure"), ("unsure", True, "the chooser is not sure"),
                                  ("none", True, "no keyword fits: a new one is needed")):
            store = _Held(_shop())
            done = _take(store, _say(self, ("coupon", choice), sure=sure))
            self.assertEqual((store.writes, done.waits), (0, (("coupon", why),)), choice)

    def test_a_word_that_says_nothing_is_not_asked_again_and_reaches_no_question(self) -> None:
        store = _Held(_shop())
        self.assertEqual(_take(store, _say(self, ("chargeback", "nothing"), ("coupon", "nothing"))).nothing, 2)
        self.assertEqual(open_questions(store.rows, LIMITS), [])
        self.assertEqual(store.rows.table("node_concept"), [])
        self.assertNotIn("chargeback", {name for name, _ in names_of_concepts(store.rows)})
        self.assertNotIn("chargeback", known_words(store.rows))
        self.assertNotIn("coupon", json.dumps(expand("chargeback", store.rows), default=str))

    def test_a_chooser_that_raises_changes_no_row(self) -> None:
        class Broken:
            name, most_options, most_questions = "broken", 60, 40

            def choose(self, questions):
                raise TimeoutError("slow")

        store = _Held(_shop())
        done = _take(store, Broken())
        self.assertEqual((store.writes, done.error), (0, "broken gave no answer: TimeoutError"))

    def test_two_choosers_with_the_same_answers_give_the_same_rows(self) -> None:
        from gungye_wiki.domain.keyword_choice import Answer

        class Other:
            name, most_options, most_questions = "session", 8, 40

            def choose(self, questions):
                return [Answer("chargeback", "refund", 0.9)]

        one, other = _Held(_shop()), _Held(_shop())
        _take(one, _say(self, ("chargeback", "refund")))
        _take(other, Other())
        for table in ("concept", "term", "node_concept"):
            self.assertEqual(one.rows.table(table), other.rows.table(table))

    def test_the_line_stands_from_ten_waiting_words_on(self) -> None:
        names = ["apple", "banana", "cherry", "damson", "elder", "feijoa", "grape", "hazel", "iris", "jujube"]
        def wiki(count: int) -> Rows:
            return _rows({f"a{i}.py": [f"{w}_{w}only", f"{w}_{w}also"] for i, w in enumerate(names[:count])})

        nine, ten = wiki(9), wiki(10)
        self.assertEqual((len(open_questions(nine, LIMITS)), waiting_line(nine, LIMITS)), (9, ""))
        line = waiting_line(ten, LIMITS)
        self.assertEqual(len(open_questions(ten, LIMITS)), 10)
        self.assertTrue(line.startswith("words: 10 words stand in many names"), line)
        self.assertTrue(line.endswith("-> skill build-terms"), line)

    def test_the_line_counts_what_no_word_of_people_leads_to(self) -> None:
        names = ["apple", "banana", "cherry", "damson", "elder", "feijoa", "grape", "hazel", "iris", "jujube"]
        rows = _rows({f"a{i}.py": [f"{w}_{w}only", f"{w}_{w}also"] for i, w in enumerate(names)}, {"refund": ["환불"]})

        def add(node: dict, summary: str = "", **attrs: str) -> None:
            rows.upsert("node", {**node, "summary": summary, "attrs_json": json.dumps(attrs)})

        add(_node("fn.app/b.py::refund_order", "function", "refund_order"))  # the keyword leads to it
        add(_node("fn.app/b.py::f", "function", "f"), with_comment(plain_summary("function", "f", "b.py"), "주문을 되돌린다"), symbol="f", path="b.py")
        add(_node("route.app/GET /orders", "route", "GET /orders"), method="GET", path="/orders")
        add(_node("route.app/GET /refunds", "route", "GET /refunds"), method="GET", path="/refunds")
        add(_node("route.app/SCREEN /Cart", "route", "SCREEN /Cart"), method="SCREEN", path="/Cart")
        add(_node("mod.app/Pay.vue", "module", "Pay.vue"), path="Pay.vue", titles='["결제"]')

        self.assertIn("; no word of people leads to 20 of 22 functions, 1 of 2 APIs, 1 of 2 screens -> skill build-terms", waiting_line(rows, LIMITS))


class CommandTest(unittest.TestCase):
    def test_a_word_that_nobody_reviewed_says_so(self) -> None:
        store = _Held(_shop())
        _take(store, _say(self, ("chargeback", "refund")))
        self.assertEqual(marked_words(["chargeback", "환불"], store.rows), ("chargeback (not reviewed)", "환불"))

    def test_what_ask_prints_is_masked(self) -> None:
        token = "ghp_" + "a1B2c3D4" * 5  # made here: no file holds a value of this shape
        rows = _rows({"pay.py": ["settle_chargeback", "read_chargeback", "open_parcel", "close_parcel"]})
        rows.upsert("node", _node("fn.app/pay.py::chargeback", "function", f"chargeback {token}"))
        ctx = SimpleNamespace(
            codec=_Held(rows), dump_dir="dumps", pack=PACK, check_rows=faults_of, kb_dir=".", fs=None,
            cfg=SimpleNamespace(personal=Settings(), identity=SimpleNamespace(visibility="public")),
        )
        args = argparse.Namespace(ask=True, answers="", decisions=False, last=20)
        with patch.object(words_script, "jev_enabled", return_value=False), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(words_script._keywords(cast(KBContext, ctx), args), 0)
        self.assertIn('"word": "parcel"', out.getvalue())
        self.assertNotIn('"word": "chargeback"', out.getvalue())
        self.assertNotIn(token, out.getvalue())
        self.assertNotIn(token.lower(), out.getvalue())


class SavedWithARowTest(unittest.TestCase):
    def saved(self, keywords: str = "", new: dict | None = None):
        row = _node("fn.app/pay.py::pay_late", "function", "pay_late")
        return given_when_saved(_shop(), row, keywords, new, limits=LIMITS)

    def test_a_keyword_is_said_by_its_key_or_one_of_its_words(self) -> None:
        changes, problem = self.saved("환불")
        self.assertEqual(
            (problem, [(c.table, c.row["concept"], c.row["evidence"]) for c in changes]),
            ("", [("node_concept", "refund", "agent: given when saved")]),
        )

    def test_an_unknown_keyword_is_refused_with_the_nearest(self) -> None:
        self.assertEqual(self.saved("refunds, refnd"), ([], "unknown keyword 'refnd'; the nearest: refund"))

    def test_a_new_keyword_needs_a_reason_and_comes_with_its_words(self) -> None:
        new = {"key": "penalty", "words": ["벌금", "penalty"], "from": ["late"], "reason": ""}
        self.assertEqual(self.saved(new=new), ([], "a keyword made with a row needs a reason"))
        changes, problem = self.saved(new=new | {"reason": "asked often"})
        self.assertEqual((problem, [c.table for c in changes]), ("", ["concept", "term", "term", "term", "node_concept"]))


class NewKeywordsTest(unittest.TestCase):
    def refusal(self, key: str, words: list[str], covered: dict[str, int] | None = None, *, reason: str = "", keywords: int = 2,
                origin: list[str] | None = None) -> str:
        names = {"state": ["state", "상태"], "refund": ["refund", "환불"]}
        entry = {"key": key, "words": words, "from": origin or [], "reason": reason}
        return refused_keyword(entry, names, covered if covered is not None else {"x": 3}, rows=2000, keywords=keywords,
                               latin_names=True, limits=LIMITS)

    def test_each_refusal_says_what_to_do(self) -> None:
        both = ["정산", "settlement"]
        for why, got in (
            ("'refund' is there already", self.refusal("refunds", ["환급", "payback"])),
            ("looks like 'state'; join", self.refusal("stated", ["형편", "condition"])),
            ("say in reason", self.refusal("statement", ["명세", "statement"])),
            ("'환불' leads to 'refund' already, not to 'settlement'", self.refusal("settlement", ["환불", "settlement"])),
            ("one row only", self.refusal("settlement", both, {"settle": 1})),
            ("300 keywords already", self.refusal("settlement", both, keywords=300)),
            ("cover 101 rows of 2000; split it by b, c, d", self.refusal("settlement", both, {"a": 1, "b": 60, "c": 30, "d": 10})),
            ("word in Korean", self.refusal("settlement", ["settlement"])),
            ("language of the names", self.refusal("settlement", ["정산"])),
            ("a new keyword is", self.refusal("say.x", both)),
        ):
            self.assertIn(why, got)

    def test_a_keyword_that_is_fine_and_one_with_a_reason_are_made(self) -> None:
        self.assertEqual(self.refusal("settlement", ["정산", "settlement"]), "")
        self.assertEqual(self.refusal("statement", ["명세", "statement"], reason="money papers"), "")
        self.assertEqual(self.refusal("settlement", ["정산", "settlement"], {"settle": 1}, reason="asked often"), "")

    def test_a_new_keyword_is_written_with_its_words(self) -> None:
        store = _Held(_shop())
        new = [{"key": "discount", "words": ["할인", "discount"], "from": ["coupon"], "reason": ""}]
        done = _take(store, _say(self, ("coupon", "none"), new=new))
        self.assertEqual((done.made, done.waits, done.refused), (("discount",), (), ()))
        self.assertEqual(_terms(store), {"할인": "discount", "discount": "discount", "coupon": "discount"})
        self.assertEqual(store.rows.table("node_concept"), [])

    def test_the_new_keywords_past_the_limit_wait(self) -> None:
        store = _Held(_shop())
        new = [{"key": k, "words": [w, k], "from": [f], "reason": ""} for k, w, f in
               (("discount", "할인", "coupon"), ("dispute", "이의", "chargeback"))]
        done = take_in(store.codec, "dumps", PACK, faults_of, _say(self), new, limits=Limits(new_per_run=1))
        self.assertEqual((done.made, len(done.refused)), (("discount",), 1))
        self.assertIn("wait for the next run", done.refused[0])

    def test_a_join_that_makes_a_keyword_too_wide_waits(self) -> None:
        store = _Held(_shop())
        done = take_in(store.codec, "dumps", PACK, faults_of, _say(self, ("chargeback", "refund")), limits=Limits(always_allowed=2))
        self.assertEqual((store.writes, done.waits), (0, (("chargeback", "'refund' would cover 3 rows of 9"),)))


if __name__ == "__main__":
    unittest.main()
