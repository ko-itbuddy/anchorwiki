"""What every adapter of the port `rows` promises. All names are invented.

`RowsContract` is mixed into a TestCase. The class of an adapter gives:
`codec()` the adapter under test (`units()` adds what stands in for it), `today()` a codec whose `read` and `write` are the reference, `new_kb()` the name of a new
empty knowledge base, `stored(name)` its bytes (compared, never read), and `other_process()` Python code that binds `codec`
to the adapter in another process.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.row_ids import RowIds  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows  # noqa: E402
from gungye_wiki.domain.faults import ChangedMeanwhile  # noqa: E402
from gungye_wiki.domain.model import REVIEWABLE_TABLES, TABLE_ORDER, TABLE_SPECS, canonical_json, row_pk_tuple  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.row_time import times_of  # noqa: E402
from gungye_wiki.domain.row_uids import key_of  # noqa: E402
from gungye_wiki.ports.rows import FINDABLE, Why  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
CLOCK = FixedClock(datetime(2026, 12, 25, tzinfo=timezone.utc))
A, B, D = (f"fn.app/{name}.py::run" for name in ("orders", "users", "spare"))
AB = (A, "calls", B)


def node(node_id: str, **more: Any) -> dict[str, Any]:
    attrs = canonical_json({"path": node_id.split("/", 1)[1].split("::")[0], "symbol": "run"})
    return {"id": node_id, "type": "function", "label": "run", "summary": "", "attrs_json": attrs, "origin": "agent",
            "confidence": "heuristic", **more}


def edge(src: str, dst: str) -> dict[str, Any]:
    return {"src": src, "rel": "calls", "dst": dst, "origin": "agent", "confidence": "heuristic"}


def evidence(row_key: str) -> dict[str, Any]:
    locator = canonical_json({"path": "app/orders.py", "line": 1, "line_end": 2})
    return {"row_key": row_key, "seq": 1, "kind": "code", "source": "app", "locator_json": locator, "anchor_json": "{}"}


def source(name: str) -> dict[str, Any]:
    return {"name": name, "kind": "code", "location": f"/invented/{name}", "main_branch": None, "settings_json": "{}"}


def chunk(chunk_id: str, parent: str | None) -> dict[str, Any]:
    return {"chunk_id": chunk_id, "source": "app", "locator_json": "{}", "anchor_json": "{}", "parent_id": parent, "text": "it runs"}


def concept(key: str) -> dict[str, Any]:
    return {"key": key, "phrase": key, "confidence": "heuristic"}


def review(row_key: str) -> dict[str, Any]:
    return {"row_key": row_key, "round": 1, "verdict": "pass", "row_sha256": "0" * 64, "reason": "it is so",
            "reviewer_checklist_version": "3", "reviewed_at": "2026-12-25T00:00:00+00:00"}


# Rows of all 13 tables. In each table one row that nothing else needs: it is the one that changes, is reviewed and goes.
SEED: dict[str, list[dict[str, Any]]] = {
    "source": [source("app"), source("spare")],
    "node": [node(A), node(B), node(D)],
    "edge": [edge(A, B)],
    "evidence": [evidence(f"edge:{'|'.join(AB)}"), evidence(f"node:{B}"), evidence(f"node:{D}")],
    "chunk": [chunk("c1", None), chunk("c2", "c1")],
    "chunk_node": [{"chunk_id": "c2", "node_id": A, "origin": "agent", "confidence": "heuristic"}],
    "concept": [concept("refund"), concept("money"), concept("spare")],
    "concept_rel": [{"src": "refund", "rel": "synonym", "dst": "money", "evidence": "said so", "confidence": "heuristic"}],
    "term": [{"term": "payback", "concept": "refund", "origin": "agent", "evidence": "said so", "confidence": "heuristic"}],
    "node_concept": [{"node_id": A, "concept": "refund", "evidence": "said so", "confidence": "heuristic"}],
    "review": [review(f"node:{B}")],
    "schema_migration": [{"version": "9000-invented", "pack": "code-repo", "applied_at": "2026-12-25T00:00:00+00:00", "sha256": "0" * 64}],
    "former_name": [{"name": "fn.app/old.py::run", "node": A}],
}
# Table -> (which of its rows, the column that changes, its new value). A former name is nothing but its key.
VICTIMS: dict[str, tuple[tuple[Any, ...], str | None, str]] = {
    "review": ((f"node:{B}", 1), "reason", "it is so still"),
    "evidence": ((f"node:{B}", 1), "anchor_json", '{"seen":1}'),
    "former_name": (("fn.app/old.py::run", A), None, ""),
    "node_concept": ((A, "refund"), "evidence", "said twice"),
    "term": (("payback", "refund"), "evidence", "said twice"),
    "concept_rel": (("refund", "synonym", "money"), "evidence", "said twice"),
    "chunk_node": (("c2", A), "origin", "extract"),
    "chunk": (("c2",), "text", "it runs twice"),
    "edge": (AB, "origin", "extract"),
    "node": ((D,), "summary", "nothing calls it"),
    "concept": (("spare",), "phrase", "a spare one"),
    "source": (("spare",), "location", "/invented/elsewhere"),
    "schema_migration": (("9000-invented",), "applied_at", "2026-12-26T00:00:00+00:00"),
}


class _Plain:
    """`put` and `take` on the `Rows` of today's codec, one row after the other."""

    def __init__(self, rows: Any) -> None:
        self.rows = rows

    def put(self, table: str, rows: Any) -> None:
        for row in rows:
            self.rows.upsert(table, row)

    def take(self, table: str, keys: Any) -> None:
        for key in keys:
            self.rows.delete(table, key)


class RowsContract:
    def setUp(self) -> None:
        # The random part of a number is zeros here, so that two knowledge bases with the same steps hold the same bytes.
        steady = mock.patch.object(RowIds.__init__, "__defaults__", ((), lambda n: bytes(n)))
        steady.start()
        self.addCleanup(steady.stop)
        self.dir = self.new_kb()

    def seed(self, dump_dir: str | None = None) -> None:
        with self.codec().change(dump_dir or self.dir) as unit:
            for table, rows in SEED.items():
                unit.put(table, rows)
            self.assertEqual(unit.keep(), ())

    def units(self) -> Iterator[tuple[str, Any]]:
        """Those whose units are held to the rules of their use: the adapter, and whatever stands in for it for a while."""
        yield "adapter", self.codec()

    def look(self, *tables: str) -> Any:
        return self.codec().look(self.dir, *tables)

    def change(self) -> Any:
        return self.codec().change(self.dir)

    def got(self, table: str, key: tuple[Any, ...]) -> Any:
        with self.look() as unit:
            return unit.get(table, key)

    def twin(self) -> str:
        """A second knowledge base, seeded as this one is, that only today's `write` touches."""
        self.seed()
        twin = self.new_kb()
        rows = self.today().read(twin).copy()
        for table, items in SEED.items():
            _Plain(rows).put(table, items)
        self.assertEqual(self.today().write(twin, rows, whole=True), ())
        self.assertEqual(self.stored(self.dir), self.stored(twin))
        return twin

    def both(self, twin: str, step: Callable[[Any], None]) -> None:
        """One step as a unit here and by today's `write` there: the same bytes."""
        with self.change() as unit:
            step(unit)
            self.assertEqual(unit.keep(), ())
        rows = self.today().read(twin).copy()
        step(_Plain(rows))
        self.assertEqual(self.today().write(twin, rows, whole=True), ())
        self.assertEqual(self.stored(self.dir), self.stored(twin))

    # One state, and alone

    def test_a_look_is_one_state(self) -> None:
        self.seed()
        done: list[object] = []

        def write() -> None:
            with self.change() as unit:
                unit.put("node", [node(A, summary="written meanwhile")])
                done.append(unit.keep())

        with self.look() as unit:
            mark = unit.mark()
            other = threading.Thread(target=write, daemon=True)
            other.start()
            other.join()
            self.assertEqual(done, [()], "a look must hold up nobody")
            self.assertEqual((unit.get("node", (A,))["summary"], unit.mark()), ("", mark))
        self.assertEqual(self.got("node", (A,))["summary"], "written meanwhile")

    def test_only_named_tables_are_read(self) -> None:
        self.seed()
        with self.look() as unit:
            mark = unit.mark()
        with self.look("source", "concept") as unit:
            self.assertEqual([row["name"] for row in unit.find("source")], ["app", "spare"])
            self.assertEqual(unit.get("concept", ("money",)), concept("money"))
            self.assertEqual((unit.mark(), unit.deletions().keys()), (mark, frozenset()))
            for ask in (lambda: unit.get("node", (A,)), lambda: unit.find("node"), unit.everything, lambda: unit.about([("node", (A,))])):
                with self.assertRaises(ValueError):
                    ask()
        with self.assertRaises(ValueError), self.look("nothing"):
            pass

    def test_a_deleted_row_is_not_given(self) -> None:
        self.seed()
        done = delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        self.assertEqual((self.got("node", (D,)), done.applied), (None, True))
        with self.change() as unit:  # a tool that finds it again does not bring it back
            unit.put("node", [node(D, origin="extract")])
            unit.keep()
        with self.look("node") as unit:
            self.assertEqual([row["id"] for row in unit.find("node")], [A, B])
            self.assertIn(f"node:{D}", unit.deletions().keys())

    def test_left_without_keep(self) -> None:
        self.seed()
        before = self.stored(self.dir)
        with self.change() as unit:
            unit.put("node", [node(A, summary="only inside")])
            self.assertEqual(unit.get("node", (A,))["summary"], "only inside")
        self.assertEqual((self.stored(self.dir), self.got("node", (A,))["summary"]), (before, ""))

    def test_an_error_undoes_all(self) -> None:
        self.seed()
        before = self.stored(self.dir)
        with self.assertRaises(KeyError), self.change() as unit:
            unit.take("edge", [AB])
            raise KeyError("stop")
        self.assertEqual(self.stored(self.dir), before)
        with self.change():  # the lock was given back
            pass

    def test_an_ended_unit_takes_nothing(self) -> None:
        self.seed()
        before = self.stored(self.dir)
        for name, codec in self.units():
            with codec.change(self.dir) as kept:
                kept.keep()
            with codec.change(self.dir) as left:
                pass
            for how, unit in (("kept", kept), ("left", left)):
                for act in (lambda: unit.put("node", [node(A, summary="late")]), lambda: unit.take("edge", [AB]),
                            lambda: unit.become(unit.everything(), of=unit.mark()), unit.keep):
                    with self.subTest(codec=name, unit=how), self.assertRaisesRegex(RuntimeError, "has ended"):
                        act()
        self.assertEqual(self.stored(self.dir), before)

    def test_no_change_inside_a_look(self) -> None:
        self.seed()
        for name, codec in self.units():
            for tables in ((), ("source",)):
                with self.subTest(codec=name, tables=tables), codec.look(self.dir, *tables):
                    with codec.look(self.dir):  # looks may nest
                        pass
                    with self.assertRaisesRegex(RuntimeError, "look"), codec.change(self.dir):
                        pass
            with self.assertRaises(KeyError), codec.look(self.dir):
                raise KeyError("stop")
            with codec.locked(self.dir):  # the look has ended: then a change
                with codec.look(self.dir) as seen:
                    self.assertEqual(seen.get("node", (A,)), node(A))
                with codec.change(self.dir) as unit:
                    self.assertEqual(unit.keep(), ())

    def test_a_moved_key_is_carried(self) -> None:
        twin, new = self.twin(), "fn.app/moved.py::run"
        moved = {f"node:{new}": [f"node:{D}"]}

        def rename(u: Any) -> None:
            u.take("node", [(D,)])
            u.take("evidence", [(f"node:{D}", 1)])
            u.put("node", [node(new)])
            u.put("evidence", [evidence(f"node:{new}")])

        with self.change() as unit:
            rename(unit)
            self.assertEqual(unit.keep(Why(moved=moved)), ())
        rows = self.today().read(twin).copy()
        rename(_Plain(rows))
        self.assertEqual(self.today().write(twin, rows, moved=moved, whole=True), ())
        self.assertEqual(self.stored(self.dir), self.stored(twin))
        with self.look() as unit:
            self.assertIn(D, [r["name"] for r in unit.find("former_name", node=new)])

    def test_no_unit_in_a_unit(self) -> None:
        self.seed()
        for name, codec in self.units():
            with self.subTest(codec=name), codec.change(self.dir):
                with self.assertRaisesRegex(RuntimeError, "open already"), codec.change(self.dir):
                    pass
        with self.change() as unit:
            with self.assertRaises(RuntimeError), self.change():
                pass
            unit.put("node", [node(A, summary="still alive")])
            self.assertEqual(unit.keep(), ())
        with self.codec().locked(self.dir):  # several units, one after another, under one lock
            for text in ("first", "second"):
                with self.change() as unit:
                    unit.put("node", [node(A, summary=text)])
                    unit.keep()
        self.assertEqual(self.got("node", (A,))["summary"], "second")

    def test_a_second_process_waits(self) -> None:
        self.seed()
        code = self.other_process() + (
            "\nimport sys\nprint('ready', flush=True)\n"
            "with codec.change(sys.argv[1]) as unit:\n"
            f"    row = unit.get('node', ({A!r},))\n"
            "    unit.put('node', [{**row, 'summary': row['summary'] + ' second'}])\n"
            "    unit.keep()\n")
        with self.change() as unit:
            other = subprocess.Popen([sys.executable, "-c", code, self.dir], cwd=ROOT, stdout=subprocess.PIPE, text=True)
            self.addCleanup(other.stdout.close)
            self.addCleanup(other.kill)
            self.assertEqual(other.stdout.readline(), "ready\n")
            with self.assertRaises(subprocess.TimeoutExpired):
                other.wait(1.5)
            unit.put("node", [node(A, summary="first")])
            unit.keep()
        self.assertEqual(other.wait(), 0)
        self.assertEqual(self.got("node", (A,))["summary"], "first second")

    # Reading

    def test_get(self) -> None:
        self.seed()
        with self.look() as unit:
            found = unit.get("node", (A,))
            self.assertEqual(found, node(A))
            found["summary"] = "a copy"
            self.assertEqual(unit.get("node", (A,)), node(A))
            self.assertIsNone(unit.get("node", ("fn.app/none.py::run",)))
            self.assertEqual(unit.get("edge", AB), edge(A, B))
            for table, key in (("nothing", (A,)), ("edge", (A,)), ("node", (A, B))):
                with self.subTest(table=table, key=key), self.assertRaises(ValueError):
                    unit.get(table, key)
        with self.change() as unit:
            unit.put("node", [node("fn.app/new.py::run")])
            self.assertEqual(unit.get("node", ("fn.app/new.py::run",)), node("fn.app/new.py::run"))

    def test_find(self) -> None:
        self.seed()
        with self.look() as unit:
            self.assertEqual([r["id"] for r in unit.find("node", id=D)], [D])
            self.assertEqual([r["id"] for r in unit.find("node", id=[B, A, "none"])], sorted([A, B]))
            self.assertEqual([r["chunk_id"] for r in unit.find("chunk", parent_id=None)], ["c1"])
            self.assertEqual(unit.find("edge", src=A, dst=D), [])
            unit.find("node", id=A)[0]["summary"] = "a copy"
            for table in TABLE_ORDER:
                rows = unit.find(table)
                self.assertEqual(rows, sorted(rows, key=lambda r: row_pk_tuple(table, r)))
                self.assertEqual(len(rows), len(SEED[table]), table)
                for column in FINDABLE[table]:
                    with self.subTest(table=table, column=column):
                        value = rows[0][column]
                        self.assertEqual(unit.find(table, **{column: value}), [r for r in rows if r[column] == value])
        with self.change() as unit:  # in the order of the key, whatever was put last
            unit.put("concept", [concept("aaa")])
            self.assertEqual([r["key"] for r in unit.find("concept")], ["aaa", "money", "refund", "spare"])

    def test_find_refuses_a_column_without_index(self) -> None:
        with self.look() as unit:
            for table, where in (("node", {"summary": "x"}), ("edge", {"rel": "calls"}), ("nothing", {})):
                with self.subTest(table=table), self.assertRaises(ValueError):
                    unit.find(table, **where)

    def test_about_brings_what_a_check_needs(self) -> None:
        self.seed()
        with self.look() as unit:
            part = unit.about([("edge", AB)])
        self.assertEqual({t: len(part.table(t)) for t in TABLE_ORDER if part.table(t)}, {"source": 1, "node": 2, "edge": 1, "evidence": 1})
        with self.look() as unit:
            part = unit.about([("node", (B,)), ("node", ("fn.app/none.py::run",))])
        self.assertEqual({t: len(part.table(t)) for t in TABLE_ORDER if part.table(t)}, {"source": 1, "node": 1, "evidence": 1, "review": 1})

    def test_everything(self) -> None:
        self.seed()
        with self.change() as unit:
            rows = unit.everything()
            for table in TABLE_ORDER:
                self.assertEqual(rows.table(table), unit.find(table))
            unit.put("concept", [concept("late")])
            unit.take("edge", [AB])
            self.assertEqual((len(rows.table("concept")), len(rows.table("edge"))), (3, 1), "what was handed out stays")
            self.assertEqual((len(unit.everything().table("concept")), len(unit.everything().table("edge"))), (4, 0))

    def test_mark_follows_the_rows(self) -> None:
        self.seed()

        def mark() -> str:
            with self.look() as unit:
                return unit.mark()

        first = mark()
        with self.change() as unit:
            self.assertEqual(unit.mark(), first)
        self.assertEqual(mark(), first)
        with self.change() as unit:
            unit.put("node", [node(A, summary="other")])
            unit.keep()
        self.assertNotEqual(mark(), first)

    # Beside the rows

    def test_times(self) -> None:
        self.seed()
        key, when = f"node:{A}", "2026-12-25T00:00:00Z"
        with self.look() as unit:
            found = unit.times([key, "node:fn.app/none.py::run"])
            self.assertEqual((list(found), [(x["created_at"], x["updated_at"]) for x in found[key]]), ([key], [(when, when)]))
            found[key][0]["created_at"] = "a copy"
            settled = times_of(unit.everything(), unit.times({key}), {key})
            self.assertEqual((settled[key]["created_at"], unit.times([])), (when, {}))
            self.assertEqual(unit.times(), self.today().load(self.dir).times)
        with self.change() as unit:
            before = unit.times()
            unit.put("node", [node("fn.app/new.py::run")])
            unit.take("node", [(D,)])
            self.assertEqual(unit.times(), before, "only what is kept has times")

    def test_uids(self) -> None:
        self.seed()
        with self.look() as unit:
            found = unit.uids()
            self.assertEqual(set(found), {key_of(table, row) for table in TABLE_ORDER for row in unit.find(table)})
            self.assertEqual((len(set(found.values())), found), (len(found), self.today().load(self.dir).uids))
            found.clear()
            self.assertTrue(unit.uids())

    def test_format_errors(self) -> None:
        with self.look() as unit:
            self.assertEqual(unit.format_errors(), ["empty input"])
        self.seed()
        with self.look() as unit:
            self.assertEqual(unit.format_errors(), [])

    def test_what_is_beside_the_rows_is_of_the_whole(self) -> None:
        self.seed()
        with self.look("node") as unit:
            for ask in (unit.times, unit.uids, unit.format_errors):
                with self.assertRaisesRegex(ValueError, "only some tables"):
                    ask()

    # Changing

    def test_put(self) -> None:
        self.seed()
        new = "fn.app/new.py::run"
        with self.change() as unit:
            unit.put("node", [node(A, summary="one"), node(new, summary="one")])
            unit.put("node", [node(new, summary="two"), node(new, summary="three", attrs_json='{ "symbol": "run", "path": "new.py" }')])
            unit.put("source", [{**source("app"), "settings_json": {"b": 1, "a": 2}}])
            unit.keep()
        self.assertEqual(self.got("node", (A,))["summary"], "one")
        self.assertEqual((self.got("node", (new,))["summary"], self.got("node", (new,))["attrs_json"]), ("three", '{"path":"new.py","symbol":"run"}'))
        self.assertEqual(self.got("source", ("app",))["settings_json"], '{"a":2,"b":1}')

    def test_put_names_the_column(self) -> None:
        self.seed()
        short = {name: value for name, value in node(A).items() if name != "summary"}
        with self.change() as unit:
            for table, row, named in (("node", short, "summary"), ("node", {**node(A), "weight": 1}, "weight"),
                                      ("node", node(A, label=5), "label"), ("evidence", {**evidence(f"node:{A}"), "seq": "1"}, "seq"),
                                      ("source", {**source("x"), "settings_json": "{"}, ""), ("nothing", {}, "nothing")):
                with self.subTest(named=named), self.assertRaisesRegex(ValueError, named):
                    unit.put(table, [row])

    def test_take(self) -> None:
        self.seed()
        with self.change() as unit:
            unit.take("edge", [AB, ("no", "such", "key")])
            self.assertIsNone(unit.get("edge", AB))
            self.assertEqual(len(unit.find("evidence", row_key=f"edge:{'|'.join(AB)}")), 1, "evidence does not go by itself")
            with self.assertRaises(ValueError):
                unit.take("nothing", [])
            unit.take("evidence", [(f"edge:{'|'.join(AB)}", 1)])
            self.assertEqual(unit.keep(), ())
        with self.look() as unit:
            self.assertEqual((unit.find("edge"), len(unit.find("evidence"))), ([], 2))

    def test_become(self) -> None:
        self.seed()
        with self.change() as unit:
            rows = unit.everything().copy()
            rows.delete("concept", ("spare",))
            rows.upsert("concept", concept("late"))
            unit.become(rows, of=unit.mark())
            rows.upsert("concept", concept("after"))  # no longer a part of the unit
            self.assertEqual(unit.keep(), ())
        with self.look() as unit:
            self.assertEqual([r["key"] for r in unit.find("concept")], ["late", "money", "refund"])
            rows, mark = unit.everything(), unit.mark()
        with self.change() as unit:
            unit.put("concept", [concept("meanwhile")])
            self.assertEqual(unit.keep(), ())
        with self.change() as unit, self.assertRaises(ChangedMeanwhile):
            unit.become(rows, of=mark)

    def test_keep_unchanged_is_the_same_bytes(self) -> None:
        self.seed()
        before = self.stored(self.dir)
        with self.change() as unit:
            for table in TABLE_ORDER:
                unit.put(table, unit.find(table))
            self.assertEqual(unit.keep(), ())
            with self.assertRaises(RuntimeError):
                unit.keep()
        self.assertEqual(self.stored(self.dir), before)

    def test_one_bad_row_in_the_middle(self) -> None:
        self.seed()
        before = self.stored(self.dir)
        for table, bad, named in (("node", node("fn.app/bad.py::run", confidence="tool-checked"), "bad.py"),
                                  ("edge", edge(A, "fn.app/none.py::run"), "none.py")):
            with self.subTest(table=table), self.change() as unit:
                unit.put("node", [node("fn.app/x.py::run")])
                unit.put(table, [bad])
                unit.put("node", [node("fn.app/y.py::run")])
                with self.assertRaisesRegex(ValueError, named):
                    unit.keep()
            self.assertEqual(self.stored(self.dir), before)

    def test_a_refusal_changes_nothing(self) -> None:
        self.seed()
        before = self.stored(self.dir)
        token = "AKIA" + "QWERTYUIOP123456"  # invented, of the form of an access key
        rows = [node(A, summary="said"), node(B, summary=f"use {token}")]
        with self.change() as unit:
            unit.put("node", rows)
            refused = unit.keep(Why(whole=True))
        self.assertEqual((len(refused), self.stored(self.dir)), (1, before))
        with self.change() as unit:
            unit.put("node", rows)
            self.assertEqual(len(unit.keep()), 1)
        self.assertEqual((self.got("node", (A,))["summary"], self.got("node", (B,))["summary"]), ("said", ""))

    def test_every_kind_of_row(self) -> None:
        twin = self.twin()
        self.assertEqual(set(VICTIMS), set(TABLE_SPECS))
        for table, (key, column, value) in VICTIMS.items():
            with self.subTest(table=table):
                row = self.got(table, key)
                self.assertIsNotNone(row)
                row_key = row_key_for_row(table, row) if table in REVIEWABLE_TABLES else None
                if column is not None:
                    self.both(twin, lambda u: u.put(table, [{**row, column: value}]))
                    self.assertEqual(self.got(table, key)[column], value)
                if row_key is not None:
                    there = self.got("review", (row_key, 1)) is not None
                    self.both(twin, lambda u: u.put("review", [{**review(row_key), "round": 2 if there else 1}]))

                def go(u: Any) -> None:
                    u.take(table, [key])
                    for side in ("evidence", "review"):
                        if row_key is not None:
                            u.take(side, [(row_key, 1), (row_key, 2)])

                self.both(twin, go)
                self.assertIsNone(self.got(table, key))
        with self.look() as unit:
            left = json.dumps({t: len(unit.find(t)) for t in TABLE_ORDER}, sort_keys=True)
        self.assertEqual(left, json.dumps({t: 0 for t in TABLE_ORDER} | {"source": 1, "node": 2, "chunk": 1, "concept": 2}, sort_keys=True))

    def test_batches(self) -> None:
        twin = self.twin()
        made = 0
        for count in (0, 1, 1000, 1001):
            with self.subTest(count=count):
                rows = [concept(f"batch{count}-{number:04}") for number in range(count)]
                self.both(twin, lambda u: u.put("concept", rows))
                made += count
                with self.look("concept") as unit:
                    self.assertEqual(len(unit.find("concept")), 3 + made)
                    self.assertEqual(len(unit.find("concept", key=[r["key"] for r in rows])), count)
        keys = [(f"batch1001-{number:04}",) for number in range(1001)]
        self.both(twin, lambda u: u.take("concept", keys))
        with self.look("concept") as unit:
            self.assertEqual(len(unit.find("concept")), 3 + made - 1001)
