"""The same question on the same KB gives the same text, row for row, in every run.

Python orders a set of texts by a seed that changes with every run. Each check is therefore made
in several programs with a seed of their own.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.fetch_uc import STAMP_REL  # noqa: E402
from gungye_wiki.application.query_uc import execute_query  # noqa: E402
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
SEEDS = ("0", "1", "2", "3")
WORDS = "환불 기간 주문 취소 배송 쿠폰 refund order parking coupon".split()
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


def small_kb(rng: random.Random, nodes: int, chunks: int, links: int) -> Rows:
    rows = Rows.empty()
    rows.upsert("source", {"name": "s", "kind": "doc", "location": ".", "main_branch": None, "settings_json": "{}"})
    ids = [f"fn.s/{i}.py::f{i}" for i in range(nodes)]
    for i, nid in enumerate(ids):
        rows.upsert("node", {"id": nid, "type": "function", "label": " ".join(rng.choices(WORDS, k=2)), "summary": " ".join(rng.choices(WORDS, k=3)),
                             "attrs_json": json.dumps({"path": f"{i}.py", "symbol": f"f{i}"}), "origin": "agent", "confidence": "heuristic"})
    made = [f"chk.{rng.getrandbits(48):012x}" for _ in range(chunks)]
    for i, cid in enumerate(made):
        rows.upsert("chunk", {"chunk_id": cid, "source": "s", "locator_json": json.dumps({"doc_id": "d.md", "section": f"part {i}", "paragraph": i}),
                              "anchor_json": "{}", "parent_id": None, "text": " ".join(rng.choices(WORDS, k=6)) + f" {i}"})
    for _ in range(links):
        rows.upsert("chunk_node", {"chunk_id": rng.choice(made), "node_id": rng.choice(ids), "origin": "agent", "confidence": "heuristic"})
        a, b = rng.sample(ids, 2)
        rows.upsert("edge", {"src": a, "rel": "calls", "dst": b, "origin": "agent", "confidence": "heuristic"})
    for i, word in enumerate(WORDS):
        rows.upsert("concept", {"key": f"c{i}", "phrase": word, "confidence": "heuristic"})
        for other in rng.sample(WORDS, 2):
            rows.upsert("term", {"term": other + "x", "concept": f"c{i}", "origin": "agent", "evidence": "", "confidence": "heuristic"})
        for nid in rng.sample(ids, 2):
            rows.upsert("node_concept", {"node_id": nid, "concept": f"c{i}", "evidence": "", "confidence": "heuristic"})
    return rows


def ask(folder: str, rows: Rows, questions: tuple[str, ...], plan: QueryPlan | None = None) -> list:
    stamp = Path(folder) / STAMP_REL
    stamp.parent.mkdir(exist_ok=True)
    stamp.write_text(json.dumps({"s": NOW.isoformat()}), encoding="utf-8")
    store = SqliteStore(str(Path(folder) / "store.sqlite"))
    store.rebuild(rows, PACK, "x")
    said = []
    for question in questions:
        done = execute_query(
            decisions=decisions_in(store, PACK),
            fs=LocalFS(ROOT), codec=WikiCodec(), store=store, clock=FixedClock(NOW), pack=PACK, evidence_adapters={},
            kb_dir=folder, dump_dir=folder, question=question, plan=plan, check_store_fresh=False,
        )
        assert done.ok, done.errors
        said.append([question, done.rendered_text, done.bundle, done.leads, done.near, done.widened, done.result])
    return said


def everything() -> dict[str, list]:
    rng = random.Random(5)
    with tempfile.TemporaryDirectory() as folder:
        out = {f"kb {at}": ask(folder, small_kb(rng, 12, 25, 25), ("환불 기간", "쿠폰x 주문 어떻게 취소", "refund order parking")) for at in range(6)}
        steps = (PlanStep("Seed", {"text": "환불 주문 refund order"}, "a"), PlanStep("Chunks", {"var": "a"}, "c"), PlanStep("Output", {"vars": ["c"]}))
        out["many"] = ask(folder, small_kb(rng, 4, 320, 900), ("환불 주문",), QueryPlan("환불 주문", steps))
    return out


class SameEveryRunTest(unittest.TestCase):
    maxDiff = 2000

    def test_no_order_and_no_choice_depends_on_the_run(self) -> None:
        said = {}
        for seed in SEEDS:
            done = subprocess.run([sys.executable, __file__, "say"], env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stderr)
            said[seed] = json.loads(done.stdout)
        first = said[SEEDS[0]]
        self.assertEqual(len(first["many"][0][2]["c"]["items"]), 200)  # more were found than an answer holds
        for seed in SEEDS[1:]:
            for kb, answers in first.items():
                with self.subTest(kb, seed=seed):
                    self.assertEqual(said[seed][kb], answers)


if __name__ == "__main__":
    if sys.argv[1:] == ["say"]:
        print(json.dumps(everything(), default=str))
    else:
        unittest.main()
