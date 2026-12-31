"""Exercise deterministic keyword choices, opt-in Jev, and the model gate."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from collections.abc import Sequence
from typing import cast
from unittest import mock

import tests  # noqa: F401
from gungye_wiki.adapters.chooser import jev
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.keywords_uc import ask_outside, join_sure, open_questions
from gungye_wiki.domain.keyword_choice import Answer, Question
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.personal_data import Settings
from gungye_wiki.domain.row_hash import row_key_for_row
from scripts import words as words_script
from scripts._wiring import KBContext
from tests.test_keyword_choice import LIMITS, PACK, _Held, _rows, _shop

KEY = "invented-key-for-the-stand-in"


def _made(rows: Rows, by: str) -> dict[str, str]:
    return {t["term"]: t["concept"] for t in rows.table("term") if t["evidence"].startswith(f"chosen by {by}:")}


class ProgramTest(unittest.TestCase):
    FILES = {"pay.py": ["open_chargeback", "readChargebacks"], "desk.py": ["CLOSE_CHARGEBACK"]}

    def _join(self, keywords: dict[str, list[str]]) -> _Held:
        held = _Held(_rows(self.FILES, keywords))
        self.joined = join_sure(held.codec, "", PACK, faults_of, limits=LIMITS)
        return held

    def test_the_same_word_in_another_form_is_joined_and_says_who_did_it(self) -> None:
        held = self._join({"refund": ["환불", "Charge-Backs"]})
        self.assertEqual((self.joined.joined, _made(held.rows, "program")), (1, {"chargeback": "refund"}))
        term = next(t for t in held.rows.table("term") if t["term"] == "chargeback")
        self.assertEqual((term["confidence"], term["evidence"]), ("heuristic", "chosen by program: 3 rows"))

    def test_a_second_run_writes_nothing(self) -> None:
        held = self._join({"refund": ["chargebacks"]})
        self.assertEqual((join_sure(held.codec, "", PACK, faults_of, limits=LIMITS).joined, held.writes), (0, 1))

    def test_a_word_that_leads_there_as_it_stands_needs_no_row(self) -> None:
        self.assertEqual(self._join({"refund": ["chargeback"]}).writes, 0)

    def test_a_shared_piece_or_two_keywords_are_not_certain(self) -> None:
        for keywords in ({"charge": ["charge", "back"]}, {"refund": ["chargebacks"], "dispute": ["charge backs"]}):
            with self.subTest(keywords):
                self.assertEqual(self._join(keywords).writes, 0)

    def test_what_a_review_refuted_is_not_made_again(self) -> None:
        rows = _rows(self.FILES, {"refund": ["chargebacks"]})
        rows.set_table("term", [*rows.table("term"), {
            "term": "chargeback", "concept": "refund", "origin": "agent", "evidence": "", "confidence": "heuristic"}])
        with mock.patch("gungye_wiki.application.keywords_uc.refuted_rows", return_value={
                key for key in _keys(rows) if "chargeback" in key and "chargebacks" not in key}):
            held = _Held(rows)
            self.assertEqual((join_sure(held.codec, "", PACK, faults_of, limits=LIMITS).joined, held.writes), (0, 0))


def _keys(rows: Rows) -> list[str]:
    return [row_key_for_row("term", t) for t in rows.table("term")]


class _StandIn:
    """A server on this computer that answers as the service is documented to."""

    def __init__(self, choices: dict[str, tuple[object, object]] | None = None, *, status: int = 200, raw: bytes | None = None) -> None:
        self.bodies: list[dict] = []
        self.headers: list[dict[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.bodies.append(body)
                outer.headers.append({k.lower(): v for k, v in self.headers.items()})
                answers = {}
                for name, question in body["questions"].items():
                    for word, (choice, sure) in (choices or {}).items():
                        if f'"{word}"' in question["instructions"]:
                            answers[name] = {"type": "choice", "choice": choice, "confidence": sure, "probabilities": {}}
                data = raw if raw is not None else json.dumps({"model": "jev", "answers": answers}).encode()
                self.send_response(status)
                if status in (302, 307):
                    self.send_header("Location", f"http://localhost:{outer.port}/elsewhere")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self) -> "_StandIn":
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        opener = jev._opener()
        opener.add_handler(urllib.request.HTTPHandler())  # the stand-in speaks no TLS
        opener.add_handler(urllib.request.ProxyHandler({}))
        self.patches = contextlib.ExitStack()
        self.patches.enter_context(mock.patch.object(jev, "ADDRESS", f"http://127.0.0.1:{self.port}/v1/systemone"))
        self.patches.enter_context(mock.patch.object(jev, "_opener", return_value=opener))
        return self

    def __exit__(self, *_: object) -> None:
        self.patches.close()
        self.server.shutdown()
        self.server.server_close()


QUESTIONS = [Question("chargeback", 3, ("open_chargeback (app/desk.py)",), ("order", "refund")),
             Question("coupon", 3, ("add_coupon (app/cart.py)",), ("order", "refund"))]


class JevTest(unittest.TestCase):
    def test_words_and_names_of_keywords_are_all_that_is_sent(self) -> None:
        with _StandIn({"chargeback": ("refund", 0.93), "coupon": ("none", 0.9)}) as service:
            answers = jev.JevChooser(KEY).choose(QUESTIONS)
        self.assertEqual(answers, [Answer("chargeback", "refund", 0.93), Answer("coupon", "none", 0.9)])
        criteria = {"order": "order", "refund": "refund", "none": jev.NONE_OF_THEM, "nothing": jev.NO_SUBJECT}
        self.assertEqual(service.bodies, [{
            "model": jev.MODEL, "state": jev.STATE,
            "questions": {
                "w0": {"type": "choice", "instructions": jev.ASKED.format(word="chargeback"), "criteria": criteria},
                "w1": {"type": "choice", "instructions": jev.ASKED.format(word="coupon"), "criteria": criteria},
            }}])
        self.assertEqual(service.headers[0]["authorization"], f"Bearer {KEY}")

    def test_an_answer_that_was_not_offered_or_has_no_figure_is_none(self) -> None:
        for wrong in (("voucher", 0.99), ("refund", True), ("refund", "0.99"), ("refund", 7), ("refund", None), (["refund"], 0.9)):
            with self.subTest(wrong), _StandIn({"chargeback": wrong}):
                self.assertEqual(jev.JevChooser(KEY).choose(QUESTIONS), [])

    def test_every_failure_leaves_the_words_open_and_does_not_tell_the_key(self) -> None:
        for how in ({"status": 401}, {"status": 429}, {"status": 529}, {"raw": b"<html>"}, {"raw": b"[]"},
                    {"raw": b'{"answers": []}'}, {"raw": b" " * (jev.MOST_BYTES + 1)}):
            with self.subTest(str(how)[:40]), _StandIn(**how):
                chooser = jev.JevChooser(KEY)
                self.assertEqual(chooser.choose(QUESTIONS), [])
                self.assertTrue(chooser.problem)
                self.assertNotIn(KEY, chooser.problem)

    def test_no_redirect_is_followed(self) -> None:
        for status in (302, 307):
            with self.subTest(status), _StandIn(status=status) as service:
                self.assertEqual(jev.JevChooser(KEY).choose(QUESTIONS), [])
                self.assertEqual(len(service.bodies), 1)

    def test_a_service_that_is_silent_is_left_after_the_time_limit(self) -> None:
        import socket
        with socket.create_server(("127.0.0.1", 0)) as silent, _StandIn(), \
                mock.patch.object(jev, "ADDRESS", f"http://127.0.0.1:{silent.getsockname()[1]}/"), \
                mock.patch.object(jev, "SECONDS", 0.2):
            chooser = jev.JevChooser(KEY)
            self.assertEqual(chooser.choose(QUESTIONS), [])
        self.assertIn("in time", chooser.problem)

    def test_only_https(self) -> None:
        self.assertTrue(jev.ADDRESS.startswith("https://"))
        with self.assertRaises(OSError):
            jev._opener().open("http://127.0.0.1:9/", timeout=1)

    def test_after_a_failure_no_second_request(self) -> None:
        with mock.patch.object(jev, "MOST_OPTIONS_IN_ONE", 1), _StandIn(status=500) as service:
            jev.JevChooser(KEY).choose(QUESTIONS)
        self.assertEqual(len(service.bodies), 1)

    def test_many_options_are_asked_in_several_requests(self) -> None:
        with mock.patch.object(jev, "MOST_OPTIONS_IN_ONE", 1), _StandIn({"coupon": ("order", 0.9)}) as service:
            self.assertEqual(jev.JevChooser(KEY).choose(QUESTIONS), [Answer("coupon", "order", 0.9)])
        self.assertEqual(len(service.bodies), 2)


class _Says:
    name, most_options, most_questions = "Jev", 254, 200

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.asked: list[Question] = []

    def choose(self, questions: Sequence[Question]) -> list[Answer]:
        self.asked = list(questions)
        return self.answers


class AskOutsideTest(unittest.TestCase):
    def test_a_sure_choice_is_written_unreviewed_and_the_rest_stays_open(self) -> None:
        held = _Held(_shop())
        done = ask_outside(held.codec, "", PACK, faults_of, _Says(Answer("chargeback", "refund", 0.95), Answer("coupon", "refund", 0.5)), Settings(), limits=LIMITS)
        self.assertEqual((done.joined, _made(held.rows, "Jev")), (1, {"chargeback": "refund"}))
        self.assertEqual({t["confidence"] for t in held.rows.table("term")}, {"heuristic"})
        self.assertIn("coupon", [q.word for q in open_questions(held.rows, LIMITS)])

    def test_a_keyword_is_never_made(self) -> None:
        held = _Held(_shop())
        ask_outside(held.codec, "", PACK, faults_of, _Says(Answer("chargeback", "dispute", 1.0), Answer("coupon", "none", 1.0)), Settings(), limits=LIMITS)
        self.assertEqual((held.writes, [c["key"] for c in held.rows.table("concept")]), (0, ["refund"]))

    def test_words_that_look_private_are_not_asked(self) -> None:
        own = Settings(patterns=(("staff", "stf_[a-z]+"),), allowed=frozenset({("app", "people.py")}))
        rows = _rows({"a.py": ["send_010-1234-5678_reminder", "stf_walnut", "open_parcel"],
                      "b.py": ["send_reminder", "read_walnut", "close_parcel"],
                      "people.py": ["list_guest", "drop_guest"]}, {"refund": ["환불"], "stf_oak": ["oak"]})
        says = _Says()
        ask_outside(_Held(rows).codec, "", PACK, faults_of, says, own, limits=LIMITS)
        self.assertEqual([(q.word, q.options) for q in says.asked], [("parcel", ("refund",))])

    def test_without_a_keyword_only_the_fixed_choices_are_offered(self) -> None:
        says = _Says()
        ask_outside(_Held(_rows({"a.py": ["open_parcel", "close_parcel"]})).codec, "", PACK, faults_of, says, Settings(), limits=LIMITS)
        self.assertEqual([(q.word, q.options) for q in says.asked], [("parcel", ())])


class CommandTest(unittest.TestCase):
    """Run the explicit Jev phase before asking for a model packet."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Path(folder.name) / "settings"
        self.settings.mkdir(mode=0o700)
        env = {k: v for k, v in os.environ.items() if k != jev.KEY_NAME}
        patch = mock.patch.dict(os.environ, {**env, "GUNGYE_WIKI_CONFIG_DIR": str(self.settings)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def _on(self, text: str = 'use = "jev"\n', key: str = KEY) -> None:
        (self.settings / jev.SETTING).write_text(text, encoding="utf-8")
        (self.settings / jev.SETTING).chmod(0o600)
        if key:
            os.environ[jev.KEY_NAME] = key

    def _ask(
        self,
        visibility: str = "public",
        rows: Rows | None = None,
        *,
        name: str = "my-notes",
        kb_id: str = "",
        kb_dir: Path | None = None,
        expected: int = 0,
    ) -> tuple[dict, str]:
        self.held = _Held(rows or _rows(
            {"pay.py": ["settle_chargeback", "drop_coupon"], "desk.py": ["open_chargeback", "show_coupon", "add_parcel", "send_parcel"]},
            {"refund": ["chargebacks"], "discount": ["할인"]}))
        identity = SimpleNamespace(visibility=visibility, name=name, id=kb_id)
        ctx = SimpleNamespace(
            codec=self.held,
            dump_dir="",
            pack=PACK,
            check_rows=faults_of,
            kb_dir=kb_dir or Path(self.enterContext(tempfile.TemporaryDirectory())),
            fs=LocalFS(),
            clock=SimpleNamespace(now=lambda: datetime.now(timezone.utc)),
            cfg=SimpleNamespace(personal=Settings(), identity=identity),
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if jev.jev_enabled():
                settled = words_script._keywords(cast(KBContext, ctx), argparse.Namespace(jev=True, ask=False, answers="", decisions=False))
                self.assertEqual(settled, int(expected != 0))
            self.assertEqual(words_script._keywords(cast(KBContext, ctx), argparse.Namespace(ask=True, answers="", decisions=False)), expected)
        self.assertNotIn(KEY, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue() or "{}"), err.getvalue()

    def test_program_then_jev_then_the_rest(self) -> None:
        self._on()
        with _StandIn({"coupon": ("discount", 0.97), "parcel": ("none", 0.97)}) as service:
            said, told = self._ask()
        self.assertEqual([q["word"] for q in said["questions"]], ["parcel"])
        self.assertIn("words: program=1 jev=2 model=0 unasked=0", told)
        self.assertIn("api.typesafe.ai", told)
        self.assertEqual((_made(self.held.rows, "program"), _made(self.held.rows, "Jev")),
                         ({"chargeback": "refund"}, {"coupon": "discount"}))
        self.assertNotIn("chargeback", json.dumps(service.bodies))

    def test_off_unless_the_user_says_so(self) -> None:
        os.environ[jev.KEY_NAME] = KEY
        with _StandIn() as service:
            said, told = self._ask()
        self.assertEqual((service.bodies, len(said["questions"])), ([], 2))
        self.assertIn("words: program=1 jev=off model=2 unasked=0", told)

    def test_nothing_is_sent_for_a_wiki_that_does_not_say_it_is_public(self) -> None:
        self._on()
        for visibility in ("private", ""):
            with self.subTest(visibility), _StandIn() as service:
                _, told = self._ask(visibility, expected=5)
                self.assertEqual(service.bodies, [])
                self.assertIn("nothing was sent", told)

    def test_private_wiki_opts_in_with_allow_private_or_allow_kbs(self) -> None:
        self._on('use = "jev"\nallow_private = true\n')
        with _StandIn({"coupon": ("discount", 0.97), "parcel": ("none", 0.97)}) as service:
            said, told = self._ask("private")
        self.assertTrue(service.bodies)
        self.assertIn("words: program=1 jev=2", told)
        self.assertNotIn("coupon", [q["word"] for q in said["questions"]])

        self._on('use = "jev"\nallow_kbs = ["my-notes"]\n')
        with _StandIn({"coupon": ("discount", 0.97), "parcel": ("none", 0.97)}) as service:
            _, told = self._ask("private", name="my-notes")
        self.assertTrue(service.bodies)
        self.assertIn("words: program=1 jev=2", told)

        with _StandIn() as service:
            _, told = self._ask("private", name="other-notes", expected=5)
        self.assertEqual(service.bodies, [])
        self.assertIn("nothing was sent", told)

    def test_deny_kbs_blocks_even_public_or_opted_in_wikis(self) -> None:
        self._on('use = "jev"\nallow_private = true\nallow_kbs = ["work-internal"]\ndeny_kbs = ["*internal*"]\n')
        with _StandIn() as service:
            _, told = self._ask("public", name="work-internal", expected=5)
        self.assertEqual(service.bodies, [])
        self.assertIn("excluded by deny_kbs", told)

        with tempfile.TemporaryDirectory() as folder:
            kb_dir = Path(folder) / "team-internal" / "kb"
            kb_dir.mkdir(parents=True)
            with _StandIn() as service:
                _, told = self._ask("public", name="harmless", kb_dir=kb_dir, expected=5)
        self.assertEqual(service.bodies, [])
        self.assertIn("excluded by deny_kbs", told)

        rows = _rows({"pay.py": ["settle_chargeback", "drop_coupon", "show_coupon"]}, {"refund": ["chargebacks"]})
        rows.set_table("source", [{
            "name": "src-internal", "kind": "code", "location": "../internal-repo",
            "main_branch": "main", "settings_json": "{}",
        }])
        with _StandIn() as service:
            _, told = self._ask("public", rows=rows, name="harmless", expected=5)
        self.assertEqual(service.bodies, [])
        self.assertIn("excluded by deny_kbs", told)

    def test_invalid_opt_in_types_fail_closed(self) -> None:
        for text in (
            'use = "jev"\nallow_private = "yes"\n',
            'use = "jev"\nallow_kbs = "my-notes"\n',
            'use = "jev"\ndeny_kbs = 1\n',
        ):
            with self.subTest(text=text), _StandIn() as service:
                self._on(text)
                _, told = self._ask("public", name="my-notes", expected=5)
                self.assertEqual(service.bodies, [])
                self.assertIn("nothing was sent", told)

    def test_a_setting_that_does_not_count_or_no_key_sends_nothing(self) -> None:
        cases = [('use = "other"\n', KEY), ("use = \n", KEY), ('use = "jev"\n', ""), ('use = "jev"\n', "two\nlines")]
        for text, key in cases:
            with self.subTest(text=text, key=bool(key)), _StandIn() as service:
                os.environ.pop(jev.KEY_NAME, None)
                self._on(text, key)
                enabled = jev.jev_enabled()
                said, told = self._ask(expected=5 if enabled else 0)
                self.assertEqual(service.bodies, [])
                if enabled:
                    self.assertEqual(said, {})
                    self.assertIn("nothing was sent", told)
                else:
                    self.assertEqual(len(said["questions"]), 2)
                    self.assertIn("Jev is off", told)

    @unittest.skipUnless(hasattr(os, "getuid"), "no such rights here")
    def test_a_setting_that_others_can_write_does_not_count(self) -> None:
        self._on()
        (self.settings / jev.SETTING).chmod(0o666)
        with _StandIn() as service:
            _, told = self._ask()
        self.assertEqual(service.bodies, [])
        self.assertIn("Jev is off", told)
        self.assertIn("does not count", jev.jev_of_this_user(lambda: "public")[1])

    def test_when_jev_fails_the_model_is_blocked(self) -> None:
        self._on()
        with _StandIn(status=401):
            said, told = self._ask(expected=5)
        self.assertEqual(said, {})
        self.assertIn("words: program=1 jev=2 model=0 unasked=2", told)
        self.assertIn("401", told)

    def test_the_help_says_what_leaves_the_computer(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            words_script.main(["--help"])
        said = " ".join(out.getvalue().split())
        for part in (jev.SETTING, jev.KEY_NAME, "words of names and names of keywords", "no code, path, id or text"):
            self.assertIn(part, said)


if __name__ == "__main__":
    unittest.main()
