"""Who gives a word its keyword: the program where it is certain, then Jev when the user turned it on,
and the assistant gets what both leave open."""

from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.chooser import jev  # noqa: E402
from kagkit.application.keywords_uc import ask_outside, join_sure, open_questions  # noqa: E402
from kagkit.domain.keyword_choice import Answer, Question  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.personal_data import Settings  # noqa: E402
from kagkit.domain.row_hash import row_key_for_row  # noqa: E402
from tests.test_keyword_choice import LIMITS, PACK, _Held, _rows, _shop  # noqa: E402

KEY = "invented-key-for-the-stand-in"


def _made(rows: Rows, by: str) -> dict[str, str]:
    return {t["term"]: t["concept"] for t in rows.table("term") if t["evidence"].startswith(f"chosen by {by}:")}


class ProgramTest(unittest.TestCase):
    FILES = {"pay.py": ["open_chargeback", "readChargebacks"], "desk.py": ["CLOSE_CHARGEBACK"]}

    def _join(self, keywords: dict[str, list[str]]) -> _Held:
        held = _Held(_rows(self.FILES, keywords))
        self.joined = join_sure(held, "", PACK, limits=LIMITS)
        return held

    def test_the_same_word_in_another_form_is_joined_and_says_who_did_it(self) -> None:
        held = self._join({"refund": ["환불", "Charge-Backs"]})
        self.assertEqual((self.joined.joined, _made(held.rows, "program")), (1, {"chargeback": "refund"}))
        term = next(t for t in held.rows.table("term") if t["term"] == "chargeback")
        self.assertEqual((term["confidence"], term["evidence"]), ("heuristic", "chosen by program: 3 rows"))

    def test_a_second_run_writes_nothing(self) -> None:
        held = self._join({"refund": ["chargebacks"]})
        self.assertEqual((join_sure(held, "", PACK, limits=LIMITS).joined, held.writes), (0, 1))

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
        with mock.patch("kagkit.application.keywords_uc.refuted_rows", return_value={
                key for key in _keys(rows) if "chargeback" in key and "chargebacks" not in key}):
            held = _Held(rows)
            self.assertEqual((join_sure(held, "", PACK, limits=LIMITS).joined, held.writes), (0, 0))


def _keys(rows: Rows) -> list[str]:
    return [row_key_for_row("term", t) for t in rows.table("term")]


class _StandIn:
    """A server on this computer that answers as the service is documented to."""

    def __init__(self, choices: dict[str, tuple[str, object]] | None = None, *, status: int = 200, raw: bytes | None = None) -> None:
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
        self.patches = [mock.patch.object(jev, "ADDRESS", f"http://127.0.0.1:{self.port}/v1/systemone"),
                        mock.patch.object(jev, "_opener", return_value=opener)]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *_: object) -> None:
        for patch in self.patches:
            patch.stop()
        self.server.shutdown()
        self.server.server_close()


QUESTIONS = [Question("chargeback", 3, ("open_chargeback (app/desk.py)",), ("order", "refund")),
             Question("coupon", 3, ("add_coupon (app/cart.py)",), ("order", "refund"))]


class JevTest(unittest.TestCase):
    def test_words_and_names_of_keywords_are_all_that_is_sent(self) -> None:
        with _StandIn({"chargeback": ("refund", 0.93), "coupon": ("none", 0.9)}) as service:
            answers = jev.JevChooser(KEY).choose(QUESTIONS)
        self.assertEqual(answers, [Answer("chargeback", "refund", 0.93), Answer("coupon", "none", 0.9)])
        criteria = {"order": "order", "refund": "refund", "none": jev.NONE_OF_THEM}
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
        self.answers, self.asked = list(answers), []

    def choose(self, questions):
        self.asked = list(questions)
        return self.answers


class AskOutsideTest(unittest.TestCase):
    def test_a_sure_choice_is_written_unreviewed_and_the_rest_stays_open(self) -> None:
        held = _Held(_shop())
        done = ask_outside(held, "", PACK, _Says(Answer("chargeback", "refund", 0.95), Answer("coupon", "refund", 0.5)), Settings(), limits=LIMITS)
        self.assertEqual((done.joined, _made(held.rows, "Jev")), (1, {"chargeback": "refund"}))
        self.assertEqual({t["confidence"] for t in held.rows.table("term")}, {"heuristic"})
        self.assertIn("coupon", [q.word for q in open_questions(held.rows, LIMITS)])

    def test_a_keyword_is_never_made(self) -> None:
        held = _Held(_shop())
        ask_outside(held, "", PACK, _Says(Answer("chargeback", "dispute", 1.0), Answer("coupon", "none", 1.0)), Settings(), limits=LIMITS)
        self.assertEqual((held.writes, [c["key"] for c in held.rows.table("concept")]), (0, ["refund"]))

    def test_words_that_look_private_are_not_asked(self) -> None:
        own = Settings(patterns=(("staff", "stf_[a-z]+"),), allowed=frozenset({("app", "people.py")}))
        rows = _rows({"a.py": ["send_010-1234-5678_reminder", "stf_walnut", "open_parcel"],
                      "b.py": ["send_reminder", "read_walnut", "close_parcel"],
                      "people.py": ["list_guest", "drop_guest"]}, {"refund": ["환불"], "stf_oak": ["oak"]})
        says = _Says()
        ask_outside(_Held(rows), "", PACK, says, own, limits=LIMITS)
        self.assertEqual([(q.word, q.options) for q in says.asked], [("parcel", ("refund",))])

    def test_without_a_keyword_nothing_is_asked(self) -> None:
        says = _Says()
        ask_outside(_Held(_rows({"a.py": ["open_parcel", "close_parcel"]})), "", PACK, says, Settings(), limits=LIMITS)
        self.assertEqual(says.asked, [])


if __name__ == "__main__":
    unittest.main()
