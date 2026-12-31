"""A relation can say why, how it stands and since when; one that says nothing of it is in every place what it was without that."""

from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from gungye_wiki.adapters.store.living_codec import LivingCodec  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.unit_links_uc import _values  # noqa: E402
from gungye_wiki.domain.unit_links import UnitLink  # noqa: E402
from gungye_wiki.domain.model import DumpFormatError, normalize_row  # noqa: E402
from gungye_wiki.domain.pack_schema import FieldSpec, lint_pack  # noqa: E402
from gungye_wiki.domain.relation_values import in_words  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from rows_contract import CLOCK  # noqa: E402
from test_living_database import PACK, invented  # noqa: E402
from test_no_text_in_files import _Files  # noqa: E402

FIELDS = {name: FieldSpec(name, kind, required=False) for name, kind in {"reason": "text", "state": "text", "since": "date"}.items()}
SAYS = replace(PACK, rels={**PACK.rels, "calls": replace(PACK.rels["calls"], fields=FIELDS)})
HASH = "7a1f25e52a0a8a2cf5e346ff93a2c084a346813298940b4b66d257f4ee5b7578"  # of the relation below as it was before relations could say anything
VALUES = {"since": "2026-12-01", "reason": "it's not ready", "state": "open"}


def edge(src: str, dst: str, **values: Any) -> dict[str, Any]:
    row = {"src": f"fn.{src}", "rel": "calls", "dst": f"fn.{dst}", "origin": "extract", "confidence": "heuristic"}
    return {**row, "attrs_json": json.dumps(values)} if values else row


class Wiki:
    """A database of its own beside the files."""

    def __init__(self, home: Path, files: Path, dump_format: str = "sqldump-5") -> None:
        self.files, self.cache = str(files), home / "cache"
        first = RowsFirst(lambda: self.cache, SAYS)
        self.codec = LivingCodec(SqlDumpCodec(dump_format, clock=CLOCK, first=first), first, CLOCK)

    def become(self, *edges: dict[str, Any]) -> None:
        rows = invented({name: (name, "") for name in "abc"}, {})
        rows.set_table("edge", list(edges))
        with self.codec.change(self.files) as unit:
            unit.become(rows, of=unit.mark())
            assert unit.keep() == ()

    def edges(self) -> list[dict[str, Any]]:
        with self.codec.look(self.files) as unit:
            return unit.everything().table("edge")


class ValuesOfRelationsTest(_Files):
    def setUp(self) -> None:
        super().setUp()
        self.one, self.two = Wiki(self.home / "a", self.files), Wiki(self.home / "b", self.files)

    @property
    def lines(self) -> list[str]:
        return (self.files / "edge.sql").read_text(encoding="utf-8").splitlines()

    def test_the_values_go_through_the_files_to_another_computer(self) -> None:
        self.one.become(edge("a", "b", **VALUES), edge("b", "c"))
        with_values, without = self.lines
        self.assertIn("""("src", "rel", "dst", "origin", "confidence", "attrs_json", "uid") VALUES ('fn.a', 'calls', 'fn.b', 'extract', 'heuristic', """
                      """'{"reason":"it''s not ready","since":"2026-12-01","state":"open"}', '""", with_values)
        self.assertNotIn("attrs_json", without)
        first, second = self.two.edges()
        self.assertEqual((json.loads(first["attrs_json"]), "attrs_json" in second), (VALUES, False))
        self.assertEqual(self.one.edges(), self.two.edges())
        self.two.become(edge("a", "b"), edge("b", "c", state="done"))  # one loses its values, the other gets some
        self.assertEqual(["attrs_json" in line for line in self.lines], [False, True])
        self.assertEqual(self.one.edges(), [edge("a", "b"), normalize_row("edge", edge("b", "c", state="done"))])

    def test_a_change_that_is_taken_in_gives_the_dates_of_a_full_build(self) -> None:
        def dates(wiki: Wiki) -> list[tuple[Any, ...]]:
            wiki.edges()
            (place,) = (f for f in wiki.cache.rglob("*") if f.is_file() and f.read_bytes()[:15] == b"SQLite format 3")
            with closing(sqlite3.connect(place)) as conn:
                return sorted(conn.execute("SELECT * FROM row_time"), key=repr)

        self.one.become(edge("a", "b", state="open"), edge("b", "c"))
        self.two.edges()
        self.one.become(edge("a", "b", state="done"), edge("b", "c"))
        self.assertEqual(dates(self.two), dates(Wiki(self.home / "c", self.files)))

    def test_a_relation_without_values_costs_no_byte_and_keeps_its_hash(self) -> None:
        old = self.home / "old" / "dumps"
        old.mkdir(parents=True)
        self.one.become(edge("a", "b"))
        Wiki(self.home / "c", old, "sqldump-4").become(edge("a", "b"))
        bare = [line.rpartition(", '")[0] for line in (*self.lines, *(old / "edge.sql").read_text(encoding="utf-8").splitlines())]
        self.assertEqual(bare[0], bare[1])
        for empty in ("{}", "", None):
            self.assertEqual(normalize_row("edge", {**edge("a", "b"), "attrs_json": empty}), edge("a", "b"))
        self.assertEqual(compute_row_sha256("edge", edge("a", "b"), []), HASH)
        self.assertNotEqual(compute_row_sha256("edge", edge("a", "b", state="open"), []), HASH)

    def test_a_value_that_the_pack_does_not_know_is_refused(self) -> None:
        for values, said in (({"since": "soon"}, "field 'since' on 'calls': expected date"), ({"state": 3}, "field 'state' on 'calls': expected text"),
                             ({"mood": "x"}, "unknown field 'mood' for relation 'calls'; there are: reason, since, state")):
            with self.subTest(said), self.assertRaises(ValueError) as caught:
                self.one.become(edge("a", "b", **values))
            self.assertIn(said, str(caught.exception))

    def test_the_older_format_refuses_values_and_says_how_the_wiki_is_moved(self) -> None:
        old = Wiki(self.home / "a", self.files, "sqldump-4")
        old.become(edge("a", "b"))
        before = self.lines
        with self.assertRaises(ValueError) as caught:
            old.become(edge("a", "b", state="open"))
        self.assertIn("scripts/migrate.py --format --kb <dir>", str(caught.exception))
        self.assertEqual(self.lines, before)
        line = before[0].replace('"confidence", ', '"confidence", "attrs_json", ').replace("'heuristic', ", "'heuristic', '{\"state\":\"open\"}', ")
        (self.files / "edge.sql").write_text(line + "\n", encoding="utf-8")
        with self.assertRaises(DumpFormatError) as told:
            old.edges()
        for text in (str(told.exception), *SqlDumpCodec("sqldump-4", clock=CLOCK).check_format(str(self.files))):
            self.assertIn("edge.sql:1: the line holds values of a relation", text)

    def test_a_line_that_says_that_there_is_nothing_is_none_of_ours(self) -> None:
        self.one.become(edge("a", "b", state="open"))
        (self.files / "edge.sql").write_text(self.lines[0].replace('{"state":"open"}', "{}") + "\n", encoding="utf-8")
        with self.assertRaises(DumpFormatError):
            self.two.edges()

    def test_what_a_pack_can_declare(self) -> None:
        self.assertEqual([e for e in lint_pack(SAYS) if "field" in e], [])
        needed = replace(SAYS, rels={"calls": replace(SAYS.rels["calls"], fields={"since": FieldSpec("since", "date")})})
        self.assertTrue(any("field 'since' must be one of" in e for e in lint_pack(needed)))

    def test_the_word_of_a_service_does_not_touch_a_reviewed_relation(self) -> None:
        pack, link = TomlPackLoader().load(str(ROOT / "packs" / "jira-tickets")), UnitLink("links_to", True, "SHOP-2", "tests", "is tested by")
        said, bare = {"attrs_json": '{"word":"tests"}'}, edge("a", "b")
        for before, reviewed, wanted in ((None, False, said), (bare, False, said), (bare, True, {}), ({**bare, **said}, True, said)):
            with self.subTest(before=before, reviewed=reviewed):
                self.assertEqual(_values(pack, link, before, reviewed), wanted)
        self.assertEqual(_values(pack, UnitLink("blocks", True, "SHOP-2"), None, False), {})  # the relation says it all

    def test_in_words(self) -> None:
        self.assertEqual(in_words(edge("a", "b", **VALUES)), "since: 2026-12-01; reason: it's not ready; state: open")
        self.assertEqual(in_words(edge("a", "b")), "")


if __name__ == "__main__":
    unittest.main()
