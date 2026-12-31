"""Series of changes by chance, over the living database and over one that is made anew from the files:
after each the same bytes, or the same refusal, and the rows that the files say.
The seeds are fixed. All names are invented."""

from __future__ import annotations

import random
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.ports.rows import Why  # noqa: E402
from tests.living_codec import LivingCodec, WikiCodec, said_by_files, without_texts  # noqa: E402
from tests.rows_contract import A, B, CLOCK, D, chunk, concept, edge, evidence, node, review  # noqa: E402
from tests.test_rows_contract import TestRowsInMemory  # noqa: E402

NODES = [A, B, D, "fn.app/x.py::run", "fn.app/y.py::run"]
CONCEPTS = ["refund", "money", "spare", "late"]
STEPS = 5


def some_step(chance: random.Random) -> tuple[Any, ...]:
    a, b = chance.sample(NODES, 2)
    word, number = chance.choice(CONCEPTS), chance.randint(1, 3)
    return chance.choice([
        ("put", "node", node(a, summary=chance.choice(["", "a", "b"]))),
        ("put", "evidence", evidence(f"node:{a}")),
        ("put", "evidence", {**evidence(f"node:{a}"), "seq": 2, "anchor_json": f'{{"seen":{number}}}'}),
        ("put", "edge", edge(a, b)),
        ("put", "review", {**review(f"node:{a}"), "round": number, "reason": chance.choice("xyz")}),
        ("put", "concept", concept(word)),
        ("put", "chunk", chunk(f"c{number}", chance.choice([None, "c1"]))),
        ("put", "node_concept", {"node_id": a, "concept": word, "evidence": "said", "confidence": "heuristic"}),
        ("take", "evidence", (f"node:{a}", chance.randint(1, 2))),
        ("take", "edge", (a, "calls", b)),
        ("take", "review", (f"node:{a}", 1)),
        ("take", "concept", (word,)),
        ("without", a), ("rename", a, b), ("delete", a),
    ])


def beside(unit: Any, name: str) -> dict[str, list[dict[str, Any]]]:
    return {table: unit.find(table, row_key=f"node:{name}") for table in ("evidence", "review")}


def drop(unit: Any, name: str) -> None:
    for table, rows in beside(unit, name).items():
        unit.take(table, [(row["row_key"], row["seq" if table == "evidence" else "round"]) for row in rows])
    unit.take("node", [(name,)])


def do(unit: Any, step: tuple[Any, ...], why: dict[str, Any]) -> None:
    if step[0] == "put":
        unit.put(step[1], [step[2]])
    elif step[0] == "take":
        unit.take(step[1], [step[2]])
    elif step[0] == "without":
        drop(unit, step[1])
    elif step[0] == "rename":
        old, new = step[1:]
        row = unit.get("node", (old,))
        if row is not None and unit.get("node", (new,)) is None:
            held = beside(unit, old)
            drop(unit, old)
            unit.put("node", [{**row, "id": new}])
            for table, rows in held.items():
                unit.put(table, [{**r, "row_key": f"node:{new}"} for r in rows])
            unit.take("edge", [(e["src"], e["rel"], e["dst"]) for e in unit.find("edge", src=old) + unit.find("edge", dst=old)])
            why.setdefault("moved", {})[f"node:{new}"] = [f"node:{old}"]
    elif "deletions" not in why and unit.get("node", (step[1],)) is not None:
        left, why["deletions"] = unit.deletions().delete(unit.everything(), [f"node:{step[1]}"], "2026-12-25T00:00:00Z", "no use")
        unit.become(left, of=unit.mark())


class SeriesOfChangesTest(TestRowsInMemory):
    new_kb = TestRowsInMemory.empty_kb  # in the format of a new wiki: the texts are in the database alone

    def codec(self) -> Any:
        return LivingCodec()

    def result(self, codec: Any, folder: str, steps: list[tuple[Any, ...]]) -> str:
        why: dict[str, Any] = {}
        try:
            with codec.change(folder) as unit:
                for step in steps:
                    do(unit, step, why)
                return repr(unit.keep(Why(**why)))
        except ValueError as exc:
            return f"{type(exc).__name__}: {str(exc).replace(folder, '')}"

    def series(self, seed: int) -> None:
        chance, twin = random.Random(seed), self.twin()
        for hour in range(1, STEPS + 1):
            steps, clock = [some_step(chance) for _ in range(chance.randint(1, 3))], FixedClock(CLOCK.now() + timedelta(hours=hour))
            over_database = self.result(LivingCodec(clock=clock), self.dir, steps)
            made_anew = self.result(WikiCodec(clock=clock), twin, steps)
            self.assertEqual((over_database, self.stored(self.dir)), (made_anew, self.stored(twin)), steps)
            with LivingCodec(clock=clock).look(self.dir) as unit:
                files = said_by_files(self.dir)
                self.assertEqual((without_texts(unit.everything()).to_dict(), unit.uids(), unit.times()), (files.rows.to_dict(), files.uids, files.times), steps)

    def test_series_1(self) -> None:
        self.series(1)

    def test_series_4(self) -> None:
        self.series(4)

    def test_series_5(self) -> None:
        self.series(5)

    def test_series_8(self) -> None:
        self.series(8)


def load_tests(loader: unittest.TestLoader, *_: Any) -> unittest.TestSuite:
    """The contract itself runs elsewhere."""
    return unittest.TestSuite(SeriesOfChangesTest(f"test_series_{seed}") for seed in (1, 4, 5, 8))


if __name__ == "__main__":
    unittest.main()
