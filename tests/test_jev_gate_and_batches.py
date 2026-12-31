"""Exercise Jev-first model gates and keyword-list memoization in memory."""

from __future__ import annotations

import io
import json
import unittest
from datetime import datetime, timezone
from itertools import product
from types import SimpleNamespace
from unittest.mock import patch

import tests  # noqa: F401

from gungye_wiki.adapters.chooser import jev
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.keywords_uc import open_questions
from gungye_wiki.domain.keyword_choice import NONE, SAYS_NOTHING, Answer, Limits, Question, candidate_word
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.personal_data import Settings
from scripts import words
from tests.test_keyword_choice import PACK, _Held, _rows, _shop


class Notes:
    def __init__(self) -> None:
        self.data: dict[str, object] = {}

    def read_notes(self, kb_dir: str, name: str) -> list[object]:
        return [self.data[name]] if name in self.data else []

    def write_note(self, kb_dir: str, name: str, data: object) -> None:
        self.data[name] = data


class Chooser:
    name = "Jev"
    most_options = 254
    most_questions = 200

    def __init__(self, *, fail: bool = False, silent: bool = False) -> None:
        self.fail, self.silent = fail, silent
        self.problem = ""
        self.batches: list[list[str]] = []

    def choose(self, questions: list[Question]) -> list[Answer]:
        self.batches.append([q.word for q in questions])
        if self.fail:
            self.problem = "Jev gave no answer"
            return []
        return [Answer(q.word, SAYS_NOTHING if self.silent else NONE, 0.95) for q in questions]


def many(count: int) -> Rows:
    names = ["tally" + "".join(chars) for chars in product("abcdefghijklmnop", repeat=2)][:count]
    return _rows({"a.py": names, "b.py": names}, {"refund": ["환불"]})


class JevGate(unittest.TestCase):
    def setUp(self) -> None:
        self.held = _Held(_shop())
        self.notes = Notes()
        self.ctx = SimpleNamespace(
            codec=self.held, fs=self.notes, dump_dir="", kb_dir=".", named="test",
            check_rows=faults_of, pack=PACK, clock=SimpleNamespace(now=lambda: datetime(2026, 12, 29, tzinfo=timezone.utc)),
            cfg=SimpleNamespace(personal=Settings(), identity=SimpleNamespace(visibility="public")),
        )
        self.chooser = Chooser()
        self.enabled = self.enterContext(patch.object(words, "jev_enabled", return_value=True))
        self.service = self.enterContext(patch.object(words, "jev_of_this_user", return_value=(self.chooser, "")))
        self.enterContext(patch.object(words, "_jev_scope", return_value=((), (), "")))
        self.enterContext(patch("scripts._wiring.kb_or_exit", return_value="."))
        self.enterContext(patch.object(words, "load_kb_context", return_value=self.ctx))

    def command(self, *args: str) -> tuple[int, str, str]:
        with patch("sys.stdout", io.StringIO()) as out, patch("sys.stderr", io.StringIO()) as err:
            code = words.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def answer(self, word: str) -> tuple[int, str, str]:
        chooser = SimpleNamespace(name="model", new=[], readable=True, choose=lambda qs: [Answer(word, "refund", 1.0)])
        with patch.object(words, "FileChooser", return_value=chooser):
            return self.command("--answers", "in-memory")

    def test_one_command_slices_250_words_and_the_repeat_sends_none(self) -> None:
        self.held.rows = many(250)
        with patch.object(words, "Limits", return_value=Limits(small_wiki=1000)):
            self.assertEqual(self.command("--jev")[0], 0)
            self.assertEqual(self.command("--jev")[0], 0)
        self.assertEqual(list(map(len, self.chooser.batches)), [200, 50])
        memo = next(iter(self.notes.data.values()))
        self.assertIsInstance(memo, dict)
        assert isinstance(memo, dict)
        self.assertEqual(len(memo["answers"]), 250)
        self.assertEqual(set(memo["answers"][0]), {"word", "keyword_list_hash", "chooser", "answer", "confidence", "timestamp"})

    def test_unasked_word_blocks_ask_and_answers_before_writes(self) -> None:
        for code, out, err in (self.command("--ask"), self.answer("coupon")):
            self.assertEqual((code, out), (5, ""))
            self.assertIn("words.py --jev", err)
        self.assertEqual(self.held.writes, 0)
        self.service.assert_not_called()

    def test_none_leaves_the_word_available_to_the_model(self) -> None:
        self.assertEqual(self.command("--jev")[0], 0)
        code, out, _ = self.command("--ask")
        self.assertEqual(code, 0)
        self.assertIn("coupon", {q["word"] for q in json.loads(out)["questions"]})
        self.assertEqual(self.answer("coupon")[0], 0)
        self.assertEqual(self.held.writes, 1)

    def test_jev_error_blocks_model_answers_and_auto(self) -> None:
        self.chooser.fail = True
        self.assertEqual(self.command("--jev")[0], 1)
        code, out, err = self.answer("coupon")
        self.assertEqual((code, out, self.held.writes), (5, "", 0))
        self.assertIn("Jev gave no answer", err)
        with patch.object(words, "ask_readonly_json") as model:
            self.assertEqual(self.command("--auto")[0], 1)
        model.assert_not_called()

    def test_keyword_list_change_reopens_unchosen_words(self) -> None:
        self.chooser.silent = True
        self.assertEqual(self.command("--jev")[0], 0)
        self.assertEqual(json.loads(self.command("--ask")[1])["questions"], [])
        self.held.rows.upsert("concept", {"key": "discount", "phrase": "Discount", "confidence": "heuristic"})
        self.assertEqual(self.command("--ask")[0], 5)
        self.assertEqual(self.command("--jev")[0], 0)
        self.assertEqual(self.chooser.batches[0], self.chooser.batches[1])

    def test_private_only_leftovers_neither_block_nor_get_printed(self) -> None:
        self.ctx.cfg.personal = Settings(allowed=frozenset({("app", "pay.py"), ("app", "cart.py"), ("app", "desk.py")}))
        code, out, _ = self.command("--ask")
        self.assertEqual((code, json.loads(out)["questions"]), (0, []))
        self.assertEqual(self.answer("coupon")[0], 5)
        self.assertEqual(self.command("--jev")[0], 0)
        self.service.assert_not_called()
        self.assertEqual(self.held.writes, 0)

    def test_new_keyword_accepts_a_one_row_source_with_a_reason(self) -> None:
        self.held.rows = _rows({"pay.py": ["settle_chargeback"]}, {"refund": ["환불"]})
        new = {"key": "dispute", "words": ["이의", "objection"], "from": ["chargeback"], "reason": "asked often"}
        chooser = SimpleNamespace(name="model", new=[new], readable=True, choose=lambda qs: [])
        with patch.object(words, "FileChooser", return_value=chooser):
            code, out, err = self.command("--answers", "in-memory")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.held.writes, 1)

    def test_offered_word_does_not_clear_the_gate_for_a_one_row_source(self) -> None:
        self.held.rows = _rows(
            {"cart.py": ["coupon"], "pay.py": ["coupon"], "desk.py": ["chargeback"]},
            {"refund": ["환불"]},
        )
        self.assertEqual(self.command("--jev")[0], 0)
        code, out, err = self.command("--ask")
        self.assertEqual(code, 0, err)
        sent = {q["word"] for q in json.loads(out)["questions"]}
        self.assertEqual(sent, {"coupon"})

        new = {"key": "dispute", "words": ["이의", "objection"], "from": ["coupon", "chargeback"], "reason": ""}
        chooser = words._JsonChooser("model", {"choices": []})
        file_chooser = SimpleNamespace(name="model", new=[new], readable=True, choose=chooser.choose)
        with patch.object(words, "FileChooser", return_value=file_chooser):
            code, out, err = self.command("--answers", "in-memory")
            self.assertEqual((code, out, self.held.writes), (5, "", 0), err)
            self.assertIn("outside the current model batch", err)

            new["reason"] = "asked often"
            with patch("sys.stderr", io.StringIO()):
                with self.assertRaisesRegex(words._ModelGate, "outside the current model batch"):
                    words._take_model(self.ctx, chooser, [new], Limits(), on=True, sent=sent)
            self.assertEqual(self.held.writes, 0)

            new["from"] = ["chargeback"]
            code, out, err = self.command("--answers", "in-memory")
            self.assertEqual(code, 0, out + err)
            self.assertEqual(self.held.writes, 1)

    def _reject_new_keyword(self, sources: list[str], message: str) -> None:
        new = {"key": "dispute", "words": ["이의", "objection"], "from": sources, "reason": "asked often"}
        chooser = SimpleNamespace(name="model", new=[new], readable=True, choose=lambda qs: [])
        with patch.object(words, "FileChooser", return_value=chooser):
            code, out, err = self.command("--answers", "in-memory")
        self.assertEqual((code, out), (5, ""), err)
        self.assertIn(message, err)
        self.assertEqual(self.held.writes, 0)

    def test_new_keyword_rejects_a_private_one_row_source(self) -> None:
        self.held.rows = _rows({"pay.py": ["settle_chargeback"]}, {"refund": ["환불"]})
        self.ctx.cfg.personal = Settings(allowed=frozenset({("app", "pay.py")}))
        self._reject_new_keyword(["chargeback"], "outside the current model batch")

    def test_new_keyword_requires_a_source_for_each_from_word(self) -> None:
        self.held.rows = _rows({"pay.py": ["settle_chargeback"]}, {"refund": ["환불"]})
        self._reject_new_keyword(["madeupword"], "word without a source")

    def test_new_keyword_counts_one_row_sources_towards_the_batch_cap(self) -> None:
        self.held.rows = _rows({"pay.py": ["chargeback receipt"]}, {"refund": ["환불"]})
        with patch.object(words, "Limits", return_value=Limits(words_per_run=1)), \
                patch.object(words, "somebody_there", return_value=False), patch.object(words, "answered") as prompt:
            self._reject_new_keyword(["chargeback", "receipt"], "exceed the model batch cap of 1")
        prompt.assert_not_called()

    def test_new_keyword_rejects_multi_row_words_outside_the_model_batch(self) -> None:
        private_settings = Settings(allowed=frozenset({("app", "pay.py"), ("app", "cart.py"), ("app", "desk.py")}))
        for private, settings, message in (
            (False, Settings(), "Jev has not answered"),
            (True, private_settings, "outside the current model batch"),
        ):
            self.ctx.cfg.personal = settings
            for field, sources, aliases in (("from", ["coupon"], ["할인"]), ("words", [], ["할인", "coupon"])):
                with self.subTest(private=private, field=field):
                    new = {"key": "discount", "words": aliases, "from": sources, "reason": "asked often"}
                    chooser = SimpleNamespace(name="model", new=[new], readable=True, choose=lambda qs: [])
                    with patch.object(words, "FileChooser", return_value=chooser):
                        code, out, err = self.command("--answers", "in-memory")
                    self.assertEqual((code, out), (5, ""))
                    self.assertIn(message, err)
                    self.assertEqual(self.held.writes, 0)

    def test_new_keyword_rejects_two_row_source_below_the_model_threshold(self) -> None:
        self.held.rows = _rows(
            {"pay.py": ["settle_chargeback"], "desk.py": ["reverse_chargeback"]}, {"refund": ["환불"]},
        )
        with patch.object(words, "Limits", return_value=Limits(small_wiki=1)):
            self._reject_new_keyword(["chargeback"], "outside the current model batch")

    def test_jev_stays_off_and_over_cap_requires_a_person_at_a_terminal(self) -> None:
        self.held.rows = many(41)
        self.enabled.return_value = False
        with patch.object(words, "somebody_there", return_value=False), patch.object(words, "answered") as prompt:
            code, out, err = self.command("--ask")
        self.assertEqual((code, out), (5, ""))
        self.assertIn("Jev is off", err)
        prompt.assert_not_called()
        with patch.object(words, "somebody_there", return_value=True), patch.object(words, "somebody_sees", return_value=True), \
                patch.object(words, "answered", return_value="y") as prompt:
            code, out, _ = self.command("--ask")
        self.assertEqual((code, len(json.loads(out)["questions"])), (0, 41))
        prompt.assert_called_once()
        self.service.assert_not_called()

    def test_signature_fragments_and_explicit_no_subject_choice(self) -> None:
        for sign in "()[]{};:":
            self.assertFalse(candidate_word(f"parcel{sign}"))
        self.assertTrue(candidate_word("parcel"))
        questions = open_questions(_rows({
            "a.java": ["openParcel(Value)", "open_parcel"],
            "b.java": ["readParcel(Value)", "close_parcel"],
        }), Limits())
        self.assertIn("parcel", {q.word for q in questions})
        self.assertTrue(all(candidate_word(q.word) for q in questions))
        question = Question("parcel", 2, (), ("refund",))
        self.assertIn(SAYS_NOTHING, jev._body([question])["questions"]["w0"]["criteria"])
        self.assertEqual(jev._answers([question], {"answers": {"w0": {"choice": SAYS_NOTHING, "confidence": 1}}}),
                         [Answer("parcel", SAYS_NOTHING, 1.0)])
