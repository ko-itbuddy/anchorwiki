"""A question to the work log costs what it shows: no dump is read whole, no day that the index saw is opened, no table is scanned."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import unittest
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from unittest import mock

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters import log_rows
from kagkit.adapters.log_rows import AT_ONCE, LogRows, not_seen
from kagkit.application import log_index_uc
from scripts import log
from tests import test_log_ask

QUESTIONS = (
    ("ask", "--type", "todo", "--open"),
    ("ask", "환불"),
    ("report", "--day", "2026-12-14"),
    ("lessons", "공휴일"),
    ("lessons", "--project", "shop"),
    ("lessons", "--files", "src/refund.py"),
)


class TestWhatAQuestionReads(test_log_ask.AskCase):
    @contextmanager
    def _days_read(self) -> Iterator[list[str]]:
        read: list[str] = []
        real = log_index_uc.read_day

        def spy(doc: str, text: str) -> object:
            read.append(doc)
            return real(doc, text)

        with mock.patch.object(log_index_uc, "read_day", spy):
            yield read

    def test_no_question_reads_a_dump_whole_or_opens_a_day_that_the_index_saw(self) -> None:
        for question in QUESTIONS:
            self.said(*question)  # keeps the checked view
        whole = AssertionError("a question read all dumps")
        for question in QUESTIONS:
            with (
                self.subTest(question=question), self._days_read() as days,
                mock.patch.object(SqlDumpCodec, "read", side_effect=whole), mock.patch.object(SqlDumpCodec, "load", side_effect=whole),
            ):
                self.said(*question)
                self.assertEqual(days, [])

    def test_only_a_changed_day_is_read_and_its_new_line_is_told(self) -> None:
        day = self.kb / "log" / "2026-12-17.md"
        day.write_text(day.read_text(encoding="utf-8") + "\n## 미룬 일\n- [shop] 새 줄 (by: agent)\n", encoding="utf-8")
        with self._days_read() as days:
            self.assertIn("1 line(s) are not in this answer yet (2026-12-17.md:", self.said("ask", "--type", "done"))
        self.assertEqual(days, ["2026-12-17.md"])

    def test_a_changed_day_of_the_same_size_and_time_is_new(self) -> None:
        folder, rows, day = self.kb / "log", self.kb / "dumps", self.kb / "log" / "2026-12-17.md"
        for disk, told in (("tells when a file was changed", log_rows.changed_ns), ("does not", lambda *_: 0)):
            with self.subTest(disk), mock.patch.object(log_rows, "changed_ns", told):
                self.call(log, "index", "--kb", str(self.kb))
                self.assertEqual(not_seen(self.kb, folder, rows)[0], [])
                before, text = day.stat(), day.read_bytes()
                time.sleep(0.02)  # a disk counts the times in steps: two writes within one have the same time
                day.write_bytes(text[:-2] + bytes([text[-2] ^ 1]) + text[-1:])
                os.utime(day, ns=(before.st_atime_ns, before.st_mtime_ns))
                self.assertEqual((day.stat().st_size, day.stat().st_mtime_ns), (before.st_size, before.st_mtime_ns))
                self.assertEqual(not_seen(self.kb, folder, rows)[0], ["2026-12-17.md"])
                day.write_bytes(text)

    def test_a_line_that_was_left_out_is_told_every_time(self) -> None:
        self.write("# 2026-12-16\n\n## 한 일\n- 프로젝트가 없는 줄\n", "2026-12-16.md")
        self.call(log, "index", "--kb", str(self.kb))
        for _ in range(2):
            with self._days_read() as days:
                self.assertIn("2026-12-16.md:4", self.said("ask", "--type", "done"))
            self.assertEqual(days, [])

    def test_rows_that_changed_without_an_index_make_every_day_count_as_new(self) -> None:
        folder, rows = self.kb / "log", self.kb / "dumps"
        self.assertEqual(not_seen(self.kb, folder, rows), ([], []))
        node = rows / "node.sql"
        node.write_bytes(node.read_bytes())
        self.assertEqual(not_seen(self.kb, folder, rows)[0], ["2026-12-14.md", "2026-12-17.md"])

    def test_a_note_that_cannot_be_read_counts_as_none(self) -> None:
        folder, rows, note = self.kb / "log", self.kb / "dumps", self.kb / ".state" / "log-read.json"
        for text in ("", "[]", "{}", '{"rows": {}, "days": {"2026-12-14.md": 1}}'):
            note.write_text(text, encoding="utf-8")
            self.assertEqual(len(not_seen(self.kb, folder, rows)[0]), 2, text)

    def test_every_statement_uses_an_index(self) -> None:
        ran: list[str] = []
        connect = sqlite3.connect

        def watched(*args: object, **options: object) -> sqlite3.Connection:
            conn = connect(*args, **options)
            conn.set_trace_callback(ran.append)
            return conn

        with log._rows(log._open(str(self.kb), asks=True)) as rows, closing(sqlite3.connect(rows._path)) as conn:
            with mock.patch("sqlite3.connect", watched):
                rows.nodes(["a", "b"]), rows.reviews(["a"]), rows.corrections(["a"]), rows.holding("area"), rows.named("area", "x")
            statements = [said for said in ran if said.startswith("SELECT")]
            self.assertEqual(len(statements), 6)
            for asked in statements:
                steps = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + asked)]
                with self.subTest(asked=asked):
                    self.assertTrue(steps)
                    self.assertEqual([s for s in steps if not s.startswith("SEARCH") or "USING" not in s], [])


class TestManyKeys(unittest.TestCase):
    def test_more_keys_than_one_statement_takes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "many.db"
            with closing(sqlite3.connect(file)) as conn:
                conn.execute("CREATE TABLE node (id TEXT PRIMARY KEY, type TEXT, confidence TEXT, attrs_json TEXT)")
                conn.executemany("INSERT INTO node VALUES (?, 'done', 'heuristic', '{}')", [(f"n{i}",) for i in range(AT_ONCE + 7)])
                conn.commit()
            self.assertEqual(len(LogRows(file).nodes(f"n{i}" for i in range(AT_ONCE + 9))), AT_ONCE + 7)
            self.assertEqual(LogRows(file).nodes([]), {})
