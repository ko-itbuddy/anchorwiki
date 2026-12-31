"""Dump codec contract suite run against every registered DumpCodec adapter."""

from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.folders import keep_dumps_in_git  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import state_in  # noqa: E402
from tests.living_codec import WITH_TEXT, WikiCodec, format_of, said_by_files  # noqa: E402
from gungye_wiki.domain import model, redaction, row_uids  # noqa: E402
from gungye_wiki.domain.model import DUMP_FORMATS, TABLE_SPECS, Rows, local_columns  # noqa: E402
from scripts._wiring import make_codec  # noqa: E402


def _codec() -> WikiCodec:
    """With a clock that stands still: every row is kept with the time of its write. Its files hold every column."""
    return WikiCodec(dump_format=WITH_TEXT, clock=FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc)))


def rows_of(dumps: Path, form: str) -> dict[str, list[dict[str, Any]]]:
    """What a program that has this format reads there."""
    return state_in(dumps, {path.stem: path.read_bytes() for path in dumps.glob("*.sql")}, DUMP_FORMATS[form], form).rows.to_dict()


def fingerprint_of(files: dict[str, bytes]) -> str:
    """Name and git's number of each file that holds something, by their names."""
    def number(data: bytes) -> str:
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

    lines = sorted((name.removesuffix(".sql"), number(data.replace(b"\r\n", b"\n"))) for name, data in files.items() if data)
    return hashlib.sha256("".join(f"{name}\0{blob}\0" for name, blob in lines).encode()).hexdigest()


class TestCodecContract(unittest.TestCase):
    def test_roundtrip_byte_identical_with_special_chars(self) -> None:
        rows = Rows.empty()
        rows.upsert(
            "source",
            {
                "name": "s1",
                "kind": "doc",
                "location": "../docs",
                "main_branch": None,
                "settings_json": '{"note":"a\'b"}',
            },
        )
        rows.upsert(
            "chunk",
            {
                "chunk_id": "c_multiline",
                "source": "s1",
                "locator_json": '{"doc_id":"d1","paragraph":1,"section":"환불 정책"}',
                "anchor_json": '{"sha256":"abc"}',
                "parent_id": None,
                "text": "첫 줄 '인용'\n두 번째 줄\n세 번째 줄",
            },
        )
        rows.upsert(
            "node",
            {
                "id": "n2",
                "type": "policy_rule",
                "label": "부분 환불",
                "summary": "쿠폰 주문은 '할인' 차감\n후 환불",
                "attrs_json": '{"doc_id":"d1","section":"쿠폰"}',
                "origin": "agent",
                "confidence": "heuristic",
            },
        )
        rows.upsert(
            "node",
            {
                "id": "n1",
                "type": "policy_rule",
                "label": "환불 기간",
                "summary": "7일 이내",
                "attrs_json": '{"doc_id":"d1"}',
                "origin": "owner",
                "confidence": "heuristic",
            },
        )

        for codec in (_codec(),):
            with self.subTest(codec=codec.name), tempfile.TemporaryDirectory() as tmp:
                d1 = Path(tmp) / "w1"
                d2 = Path(tmp) / "w2"
                codec.write(str(d1), rows)
                self.assertEqual(codec.check_format(str(d1)), [])

                loaded = codec.read(str(d1))
                kept = rows.copy()  # what a format keeps out of the files is None in what is read from them
                kept.set_table("chunk", [{**c, **dict.fromkeys(local_columns(codec.dump_format, "chunk"))} for c in rows.table("chunk")])
                self.assertEqual(loaded.to_dict(), kept.to_dict())

                # Second write is byte-identical.
                codec.write(str(d2), loaded)
                self.assertEqual(codec.fingerprint(str(d1)), codec.fingerprint(str(d2)))
                for f1 in sorted(d1.iterdir()):
                    f2 = d2 / f1.name
                    self.assertTrue(f2.exists())
                    self.assertEqual(f1.read_bytes(), f2.read_bytes())

                # Empty directory fails format check.
                empty_dir = Path(tmp) / "empty"
                empty_dir.mkdir()
                self.assertEqual(codec.check_format(str(empty_dir)), ["empty input"])


# What a program that knows only this format reads and writes. It never changes.
SQLDUMP_2 = ("source node edge evidence chunk chunk_node concept concept_rel term node_concept review schema_migration").split()
MEMO = """INSERT INTO "memo" ("subject", "reason", "uid") VALUES ('a', 'b', '0000000000001');\n"""
TABLES = [*SQLDUMP_2, "row_time", "note", "deleted_row"]


class TestTablesOfAFormat(unittest.TestCase):
    """A table that comes with a newer format does not touch the KBs of this one."""

    def setUp(self) -> None:
        self.dumps = Path(self.enterContext(tempfile.TemporaryDirectory())) / "dumps"
        self.rows = Rows.empty()
        self.rows.upsert("source", {"name": "s1", "kind": "doc", "location": "../docs", "main_branch": None, "settings_json": "{}"})
        WikiCodec(dump_format="sqldump-5").write(str(self.dumps), self.rows)  # the stand-in below is a newer format of whole lines

    def content(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in self.dumps.iterdir()}

    def with_a_newer_format(self) -> None:
        """This program as it will be when a later format has the table `memo`."""
        self.enterContext(mock.patch.dict(TABLE_SPECS, memo=(("subject", "reason"), ("subject",))))
        for module in (model, redaction, row_uids):
            self.enterContext(mock.patch.object(module, "TABLE_ORDER", (*SQLDUMP_2, "former_name", "memo")))
        self.enterContext(mock.patch.dict(DUMP_FORMATS, {"sqldump-new": (*SQLDUMP_2, "former_name", *TABLES[len(SQLDUMP_2):], "memo")}))

    def test_the_format_has_the_tables_it_always_had(self) -> None:
        self.assertEqual({name: list(tables) for name, tables in DUMP_FORMATS.items()}, dict.fromkeys(("sqldump-4", "sqldump-5", "sqldump-6"), [*SQLDUMP_2, "former_name", *TABLES[len(SQLDUMP_2):]]))

    def test_a_kb_keeps_its_files_and_its_fingerprint(self) -> None:
        before = self.content()
        self.assertEqual(set(before), {f"{table}.sql" for table in (*SQLDUMP_2, "row_time")})
        said = fingerprint_of(before)
        self.with_a_newer_format()
        codec = WikiCodec(dump_format="sqldump-5")
        self.assertEqual(codec.fingerprint(str(self.dumps)), said)
        self.assertEqual(codec.load(str(self.dumps)).fingerprint, said)
        codec.write(str(self.dumps), codec.read(str(self.dumps)))
        self.assertEqual(self.content(), before)

    def test_a_format_refuses_what_it_has_no_table_for(self) -> None:
        before = self.content()
        self.with_a_newer_format()
        state = said_by_files(str(self.dumps), "sqldump-5")
        rows = Rows({**state.rows.to_dict(), "memo": [{"subject": "a", "reason": "private words"}]})
        with self.assertRaisesRegex(ValueError, "no table for memo") as caught:
            make_codec("sqldump-4").beside(state, rows, state.deletions)
        self.assertNotIn("private words", str(caught.exception))
        self.assertEqual(self.content(), before)
        (self.dumps / "memo.sql").write_text(MEMO, encoding="utf-8")
        for read in (lambda c: c.read(str(self.dumps)), lambda c: c.look(str(self.dumps), "node").__enter__()):
            with self.assertRaisesRegex(ValueError, "unknown dump table file: memo.sql .*update Gungye Wiki") as caught:
                read(WikiCodec(dump_format="sqldump-5"))
            self.assertNotRegex(str(caught.exception), "away|delete|remove")  # its rows are nowhere else
        with self.assertRaisesRegex(ValueError, "unknown dump table file: memo.sql .*update Gungye Wiki"), WikiCodec(dump_format="sqldump-5").change(str(self.dumps)):
            pass
        self.assertEqual(rows_of(self.dumps, "sqldump-new")["memo"], [{"subject": "a", "reason": "b"}])

    def test_the_newest_format_says_to_update_for_a_file_it_does_not_know(self) -> None:
        newest = self.dumps.parent / "newest" / "dumps"
        WikiCodec().write(str(newest), self.rows)
        (newest / "memo.sql").write_text(MEMO, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unknown dump table file: memo.sql .*update Gungye Wiki"):
            WikiCodec().read(str(newest))

    def test_an_interrupted_write_is_finished_by_its_own_format_only(self) -> None:
        self.with_a_newer_format()
        keep_dumps_in_git(self.dumps.parent)
        journal = self.dumps.parent / ".state" / "dumps-journal"
        journal.mkdir()
        (journal / "memo.sql").write_text(MEMO, encoding="utf-8")
        (journal / "COMMIT").write_text("memo.sql", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not what this program writes"):
            WikiCodec(dump_format="sqldump-5").read(str(self.dumps))
        self.assertTrue((journal / "memo.sql").exists())
        with make_codec("sqldump-new").locked(str(self.dumps)):
            pass
        self.assertEqual(rows_of(self.dumps, "sqldump-new")["memo"], [{"subject": "a", "reason": "b"}])
        self.assertFalse(journal.exists())


class ExampleKBsStayAsTheyAre(unittest.TestCase):
    def test_a_change_and_back_gives_the_same_bytes(self) -> None:
        """Each row keeps its number through both writes; only the times tell of them."""
        for name in ("shop", "town-library"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                dumps = Path(tmp) / "dumps"
                shutil.copytree(ROOT / "examples" / name / "kb" / "dumps", dumps)

                def content() -> dict[str, bytes]:
                    return {p.name: p.read_bytes().replace(b"\r\n", b"\n") for p in dumps.iterdir() if p.name != "row_time.sql"}

                before = content()
                times_before = (dumps / "row_time.sql").read_bytes() if (dumps / "row_time.sql").exists() else None
                codec = WikiCodec(dump_format=format_of(str(ROOT / "examples" / name / "kb" / "dumps")))
                rows = codec.read(str(dumps))
                codec.write(str(dumps), rows)
                times_after = (dumps / "row_time.sql").read_bytes() if (dumps / "row_time.sql").exists() else None
                self.assertEqual(times_after, times_before, "a write of what was read writes nothing")
                changed = {**rows.table("node")[0], "summary": "another"}
                codec.write(str(dumps), Rows({**rows.to_dict(), "node": [changed, *rows.table("node")[1:]]}))
                codec.write(str(dumps), rows)
                self.assertEqual(content(), before)
                self.assertEqual(codec.fingerprint(str(dumps)), fingerprint_of({p.name: p.read_bytes() for p in dumps.glob('*.sql')}))

if __name__ == "__main__":
    unittest.main()
