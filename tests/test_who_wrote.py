"""Whether one AI session wrote a row and recorded its review: what is stored of it, what people are told, and what keeps it."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.ai_session import session_here
from gungye_wiki.adapters.clock import FixedClock
from gungye_wiki.adapters.codec import journal
from gungye_wiki.adapters.codec.sqldump import parse_line
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.gateway import record_row
from gungye_wiki.application.removal_uc import delete_rows, restore_rows
from gungye_wiki.application.review_uc import NOT_KNOWN, ONE_SESSION, add_review_verdict, told_of_sessions
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.row_time import line_problem, said_by, settle, stamp
from gungye_wiki.domain.who_wrote import agreed, sealed, who_of, with_who
from scripts._wiring import make_codec
from gungye_wiki.adapters.store.first import RowsFirst

ROOT = Path(__file__).resolve().parents[1]
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
NOW = datetime(2026, 12, 25, 1, 2, 3, tzinfo=timezone.utc)
AT = "2026-12-25T01:02:03Z"
KEY = "node:policy_rule.a"
SOURCE = {"name": "docs", "kind": "doc", "location": "../docs", "main_branch": "main", "settings_json": "{}"}
PROOF = {"kind": "doc", "source": "docs", "locator_json": {"doc_id": "a.md", "heading_path": ["A"]}, "anchor_json": {"sha256": "0" * 64}}
A, B = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"


def node(summary: str = "seven days", origin: str = "agent") -> dict[str, str]:
    return {"id": "policy_rule.a", "type": "policy_rule", "label": "refunds", "summary": summary, "attrs_json": '{"doc_id":"a.md"}', "origin": origin, "confidence": "heuristic"}


def review(number: int = 1, by: str = "t") -> dict[str, object]:
    return {"row_key": KEY, "round": number, "verdict": "pass", "row_sha256": "0" * 64, "reason": "r", "reviewer_checklist_version": by, "reviewed_at": AT}


class TestTheLine(unittest.TestCase):
    """The rules alone, in memory."""

    def after(self, stored: dict, new: dict, times: dict | None = None, session: str = "a" * 12, **more: object) -> dict:
        return stamp(Rows(stored), Rows(new), {k: [v] for k, v in (times or {}).items()}, NOW, session=session, **more)  # type: ignore[arg-type]

    def test_only_the_line_of_a_row_of_an_ai_is_longer(self) -> None:
        for origin, who in (("agent", "." + "a" * 12), ("extract", ""), ("owner", "")):
            row = node(origin=origin)
            self.assertEqual(self.after({}, {"node": [row]})[KEY]["said"], said_by("node", row, ()) + who)

    def test_who_changes_the_content_is_the_writer_and_the_reviewer_goes(self) -> None:
        first = self.after({}, {"node": [node()]})
        both = self.after({"node": [node()]}, {"node": [node()], "review": [review()]}, first, "b" * 12)
        self.assertEqual(who_of(both[KEY]["said"]), ("a" * 12, "b" * 12))
        sure = {**node(), "confidence": "confirmed"}
        self.assertEqual(self.after({"node": [node()], "review": [review()]}, {"node": [sure], "review": [review()]}, both, "c" * 12)[KEY], both[KEY])
        changed = self.after({"node": [node()], "review": [review()]}, {"node": [node("ten")], "review": [review()]}, both, "c" * 12)
        self.assertEqual(who_of(changed[KEY]["said"]), ("c" * 12, ""))

    def test_a_later_review_takes_the_place_of_the_one_before(self) -> None:
        times = self.after({"node": [node()]}, {"node": [node()], "review": [review()]}, self.after({}, {"node": [node()]}))
        for later, session in ((review(2, "person"), "b" * 12), (review(2), "")):
            now = self.after({"node": [node()], "review": [review()]}, {"node": [node()], "review": [review(), later]}, times, session)
            self.assertEqual(who_of(now[KEY]["said"]), ("a" * 12, ""))

    def test_a_renamed_row_keeps_them(self) -> None:
        times = self.after({"node": [node()]}, {"node": [node()], "review": [review()]}, self.after({}, {"node": [node()]}))
        other = {**node(), "id": "policy_rule.b"}
        now = self.after({"node": [node()], "review": [review()]}, {"node": [other], "review": [{**review(), "row_key": "node:policy_rule.b"}]}, times,
                         "c" * 12, moved={"node:policy_rule.b": [KEY]})
        self.assertEqual(who_of(now["node:policy_rule.b"]["said"]), ("a" * 12, "a" * 12))

    def test_lines_of_two_branches(self) -> None:
        said = said_by("node", node(), ())

        def line(who: tuple[str, str], at: str = AT, content: str = said) -> dict[str, str | None]:
            return {"row_key": KEY, "created_at": AT, "updated_at": at, "said": with_who(content, who)}

        w, x, r = "a" * 12, "b" * 12, "c" * 12
        for lines, told in (
            ([line((w, "")), line((w, r))], (w, r)),  # one side had it reviewed
            ([line((w, r)), line((w, x))], (w, "")),  # both did: nobody knows which one was last
            ([line((w, r)), line((x, ""), content="0" * 16)], (w, r)),  # the other line is about another content
            ([line((w, "")), line((x, ""), "2026-12-26T00:00:00Z")], (x, "")),
        ):
            for some in (lines, lines[::-1]):
                self.assertEqual(settle(KEY, some, said)["said"], with_who(said, told))
        self.assertEqual(agreed([]), ("", ""))

    def test_a_line_that_says_something_else_is_refused(self) -> None:
        line = {"row_key": KEY, "created_at": AT, "updated_at": AT, "said": ""}
        for said, good in (("0" * 16, True), ("0" * 16 + "." + "a" * 12, True), ("0" * 16 + ("." + "a" * 12) * 2, True), ("0" * 16 + ".", False),
                           ("0" * 16 + "." + A, False), ("0" * 16 + ("." + "a" * 12) * 3, False)):
            self.assertEqual(line_problem("row_time", {**line, "said": said}) == "", good, said)

    def test_bytes_of_a_thousand_rows(self) -> None:
        """Rows of programs cost nothing, one of an AI 13 bytes, and 13 more once an AI has reviewed it."""
        row = said_by("node", node(), ())
        self.assertEqual([len(with_who(row, who) or "") - len(row) for who in (("", ""), ("a" * 12, ""), ("a" * 12, "b" * 12))], [0, 13, 26])


class TestTheNumber(unittest.TestCase):
    def test_what_the_tools_hand_over(self) -> None:
        self.assertEqual(session_here({"HOME": "/x"}), "")
        one, inner = session_here({"CLAUDE_CODE_SESSION_ID": A}), session_here({"CLAUDE_CODE_SESSION_ID": A, "CODEX_THREAD_ID": B})
        self.assertTrue(one and inner and one != inner)  # a tool that another one started is another session

    def test_it_is_another_one_in_another_wiki(self) -> None:
        self.assertNotEqual(sealed("one", A), sealed("two", A))
        self.assertEqual((sealed("", A), sealed("one", "")), ("", ""))


class TestAWiki(unittest.TestCase):
    form = "sqldump-5"

    def setUp(self) -> None:
        home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        self.dumps = home / "kb" / "dumps"
        self.dumps.mkdir(parents=True)
        self.enterContext(mock.patch.object(journal.os, "fsync"))

    def codec(self, session: str):
        return make_codec(self.form, None, FixedClock(NOW), RowsFirst(lambda: None, PACK), sealed("wiki", session))

    def written(self, session: str) -> None:
        for table, row, cited in (("source", SOURCE, None), ("node", node(), [PROOF])):
            done = record_row(self.codec(session), str(self.dumps), PACK, faults_of, table, row, cited)
            self.assertTrue(done.ok, done.error)

    def reviewed(self, session: str, by_person: bool = True) -> str:
        codec, dumps = self.codec(session), str(self.dumps)
        done = add_review_verdict(codec, FixedClock(NOW), dumps, PACK, faults_of, row_key=KEY, verdict="unresolved", reason="r", by_person=by_person)
        self.assertTrue(done.ok, done.error)
        return told_of_sessions(codec, dumps, KEY)

    def line(self) -> dict:
        text = "".join(path.read_text(encoding="utf-8") for path in sorted(self.dumps.rglob("*.sql")) if "row_time" in str(path))
        return next(row for row in (parse_line(line, "row_time") for line in text.splitlines()) if row["row_key"] == KEY)

    def test_what_people_are_told(self) -> None:
        self.written(A)
        for session, by_person, told in ((A, False, ONE_SESSION), (B, False, ""), ("", False, NOT_KNOWN), (A, True, "")):
            self.assertEqual(self.reviewed(session, by_person), told, (session, by_person))
        for path in self.dumps.rglob("*.sql"):
            self.assertNotIn(A, path.read_text(encoding="utf-8"))
            self.assertNotIn(A[:8], path.read_text(encoding="utf-8"))

    def test_nothing_is_said_where_the_writer_is_unknown(self) -> None:
        self.written("")
        self.assertEqual(self.reviewed(A, False), "")
        self.assertNotIn(".", self.line()["said"])

    def test_deleted_and_brought_back(self) -> None:
        self.written(A)
        self.reviewed(B, False)
        before = self.line()
        self.assertEqual(who_of(before["said"]), (sealed("wiki", A), sealed("wiki", B)))
        gone = delete_rows(self.codec("c"), str(self.dumps), PACK, FixedClock(NOW), [KEY], reason="wrong", apply=True)
        self.assertTrue(gone.ok, gone.error)
        back = restore_rows(self.codec("c"), str(self.dumps), PACK, FixedClock(NOW), [KEY], faults_of, apply=True)
        self.assertTrue(back.ok, back.error)
        self.assertEqual(self.line(), before)


class TestTheFormatBefore(TestAWiki):
    form = "sqldump-4"

    def test_what_people_are_told(self) -> None:
        self.written(A)
        self.assertEqual(self.reviewed(A, False), "")
        self.assertNotIn(".", self.line()["said"])

    def test_deleted_and_brought_back(self) -> None:
        self.written(A)
        before = self.line()
        delete_rows(self.codec(B), str(self.dumps), PACK, FixedClock(NOW), [KEY], reason="wrong", apply=True)
        self.assertNotIn('"who"', (self.dumps / "deleted_row.sql").read_text(encoding="utf-8"))
        restore_rows(self.codec(B), str(self.dumps), PACK, FixedClock(NOW), [KEY], faults_of, apply=True)
        self.assertEqual(self.line(), before)


if __name__ == "__main__":
    unittest.main()
