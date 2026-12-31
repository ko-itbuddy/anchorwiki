"""The lookups for a wide search tell enough: with the formulas of `find_themes` they give the same groups. All names are invented."""

from __future__ import annotations

import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain import themes  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
WORDS = "refund invoice mail window order stock price coupon member review ship notice".split()


def fn(n: int, rnd: random.Random) -> dict[str, str]:
    name = "_".join(rnd.sample(WORDS, rnd.randint(1, 3))) + f"_{n}"
    return {"id": f"fn.shop/m{n % 7}.py::{name}", "type": "function", "label": name, "summary": " ".join(rnd.choices([*WORDS, "환불", "재고"], k=rnd.randint(0, 5))),
            "attrs_json": json.dumps({"path": f"m{n % 7}.py", "symbol": name}), "origin": "extract", "confidence": "heuristic"}


def by_lookups(store: SqliteStore, asked: list[str]) -> list[themes.Theme]:
    wanted = sorted({p for word in asked for p in themes.parts(word)})
    count, groups, members = store.group_counts()
    known = store.rows_with_words(wanted)
    if not groups or not known:
        return []
    weight = {w: math.log(1 + (count - known[w] + 0.5) / (known[w] + 0.5)) for w in wanted if w in known}
    scored = []
    for group, (size, hits) in store.groups_with_words(weight).items():
        room = themes._SATURATION * (1 - themes._LENGTH + themes._LENGTH * size / (members / groups))
        hits = {w: hits[w] for w in weight if w in hits}
        scored.append((round(sum(weight[w] * n * (themes._SATURATION + 1) / (n + room) for w, n in hits.items()), 6), group, hits))
    best = sorted(scored, key=lambda s: (-s[0], s[1]))[:themes.MOST_THEMES]
    of, found = store.members_of([g for _, g, _ in best], weight), []
    for score, group, hits in best:
        fit = {m: sum(weight[w] for w in hits if w in held) / (1 + 0.02 * words) for m, (words, held) in of[group].items()}
        found.append(themes.Theme(group, score, tuple(sorted(hits, key=lambda w: (-weight[w] * hits[w], w))), tuple(sorted(fit, key=lambda m: (-fit[m], m)))))
    return found


class GroupLookups(unittest.TestCase):
    def store(self, nodes: list[dict[str, str]], groups: dict[str, list[str]], refuted: set[str] = frozenset()) -> SqliteStore:
        store = SqliteStore(str(Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb.db"))
        rows = Rows.empty()
        rows.set_table("node", nodes)
        store.rebuild(rows, PACK, "x", groups=groups, refuted=refuted)
        return store

    def test_the_same_groups_as_from_all_rows(self) -> None:
        rnd, filled = random.Random(193), 0
        for _ in range(6):
            nodes = [fn(n, rnd) for n in range(60)]
            ids = [n["id"] for n in nodes]
            groups = {f"g{k}": rnd.sample(ids, rnd.randint(1, 9)) for k in range(12)}
            groups["g.gone"] = ["fn.shop/none.py::not_there"]
            refuted = {f"node:{i}" for i in rnd.sample(ids, 8)} | {f"node:{i}" for i in groups["g3"]}
            store = self.store(nodes, groups, refuted)
            may = {n["id"]: n for n in nodes if f"node:{n['id']}" not in refuted}
            for asked in ([], ["zeppelin"], ["환불"], WORDS, *(rnd.sample(WORDS, rnd.randint(1, 3)) for _ in range(20))):
                expected = themes.find_themes(may, groups, asked)
                self.assertEqual(by_lookups(store, asked), expected, asked)
                filled += bool(expected)
        self.assertGreater(filled, 100)

    def test_no_number_tells_of_a_refuted_row(self) -> None:
        rnd = random.Random(1)
        nodes = [fn(n, rnd) for n in range(10)]
        ids = [n["id"] for n in nodes]
        groups = {"g.a": ids[:4], "g.b": [ids[9]]}
        with_it, without = self.store(nodes, groups, {f"node:{ids[9]}"}), self.store(nodes[:9], {"g.a": ids[:4]})
        self.assertEqual(with_it.group_counts(), (9, 1, 4))
        self.assertEqual(with_it.group_counts(), without.group_counts())
        self.assertEqual(with_it.rows_with_words(WORDS), without.rows_with_words(WORDS))
        self.assertEqual(with_it.groups_with_words(WORDS), without.groups_with_words(WORDS))
        self.assertEqual(with_it.members_of(["g.b"], WORDS), {"g.b": {}})

    def test_without_groups_nothing_is_kept(self) -> None:
        store = self.store([fn(1, random.Random(1))], {})
        self.assertEqual((store.group_counts(), store.rows_with_words(WORDS), store.groups_with_words(WORDS)), ((0, 0, 0), {}, {}))


if __name__ == "__main__":
    unittest.main()
