"""The format sqldump-4: every stored row has a number of its own (`uid`), the last column of its line."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import rows_in  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.gateway import init_kb  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows, restore_rows  # noqa: E402
from gungye_wiki.domain.model import DUMP_FORMATS, DumpFormatError, Rows  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from gungye_wiki.domain.stale_note import Seen, subject_of  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from tests.test_removal import AUTHOR, node, proof, rows_of, verdict  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
NOW = datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
NUMBER = re.compile(r", '([0-7][0-9A-HJKMNP-TV-Z]{12})'\);$")
G = "node:g"


def one_of_each() -> Rows:
    """A row of every table that `Rows` has, but `schema_migration`: a new KB has its rows already."""
    said = {"evidence": "", "confidence": "confirmed"}
    return rows_of(
        "a g z", "a>g",
        evidence=[proof(G)], review=[verdict(G, 1, "refuted")],  # a restore brings back what refuted a row, not what passed it
        chunk=[{"chunk_id": "c1", "source": "s", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "words"}],
        chunk_node=[{"chunk_id": "c1", "node_id": "g", **AUTHOR}],
        concept=[{"key": key, "phrase": key, "confidence": "confirmed"} for key in ("order", "purchase")],
        concept_rel=[{"src": "order", "rel": "synonym", "dst": "purchase", **said}],
        term=[{"term": "buy", "concept": "order", "origin": "agent", **said}],
        node_concept=[{"node_id": "g", "concept": "order", **said}],
        former_name=[{"name": "old_g", "node": "g"}],
    )


class _KB(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.clock = FixedClock(NOW)
        self.codec, self.dumps = self.new_kb("sqldump-4")

    def new_kb(self, form: str) -> tuple[WikiCodec, str]:
        codec, kb = WikiCodec(clock=self.clock), self.tmp / form
        init_kb(
            LocalFS(ROOT), TomlPackLoader(), codec, self.clock, kb_dir=str(kb), pack_rel="packs/code-repo",
            pack_abs=str(ROOT / "packs" / "code-repo"), codec_name=form)
        return codec, str(kb / "dumps")

    def put(self, wanted: Rows, **more: Any) -> None:
        """Writes these rows in place of what the KB has, but its migrations."""
        rows = self.codec.read(self.dumps)
        for table, items in wanted.to_dict().items():
            if table != "schema_migration":
                rows.set_table(table, items)
        self.assertEqual(self.codec.write(self.dumps, rows, **more), ())

    def start(self) -> None:
        self.put(one_of_each())

    def numbers(self) -> dict[tuple[str, tuple[Any, ...]], int]:
        found = self.codec.load(self.dumps).uids
        self.assertTrue(found)
        return found

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(Path(self.dumps).glob("*.sql"))}

    def lines(self, table: str) -> list[str]:
        return (Path(self.dumps) / f"{table}.sql").read_text(encoding="utf-8").splitlines()

    def delete(self, key: str) -> None:
        done = delete_rows(self.codec, self.dumps, PACK, self.clock, [key], reason="why", apply=True)
        self.assertTrue(done.ok, done.error)

    def restore(self, key: str) -> None:
        done = restore_rows(self.codec, self.dumps, PACK, self.clock, [key], faults_of, apply=True)
        self.assertTrue(done.ok, done.error)


class Files(_KB):
    def test_no_table_is_without_a_number(self) -> None:
        self.start()
        rows = self.codec.read(self.dumps)
        self.assertEqual(self.codec.write(self.dumps, rows, seen=Seen(differs=frozenset(subject_of(e) for e in rows.table("evidence")))), ())
        self.delete("node:z")
        given: list[str] = []
        for table in DUMP_FORMATS["sqldump-4"]:
            lines = self.lines(table)
            self.assertTrue(lines, f"{table} has no line: give the test a row of it")
            if table == "row_time":
                self.assertFalse([line for line in lines if '"uid"' in line])
                continue
            for line in lines:
                self.assertRegex(line, NUMBER, table)
                self.assertIn('"uid") VALUES (', line, table)
                given.append(NUMBER.search(line)[1])
        self.assertEqual(len(given), len(set(given)))

    def test_what_was_read_is_written_back_byte_for_byte(self) -> None:
        self.start()
        before = self.files()
        self.assertEqual(self.codec.write(self.dumps, self.codec.read(self.dumps)), ())
        self.assertEqual(self.files(), before)

    def test_a_line_without_a_number_is_refused(self) -> None:
        self.start()
        path = Path(self.dumps) / "node.sql"
        first, *rest = self.lines("node")
        number = NUMBER.search(first)[1]
        for line, told in (
            (first.replace(', "uid")', ")").replace(f", '{number}')", ")"), "no number"),
            (first.replace(number, number[1:]), "uid is no number"),
            (first.replace(f"'{number}'", "7"), "uid is no number"),
        ):
            path.write_text("".join(f"{one}\n" for one in (line, *rest)), encoding="utf-8")
            with self.assertRaisesRegex(DumpFormatError, f"node.sql:1: .*{told}"):
                self.codec.load(self.dumps)
            self.assertRegex(self.codec.check_format(self.dumps)[0], f"node.sql:1: .*{told}")

    def test_lines_out_of_order_keep_their_numbers(self) -> None:
        self.start()
        before = self.numbers()
        path = Path(self.dumps) / "node.sql"
        path.write_text("".join(f"{line}\n" for line in reversed(self.lines("node"))), encoding="utf-8")
        self.assertEqual(self.numbers(), before)

    def test_another_wiki_is_read_without_numbers(self) -> None:
        self.start()
        self.delete("node:z")
        files = {p.stem: p.read_bytes() for p in Path(self.dumps).glob("*.sql")}
        for table, rows in rows_in(files, DUMP_FORMATS["sqldump-4"], "sqldump-4").items():
            self.assertFalse([row for row in rows if "uid" in row], table)

    def test_a_line_of_history_is_read_as_the_rows_are(self) -> None:
        self.start()
        self.delete("node:z")
        self.assertNotIn("uid", self.codec.parse_table("node", self.lines("node")[0])[0])
        # A deletion is a line that is carried on whole: who made it is found by comparing lines.
        self.assertIn(self.codec.parse_table("deleted_row", self.lines("deleted_row")[0])[0], self.codec.load(self.dumps).deletions.lines())


class Numbers(_KB):
    def test_a_row_that_changes_keeps_its_number(self) -> None:
        self.start()
        before = self.numbers()
        rows = self.codec.read(self.dumps)
        rows.upsert("node", node("g", "another text"))
        rows.upsert("evidence", {**proof(G), "anchor_json": json.dumps({"sha256": "f" * 64})})
        self.assertEqual(self.codec.write(self.dumps, rows), ())
        self.assertEqual(self.numbers(), before)

    def test_a_renamed_row_takes_its_number_along(self) -> None:
        self.put(rows_of("f", evidence=[proof("node:f")]))
        before = self.numbers()
        renamed = rows_of("g", evidence=[proof(G), {**proof("node:f"), "anchor_json": json.dumps({"sha256": "f" * 64})}])
        renamed.upsert("node", node("f", "another one"))
        self.put(renamed, moved={G: ["node:f"]})
        after = self.numbers()
        self.assertEqual(after["node", ("g",)], before["node", ("f",)])
        self.assertEqual(after["evidence", (G, 1)], before["evidence", ("node:f", 1)])
        self.assertNotIn(after["node", ("f",)], before.values())
        self.assertNotIn(after["evidence", ("node:f", 1)], before.values())

    def test_a_restored_row_has_the_numbers_it_had(self) -> None:
        self.start()
        before = self.numbers()
        hung = (("node", ("g",)), ("evidence", (G, 1)), ("review", (G, 1)), ("edge", ("a", "imports", "g")))
        self.delete(G)
        self.assertFalse(set(hung) & set(self.numbers()))
        line = self.lines("deleted_row")
        self.restore(G)
        after = self.numbers()
        self.assertEqual({key: after[key] for key in hung}, {key: before[key] for key in hung})
        self.assertIn(line[0], self.lines("deleted_row"))  # the line of the deletion keeps its own number

    def test_a_row_that_a_tool_dropped_and_draws_again_has_the_same_number(self) -> None:
        self.put(rows_of("a lone"))
        before = self.numbers()
        self.put(rows_of("a"))
        self.assertNotIn(("node", ("lone",)), self.numbers())
        self.put(rows_of("a lone"))
        self.assertEqual(self.numbers(), before)

    def test_the_hash_of_a_row_does_not_cover_its_number(self) -> None:
        rows = self.codec.read(self.dumps)
        rows.set_table("source", rows_of().table("source"))
        rows.set_table("node", [node("g")])
        self.assertEqual(self.codec.write(self.dumps, rows), ())
        self.assertEqual(compute_row_sha256("node", self.codec.read(self.dumps).table("node")[0], []),
                         compute_row_sha256("node", Rows({"node": [node("g")]}).table("node")[0], []))

if __name__ == "__main__":
    unittest.main()
