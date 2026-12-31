"""The lines of every file stand in one order, whatever order the rows came in and whichever database writes them. All names are invented.

One computer has its database since the first row. Another one reads the same files anew: what it writes next has to be what the first one
would have written, or two people who change nothing of each other send whole files to and fro.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock
from gungye_wiki.adapters.row_ids import RowIds
from gungye_wiki.application.removal_uc import delete_rows
from gungye_wiki.domain.model import DUMP_FORMATS, SIDE_SPECS, TABLE_ORDER
from gungye_wiki.domain.stale_note import Seen, subject_of
from gungye_wiki.domain.table_files import table_of
from gungye_wiki.ports.rows import Why
from tests.living_codec import LivingCodec
from tests.rows_contract import PACK, chunk, concept, edge, evidence, node, review, source

BACKWARDS = "gfedcba"


def at(minute: int) -> FixedClock:
    return FixedClock(datetime(2026, 12, 25, tzinfo=timezone.utc) + timedelta(minutes=minute))


def of(name: str) -> str:
    return f"fn.app/{name}.py::run"


def rows_of(name: str, before: str) -> dict[str, list[dict[str, object]]]:
    """Rows of all tables that hang on this function, and on the one that came in before it."""
    said = {"evidence": "said so", "confidence": "heuristic"}
    place = {"locator_json": f'{{"path":"app/{name}.py","line":1,"line_end":2}}'}
    return {
        "source": [source(f"spare-{name}")],
        "node": [node(of(name), summary=f"what {name} does")],
        "edge": [edge(of(name), of(before)), edge(of(before), of(name))],
        "evidence": [evidence(f"node:{of(name)}") | place, evidence(f"node:{of(name)}") | place | {"seq": 2},
                     evidence(f"edge:{of(name)}|calls|{of(before)}") | place],
        "chunk": [chunk(f"c-{name}", None)],
        "chunk_node": [{"chunk_id": f"c-{name}", "node_id": of(name), "origin": "agent", "confidence": "heuristic"}],
        "concept": [concept(f"word-{name}")],
        "concept_rel": [{"src": f"word-{name}", "rel": "synonym", "dst": f"word-{before}", **said}],
        "term": [{"term": f"other-{name}", "concept": f"word-{name}", "origin": "agent", **said}],
        "node_concept": [{"node_id": of(name), "concept": f"word-{name}", **said}],
        "review": [review(f"node:{of(name)}"), review(f"node:{of(name)}") | {"round": 2}],
        "schema_migration": [{"version": f"9000-{name}", "pack": "code-repo", "applied_at": "2026-12-25T00:00:00+00:00", "sha256": "0" * 64}],
        "former_name": [{"name": f"fn.app/old-{name}.py::run", "node": of(name)}],
    }


class OrderOfLinesTest(unittest.TestCase):
    def setUp(self) -> None:
        # The random part of a number is zeros here, so that two databases with the same steps give the same bytes.
        self.enterContext(mock.patch.object(RowIds.__init__, "__defaults__", ((), lambda n: bytes(n))))
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def files(self, computer: str) -> dict[str, bytes]:
        dumps = self.top / computer / "kb" / "dumps"
        return {path.relative_to(dumps).as_posix().removesuffix(".sql"): path.read_bytes() for path in sorted(dumps.rglob("*.sql"))}

    def put(self, dumps: str, form: str, minute: int, rows: dict[str, list[dict[str, object]]], noticed: bool = False) -> None:
        """`noticed`: the originals of the evidence among these rows say something else by now."""
        with LivingCodec(clock=at(minute), dump_format=form).change(dumps) as unit:
            for table in TABLE_ORDER:
                unit.put(table, rows.get(table, []))
            seen = Seen(differs=frozenset(subject_of(row) for row in rows.get("evidence", []) if noticed))
            self.assertEqual(unit.keep(Why(seen=seen)), ())

    def delete(self, dumps: str, form: str, minute: int, name: str) -> None:
        done = delete_rows(LivingCodec(clock=at(minute), dump_format=form), dumps, PACK, at(minute), [f"node:{of(name)}"], reason=f"{name} went", apply=True)
        self.assertEqual(done.error, "")

    def steps(self) -> Iterator[Callable[[str, str, int], None]]:
        """Each is one write. Most are small enough to be put into the database alone, the first ones and the last ones are not."""
        yield lambda *to: self.put(*to, {"source": [source("app")], "node": [node(of("last"))], "concept": [concept("word-last")]})
        for name, before in zip(BACKWARDS, ("last", *BACKWARDS)):
            yield lambda *to, rows=rows_of(name, before): self.put(*to, rows)  # type: ignore[misc]
        yield lambda *to: self.put(*to, {"node": [node(of("aa")), node(of("d"), summary="it does more")]})
        for name in "gca":
            yield lambda *to, name=name: self.put(*to, {"evidence": rows_of(name, "last")["evidence"][:2]}, noticed=True)  # type: ignore[misc]
        for name in "fbe":
            yield lambda *to, name=name: self.delete(*to, name)  # type: ignore[misc]

    def test_rows_put_in_backwards_give_the_files_of_a_wiki_read_anew(self) -> None:
        for form in DUMP_FORMATS:
            with self.subTest(form=form):
                (self.top / form / "kb" / "dumps").mkdir(parents=True)
                held: dict[str, bytes] = {}
                for minute, step in enumerate(self.steps()):
                    other = f"{form}-{minute}"
                    shutil.copytree(self.top / form / "kb", self.top / other / "kb")  # without the database, which lies beside this folder
                    for computer in (form, other):
                        step(str(self.top / computer / "kb" / "dumps"), form, minute)
                    now, anew = self.files(form), self.files(other)
                    self.assertEqual(now.keys(), anew.keys())
                    for name, text in now.items():
                        self.assertEqual(text, anew[name], f"{name} after write {minute}")
                        was, stays = held.get(name, b"").splitlines(), text.splitlines()
                        self.assertEqual([x for x in was if x in stays], [x for x in stays if x in was], f"{name} after write {minute}: a line has moved")
                    held = now
                full = {table_of(name) for name, text in held.items() if text.count(b"\n") > 1}
                self.assertEqual({*TABLE_ORDER, *SIDE_SPECS} - full, set(), "a table of which this test says nothing")


if __name__ == "__main__":
    unittest.main()
