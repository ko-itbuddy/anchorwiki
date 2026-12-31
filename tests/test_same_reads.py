"""Every reading method of the SQLite store gives the answers in `same_reads.json`, and reads no more tables whole than is written there.

Asked are the two example wikis and an invented one that holds rows of every table. Who changes an example, or an answer on purpose, records
anew and reads the difference: `python tests/test_same_reads.py --record`.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from tests.living_codec import example_rows  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.opened import chunks_of  # noqa: E402
from gungye_wiki.adapters.store.read_models import VIEW, cols  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain.filters import Condition, Page, Where  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER, Rows, StoreUnreadableError, canonical_json  # noqa: E402
from gungye_wiki.domain.record_date import RowTimes  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256, parse_row_key  # noqa: E402
from tests.test_lookups_use_an_index import whole_reads  # noqa: E402

RECORDED = Path(__file__).with_name("same_reads.json")
LONGEST = 400  # characters of an answer that is written down in full; of a longer one its length and hash
FEW = 100  # values that a statement may hold here: a list of names has to go in as one
NOBODY = [f"nobody.{n}" for n in range(FEW + 50)]
Call = tuple[str, tuple[Any, ...]]


def _invented() -> tuple[Rows, dict[str, Any]]:
    """Rows of all tables. All names are made up."""
    rows = Rows.empty()
    held = {"origin": "agent", "confidence": "heuristic"}
    sure = {"origin": "agent", "confidence": "confirmed"}

    def add(table: str, *given: Mapping[str, Any]) -> None:
        for row in given:
            rows.upsert(table, dict(row))

    def node(name: str, kind: str, label: str, summary: str = "", attrs: Mapping[str, Any] | None = None, how: Mapping[str, str] = held) -> None:
        add("node", {"id": name, "type": kind, "label": label, "summary": summary, "attrs_json": canonical_json(dict(attrs or {})), **how})

    add("source", {"name": "app", "kind": "code", "location": "/invented/app", "main_branch": "main", "settings_json": "{}"},
        {"name": "wiki", "kind": "doc", "location": "/invented/wiki", "main_branch": None, "settings_json": "{}"},
        {"name": "unread", "kind": "doc", "location": "/invented/unread", "main_branch": None, "settings_json": "{}"})
    pay, back, fire = "fn.app/pay.py::payOrder", "fn.app/pay.py::pay_back", "fn.app/fire.py::불끄기"
    node(pay, "function", "payOrder", "Pays an order 🧾", {"path": "app/pay.py", "symbol": "payOrder", "language": "python"}, sure)
    node(back, "function", "pay_back", "Pays 100% back, it's \"slow\"", {"path": "app/pay.py", "symbol": "pay_back"})
    node(fire, "function", "불끄기", "불을 끈다", {"path": "app/fire.py", "symbol": "불끄기"})
    node("fn.app/fire.py::Übung", "function", "Übung", "불나방 연습", {"path": "app/fire.py", "symbol": "Übung", "language": "PYTHON"})
    node("tb.orders", "table", "orders", "payments of orders", {"database": "shop", "schema": "main", "incomplete": True})
    node("tb.users", "table", "users", "", {"database": "Shop", "schema": "main", "incomplete": False})
    no_address = {"reason": "no address", "rel": "calls", "state": "open", "tool": "reader"}
    node("gap.one", "gap", "a call to nowhere", "", {"kind": "http", "waits": 3, **no_address})
    node("gap.two", "gap", "another call", "", {"kind": "http", "waits": 12, "method": "GET", **no_address})
    node("dec.back", "decision", "Pay back within 7 days", "환불은 7일 안에", {"state": "decided", "decided_on": "2026-01-02"}, sure)
    node("dec.open", "decision", "Who pays the fee", "", {"state": "open"})
    node("rt.pay", "route", "POST /pay", "", {"method": "POST", "path": "/pay"})
    for start, rel, end in ((pay, "calls", back), (back, "calls", fire), (fire, "calls", pay), ("fn.app/fire.py::Übung", "calls", fire), ("rt.pay", "routes", pay)):
        add("edge", {"src": start, "rel": rel, "dst": end, **(sure if end == fire else held)})

    def place(path: str, line: int) -> str:
        return canonical_json({"path": path, "line": line, "line_end": line + 1})

    def page(name: str, section: str) -> str:
        return canonical_json({"doc_id": name, "section": section})

    for key, seq, kind, source, where in (
        (f"node:{pay}", 1, "code", "app", place("app/pay.py", 1)), (f"node:{pay}", 2, "doc", "wiki", page("pay.md", "Paying")), (f"node:{back}", 1, "code", "app", place("app/pay.py", 9)),
        (f"node:{fire}", 1, "code", "app", place("app/fire.py", 1)), ("node:dec.back", 1, "doc", "wiki", page("pay.md", "Back")), (f"edge:{pay}|calls|{back}", 1, "code", "app", place("app/pay.py", 3)),
    ):
        add("evidence", {"row_key": key, "seq": seq, "kind": kind, "source": source, "locator_json": where, "anchor_json": '{"commit":"abc123"}'})
    for name, source, where, parent, text in (
        ("c.pay", "app", place("app/pay.py", 1), None, "def payOrder(order): return pay_back(order) if order.late else order"),
        ("c.pay.2", "app", place("app/pay.py", 9), "c.pay", "불 이 났다. orders are payed back"),
        ("d.pay", "wiki", page("pay.md", "Paying"), None, "An order is payed once. 주문은 한 번 결제한다."),
        ("d.back", "wiki", page("pay.md", "Back"), "d.pay", "환불은 7일 안에 된다 🧾"),
        ("d.rule", "wiki", page("pay.md", "Line"), None, "---"),
        ("d.한글", "wiki", page("규칙/요금.md", "요금"), None, "요금은 없다. Fee: none"),
    ):
        add("chunk", {"chunk_id": name, "source": source, "locator_json": where, "anchor_json": "{}", "parent_id": parent, "text": text})
    for passage, row, how in (("c.pay", pay, sure), ("c.pay.2", back, held), ("d.pay", pay, held), ("d.back", "dec.back", sure)):
        add("chunk_node", {"chunk_id": passage, "node_id": row, **how})
    for key, phrase in (("refund", "refund"), ("money.back", "money back"), ("money", "money"), ("cash", "cash"), (f"say.{fire}", "fire"), ("spare", "spare")):
        add("concept", {"key": key, "phrase": phrase, "confidence": "heuristic"})
    for start, rel, end in (("refund", "synonym", "money.back"), ("cash", "isA", "money"), ("money", "causes", "spare")):
        add("concept_rel", {"src": start, "rel": rel, "dst": end, "evidence": "said so", "confidence": "heuristic"})
    for word, key, how in (("환불", "refund", sure), ("payback", "refund", held), ("돈", "money", sure), ("소방", f"say.{fire}", held), ("불 끄는 것", f"say.{fire}", sure), ("현금", "cash", sure)):
        add("term", {"term": word, "concept": key, "evidence": "said so", **how})
    for row, key in ((back, "refund"), ("dec.back", "refund"), (fire, f"say.{fire}"), ("tb.orders", "money")):
        add("node_concept", {"node_id": row, "concept": key, "evidence": "said so", "confidence": "confirmed" if row == back else "heuristic"})
    for row, verdict, checklist in ((pay, "pass", "3"), ("dec.back", "pass", "person"), ("tb.users", "refuted", "3"), (fire, "pass", "3")):
        seen = rows.get("node", (row,))
        assert seen is not None
        cited = [e for e in rows.table("evidence") if e["row_key"] == f"node:{row}"]
        add("review", {
            "row_key": f"node:{row}", "round": 1, "verdict": verdict, "row_sha256": compute_row_sha256("node", seen, cited), "reason": "looked at", "reviewer_checklist_version": checklist,
            "reviewed_at": "2026-12-25T00:00:00+00:00"})
    add("schema_migration", {"version": "9000-invented", "pack": "code-repo", "applied_at": "2026-12-25T00:00:00+00:00", "sha256": "0" * 64})
    add("former_name", {"name": "fn.app/old.py::run", "node": pay})
    at = {pay: "2026-12-01T00:00:00Z", back: "2026-12-03T00:00:00Z", "tb.users": "2026-12-02T00:00:00Z"}
    dates = RowTimes("2026-11-30T00:00:00Z", {f"node:{pay}": [at[pay], None, True], f"node:{back}": [at[back], at[back], False], f"node:{fire}": [None, None, False]})
    return rows, {"times": {"@created": at}, "dates": dates}


PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


def wikis() -> Iterator[tuple[str, Any, Rows, dict[str, Any]]]:
    for name, pack in (("shop", "code-repo"), ("town-library", "policy-docs")):
        yield name, TomlPackLoader().load(str(ROOT / "packs" / pack)), example_rows(name), {}
    yield "invented", PACK, *_invented()


def _written(part: str) -> Callable[[str], str]:
    return lambda text: part if part in text.lower() else ""


def _filters(rows: Rows) -> list[Where]:
    nodes = rows.table("node")
    ids, types = [n["id"] for n in nodes], sorted({n["type"] for n in nodes})
    held = Counter((field, type(value).__name__) for n in nodes for field, value in json.loads(n["attrs_json"]).items() if isinstance(value, (str, int)))
    out = [
        Where(), Where(types=tuple(types[:2])), Where(sources=(rows.table("source")[0]["name"],)), Where(confidences=("confirmed",)), Where(reviewed=("no",)), Where(reviewed=("pass",)),
        Where(reviewed=("no", "refuted")), Where(ids=(frozenset(ids[:5]),)), Where(ids=(frozenset(ids[:8]), frozenset([*ids[4:], *NOBODY])), confidences=("confirmed", "heuristic")),
    ]
    with_it = {field: {n["type"] for n in nodes if field in json.loads(n["attrs_json"])} for field, _ in held}
    lacks = {field: any(n["type"] in kinds and field not in json.loads(n["attrs_json"]) for n in nodes) for field, kinds in with_it.items()}
    for field, _ in sorted(held, key=lambda f: (not lacks[f[0]], -held[f], f))[:3]:  # first those that a row of the same type has no value for
        values = [v for n in nodes if (v := json.loads(n["attrs_json"]).get(field)) is not None]
        declare = tuple(sorted(with_it[field]))
        first, last = min(values), max(values)
        for op, given in (("=", [first]), ("!=", [first]), ("<", [last]), ("<=", [first]), (">", [first]), (">=", [last]), ("in", [first, last]), ("within", [first, last]), ("~", [str(first)[:4].upper()])):
            out.append(Where(conditions=(Condition(field, op, tuple(given), declare),), include_unknown=op in ("=", "~", "within")))
    two = [w.conditions[0] for w in out if w.conditions]
    return [*out, Where(types=tuple(types), conditions=(two[1], two[-1])), Where(conditions=(two[1], two[-1]), include_unknown=True)]


def calls(rows: Rows) -> list[Call]:
    """What is asked of a wiki with these rows."""
    nodes, chunks = rows.table("node"), rows.table("chunk")
    ids, passages, labels = [n["id"] for n in nodes], [c["chunk_id"] for c in chunks], [n["label"] for n in nodes[:4]]
    words = [*sorted({w for label in labels for w in re.findall(r"\w+", label)})[:5], "환불", "order", "소방"]
    keys, concepts = [f"node:{i}" for i in ids], [c["key"] for c in rows.table("concept")]
    kinds, sources = sorted({n["type"] for n in nodes}), [s["name"] for s in rows.table("source")]
    where = _filters(rows)
    field = next(w.conditions[0].field for w in where if w.conditions)
    held = sorted((json.loads(n["attrs_json"])[field], n["id"]) for n in nodes if field in json.loads(n["attrs_json"]))
    documents = [(c["source"], d) for c in chunks if (d := json.loads(c["locator_json"]).get("doc_id"))]
    pairs = sorted({w[i:i + 2] for w in ("환불하다", *words) for i in range(len(w) - 1)})
    out: list[Call] = []
    for w in where:
        out += [("search_nodes", (words, None, 50, w)), ("search_said", (words, None, 50, w)), ("search_chunks", (words, 50, w)), ("matching", (w,)), ("unknown", (w,))]
    for w in (where[0], where[1], where[4], where[-1]):
        for desc in (False, True):
            page = Page(by=field, desc=desc, limit=3)
            out += [("list_nodes", (w, page)), ("list_nodes", (w, page, held[1])), ("list_nodes", (w, page, (None, ids[0]))), ("search_nodes", (words, kinds[-1:], 5, w, page)),
                    ("search_nodes", (words, None, 5, w, page, held[0])), ("search_nodes", (words, None, 5, w, page, (None, ids[0])))]
    out += [
        ("search_nodes", (words, kinds[:1])), ("search_said", (words, kinds[-1:])), ("search_nodes", (words, kinds, 3)),
        ("list_nodes", (Where(), Page(limit=4))), ("list_nodes", (Where(), Page(by="@created", limit=20))), ("search_nodes", ([],)), ("search_nodes", (['"', "*"],)), ("search_chunks", ([],)),
        ("search_chunks", (words, 5, Where(passages=True))), ("search_chunks", (words, 5, Where(passages=True, sources=tuple(sources[1:]), confidences=("confirmed",)))),
        ("values", (field,)), ("values", (field, ids[:3] + NOBODY)), ("values", (field, [])), ("values", ("@created",)),
        ("words_held", ([words[:2], words[2:], []],)), ("words_held", ([words[:2], ["환불"]], sources[:1])),
        ("holders", (words, ids + passages + NOBODY)), ("holders", (words, ids, True)), ("holders", (["불", "가", "a"], ids + passages, True, True)), ("holders", (["불"], ids, False, True)), ("holders", ([], ids)),
        ("holding", ([([["pay"], ["order"]], _written("order")), ([["md"]], _written("md")), ([["refund", "s"]], _written("refund"))],)), ("holding", ([],)),
        ("sharing", (pairs + NOBODY, 1)), ("sharing", (pairs, 2)), ("sharing", ([], 1)),
        ("known_words", ([*words, "refund", "zzz", *NOBODY],)), ("known_words", ([],)),
        ("concepts_in", ("money back",)), ("concepts_in", ("환불과 돈은 어떻게 되나요",)), ("concepts_in", (" ".join([*labels, *concepts[:3]]),)), ("concepts_in", ("",)),
        ("under_names", ([label.lower() for label in labels] + NOBODY,)), ("under_names", ([],)),
        ("evidence", (keys[0],)), ("evidence", ("node:nobody",)), ("evidence_of", (keys + NOBODY,)), ("evidence_of", ([],)),
        ("load_all", ()), ("load_all", (("chunk", "node"),)), ("chunks", (passages[:4] + NOBODY,)), ("chunks", ([],)),
        ("neighbours", (ids[:3] + NOBODY,)), ("neighbours", (ids[:1], None, "out", 2)), ("neighbours", (ids[:4], "calls", "in", 1)), ("neighbours", (ids[-1:], None, "both", 2)),
        ("neighbours", (ids[:2], None, "both", 0)), ("neighbours", ([],)),
        ("by_id", ("node", ids[:6] + NOBODY)), ("by_id", ("chunk", passages[:3])), ("by_id", ("node", [])),
        ("passages_in", (documents[:3] + [("nobody", "x")],)), ("passages_in", ([],)), ("sources_read", ()),
        ("links_of", ("chunk_id", passages + NOBODY)), ("links_of", ("node_id", ids)), ("links_of", ("node_id", [])),
        ("terms_of", (concepts[0],)), ("terms_of", ("nobody",)), ("term_rules", ()), ("term_rules", (["환불", *words, *NOBODY],)), ("term_rules", ([],)),
        ("row_times", (keys + NOBODY,)), ("row_times", ([],)), ("fingerprint", ()), ("integrity_check", ()),
    ]
    return out


NOTHING_THERE: tuple[Call, ...] = (  # the same of a store without a file
    ("search_nodes", (["order"],)), ("search_said", (["order"],)), ("search_chunks", (["order"],)), ("matching", (Where(),)), ("unknown", (Where(conditions=(Condition("path", "=", ("x",)),)),)),
    ("list_nodes", (Where(), Page())), ("values", ("path",)), ("words_held", ([["order"]],)), ("holders", (["order"], ["x"])), ("holding", ([([["pay"]], _written("pay"))],)), ("sharing", (["or"], 1)),
    ("known_words", (["order"],)), ("concepts_in", ("order",)), ("under_names", (["order"],)), ("evidence", ("node:x",)), ("evidence_of", (["node:x"],)), ("load_all", ()), ("neighbours", (["x"],)),
    ("by_id", ("node", ["x"])), ("passages_in", ([("app", "x")],)), ("sources_read", ()), ("links_of", ("node_id", ["x"])), ("term_rules", ()), ("fingerprint", ()),
    ("integrity_check", ()),
)


def told(answer: Any, inside: bool = False) -> Any:
    """An answer as JSON holds it. A row keeps the order of its columns; a set, and what is looked up by a name, has none."""
    if isinstance(answer, Rows):
        return {t: told(answer.table(t), True) for t in TABLE_ORDER}
    if is_dataclass(answer) and not isinstance(answer, type):
        return {f.name: told(getattr(answer, f.name)) for f in fields(answer)}
    if isinstance(answer, Mapping):
        return {str(k): told(v, inside) for k, v in (answer.items() if inside else sorted(answer.items()))}
    if isinstance(answer, (set, frozenset)):
        return sorted(answer)
    return [told(x, True) for x in answer] if isinstance(answer, (list, tuple)) else answer


def written(method: str, answer: Any) -> Any:
    said = told(sorted(answer) if method == "sharing" else answer)  # no order is promised for these
    if method == "concepts_in":
        said["review"] = []  # the recorded store predated reviews in this result
    text = json.dumps(said, ensure_ascii=False)
    return said if len(text) <= LONGEST else f"{len(text)} characters, sha256 {hashlib.sha256(text.encode()).hexdigest()}"


def check_concept_reviews(picked: Rows, wiki: Rows) -> None:
    terms = {(row["term"], row["concept"]) for row in picked.table("term")}
    for row in picked.table("concept"):
        for value in (row["key"], row["key"].replace("_", " "), row["phrase"]):
            if word := value.strip():
                terms.update(((word, row["key"]), (word.lower(), row["key"])))
    expected = [r for r in wiki.table("review") if (key := parse_row_key(r["row_key"]))[0] == "term" and key[1] in terms]
    if sorted(map(canonical_json, picked.table("review"))) != sorted(map(canonical_json, expected)):
        raise AssertionError("concepts_in did not select the corresponding term reviews")


def answers(place: Path) -> Iterator[tuple[str, list[tuple[Call, Any, list[str]]]]]:
    """Wiki -> of each call: the call, its answer, and the tables that it read from the first row to the last."""
    for name, pack, rows, more in wikis():
        store = SqliteStore(str(place / f"{name}.db"))
        store.rebuild(rows, pack, f"state of {name}", **more)
        found = []
        with closing(store._connect()) as look:
            for method, given in calls(rows):
                answer, asked = getattr(store, method)(*given), list[str]()
                with store.reading():
                    conn = store._shared
                    assert conn is not None
                    conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, FEW)
                    conn.set_trace_callback(asked.append)
                    same = getattr(store, method)(*given)
                    conn.set_trace_callback(None)
                if told(same) != told(answer):
                    raise AssertionError(f"{name}: {method} says something else on a connection that is shared")
                if method == "concepts_in":
                    check_concept_reviews(answer, rows)
                selects = [sql for sql in asked if sql.startswith("SELECT") and not re.search(r"FROM 'main'\.'\w+_config'$", sql)]
                found.append(((method, given), written(method, answer), sorted({t for sql in selects for t in whole_reads(look, sql)})))
        yield name, found


def record() -> None:
    with tempfile.TemporaryDirectory() as folder:
        whole: dict[str, set[str]] = {}
        said: dict[str, list[Any]] = {}
        for name, found in answers(Path(folder)):
            said[name] = [[method, answer] for (method, _), answer, _ in found]
            for (method, _), _, tables in found:
                whole.setdefault(method, set()).update(tables)
    nothing = [[m, written(m, getattr(SqliteStore("/invented/nowhere/kb.db"), m)(*given))] for m, given in NOTHING_THERE]
    parts = {"nothing there": nothing, **said}
    lines = [f'"read whole": {json.dumps({m: sorted(t) for m, t in sorted(whole.items()) if t})}']
    lines += [f"{json.dumps(name)}: [\n" + ",\n".join(json.dumps(line, ensure_ascii=False) for line in held) + "\n]" for name, held in parts.items()]
    RECORDED.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")


class TestSameReads(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.recorded = json.loads(RECORDED.read_text(encoding="utf-8"))

    def setUp(self) -> None:
        self.place = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def same(self, call: Call, answer: Any, recorded: list[Any]) -> None:
        method, answered = recorded
        with self.subTest(method, given=str(call[1])[:300]):
            self.assertEqual(call[0], method, "the calls are others than those that were recorded")
            self.assertEqual(json.dumps(answer, ensure_ascii=False), json.dumps(answered, ensure_ascii=False))

    def test_the_wikis(self) -> None:
        for name, found in answers(self.place):
            self.assertEqual(len(found), len(self.recorded[name]), "the calls are others than those that were recorded")
            for (call, answer, tables), recorded in zip(found, self.recorded[name]):
                with self.subTest(wiki=name):
                    self.same(call, answer, recorded)
                    self.assertLessEqual(set(tables), set(self.recorded["read whole"].get(call[0], ())), f"{call[0]} reads a table from the first row to the last")

    def test_the_invented_wiki_holds_every_kind_of_row_and_every_method_finds_something(self) -> None:
        rows, _ = _invented()
        self.assertEqual([t for t in TABLE_ORDER if not rows.table(t)], [])
        empty = ([], {}, [[], []], [0, {}], None)
        found = {method for method, answer in self.recorded["invented"] if answer not in empty}
        self.assertEqual({method for method, _ in calls(rows)} - found, {"integrity_check"})
        self.assertLessEqual({method for method, _ in NOTHING_THERE}, found | {"integrity_check"})

    def test_a_store_without_a_file(self) -> None:
        store = SqliteStore(str(self.place / "kb.db"))
        for (method, given), recorded in zip(NOTHING_THERE, self.recorded["nothing there"], strict=True):
            self.same((method, given), written(method, getattr(store, method)(*given)), recorded)
        self.assertFalse(store.db_path.exists())

    def test_what_a_method_asks_with(self) -> None:
        rows, more = _invented()
        store = SqliteStore(str(self.place / "kb.db"))
        store.rebuild(rows, PACK, "a state", **more)
        sources = VIEW["source"]
        query = sources.select(sources.name, sources.main_branch).order_by(sources.name)
        with self.assertNoLogs(level="DEBUG"):
            self.assertEqual(store.pairs(query), [("app", "main"), ("unread", None), ("wiki", None)])
        self.assertEqual(store.dicts(query.limit(1)), [{"name": "app", "main_branch": "main"}])
        self.assertEqual([list(row) for row in store.dicts(sources.select(*cols("source")).limit(1))], [["name", "kind", "location", "main_branch"]])
        self.assertEqual((store.one(query), store.one(query.where(sources.name == "nobody"))), ("app", None))
        self.assertEqual((store.info("fingerprint"), store.info("nothing")), ("a state", None))
        for names in (["wiki", "app"], ["it's \"one\"", "🧾", "wiki", "app", *NOBODY], [], ["\ud800"]):
            with self.subTest(names=names[:3]):
                self.assertEqual([n for chunk in chunks_of(names) for n, _ in store.pairs(query.where(sources.name.in_(chunk)))], sorted({"app", "wiki"} & set(names)))
        with store.reading(), store._read() as conn:
            self.assertIsInstance(conn.execute("SELECT 1 AS n").fetchone(), sqlite3.Row)  # what the grouping reads with
            self.assertIs(conn, store._shared)

    def test_a_file_that_is_no_database(self) -> None:
        store = SqliteStore(str(self.place / "kb.db"))
        store.db_path.write_bytes(b"no database " * 1000)
        self.assertIsNone(store.fingerprint())
        with self.assertRaisesRegex(StoreUnreadableError, "^kb.db cannot be read as a database of this program"):
            store.term_rules()
        for method, given in (("load_all", ()), ("search_nodes", (["order"],)), ("evidence", ("node:x",)), ("sources_read", ())):
            with self.subTest(method), self.assertRaises(sqlite3.DatabaseError):
                getattr(store, method)(*given)


if __name__ == "__main__":
    if "--record" in sys.argv:
        record()
    else:
        unittest.main()
