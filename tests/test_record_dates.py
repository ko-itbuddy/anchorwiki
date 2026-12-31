"""Since when a row says what it says: stored with it."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.domain.answer_schema import build_answer_packet, render_answer_markdown  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.source_date import IN_FUTURE  # noqa: E402
from gungye_wiki.domain.record_date import ELSEWHERE, NOT_STORED as NO_LINE, RecordDate, RowTimes, all_times, describe_record, describe_record_korean  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402
from test_leads import said  # noqa: E402


def node(name: str = "a", summary: str = "one", **more: str) -> dict:
    return {"id": f"fn.s/{name}.py::it's", "type": "function", "label": name, "summary": summary, "attrs_json": "{}",
            "origin": "extract", "confidence": "heuristic", **more}


def proof(name: str = "a", text: str = "t1", commit: str = "c1", seq: int = 1, line: int = 1) -> dict:
    return {"row_key": f"node:fn.s/{name}.py::it's", "seq": seq, "kind": "code", "source": "s",
            "locator_json": json.dumps({"path": f"{name}.py", "line": line}), "anchor_json": json.dumps({"commit": commit, "sha256": text})}


def key(name: str = "a") -> str:
    return f"node:fn.s/{name}.py::it's"



class StoredDatesTest(unittest.TestCase):
    """What an answer reads: the lines of the asked rows alone."""

    NOW = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)

    def setUp(self) -> None:
        self.dumps = str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "dumps")
        self.clock = FixedClock(self.NOW)
        self.codec = WikiCodec(clock=self.clock)
        self.write(node(), node("b"))

    def test_it_is_told_in_words(self) -> None:
        exact, commit, unknown = "exact", "commit_date", "unknown"
        old, new = "2021-01-01T12:00:00Z", "2024-01-01T12:00:00Z"
        for when, english, korean in (
            (RecordDate(new, exact, new, exact), "since 2024-01-01", "2024-01-01 기록"),
            (RecordDate(new, exact, old, commit), "since 2024-01-01, first written 2021-01-01 (commit date)", "2024-01-01 기록, 처음은 2021-01-01 커밋"),
            (RecordDate(new, commit), "since 2024-01-01 (commit date)", "2024-01-01 커밋"),
            (RecordDate("", unknown, old, exact, ELSEWHERE), f"date unknown ({ELSEWHERE}), first written 2021-01-01",
             "날짜 알 수 없음 (이 프로그램 밖에서 바뀜), 처음은 2021-01-01"),
            (RecordDate(), "date unknown", "날짜 알 수 없음"),
        ):
            self.assertEqual((describe_record(when), describe_record_korean(when)), (f"in this KB: {english}", f"위키에 {korean}"))

    def write(self, *nodes: dict) -> None:
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", list(nodes))
        rows.set_table("edge", [{"src": n["id"], "rel": "calls", "dst": other["id"], "origin": "agent", "confidence": "heuristic"}
                               for n, other in zip(nodes, reversed(nodes)) if n is not other])
        rows.set_table("evidence", [proof(n["label"]) for n in nodes])
        self.codec.write(self.dumps, rows)

    def dates(self, *keys: str, days: int = 0) -> list[tuple[str, str, str]]:
        found = self.codec.record_dates(self.dumps, keys, self.NOW + timedelta(days=days))
        self.assertEqual(list(found), list(keys))
        return [(w.recorded_at[:10], w.first_recorded_at[:10], w.recorded_unknown_reason) for w in found.values()]

    def test_nodes_and_relations_have_their_own(self) -> None:
        self.clock.set(self.NOW + timedelta(days=1))
        self.write(node(summary="two"), node("b"))
        edge = f"edge:{node()['id']}|calls|{node('b')['id']}"
        self.assertEqual(self.dates(key(), key("b"), edge, key("none"), days=1), [
            ("2026-05-02", "2026-05-01", ""), ("2026-05-01", "2026-05-01", ""), ("2026-05-01", "2026-05-01", ""), ("", "", NO_LINE),
        ])

    def test_what_was_changed_by_hand_and_what_is_in_the_future_has_no_date(self) -> None:
        path = Path(self.dumps) / "node.sql"
        path.write_text(path.read_text(encoding="utf-8").replace("'one'", "'by hand'", 1), encoding="utf-8")
        self.assertEqual(self.dates(key()), [("", "2026-05-01", ELSEWHERE)])
        self.assertEqual(self.dates(key("b"), days=-1), [("", "", IN_FUTURE)])

    def test_a_kept_view_gives_the_same_dates_at_any_time(self) -> None:
        """A view keeps the times of the nodes, and not what they mean today: a time can lie in the future."""
        self.clock.set(self.NOW + timedelta(days=2))
        self.write(node(summary="two"), node("b"), node("c"))
        by_hand = Path(self.dumps) / "node.sql"
        by_hand.write_text(by_hand.read_text(encoding="utf-8").replace("'two'", "'by hand'", 1), encoding="utf-8")
        times = Path(self.dumps) / "row_time.sql"  # one line twice, as after a merge, and one line gone
        lines = times.read_text(encoding="utf-8").splitlines(keepends=True)
        b, c = (next(x for x in lines if f"node:fn.s/{name}.py" in x) for name in "bc")
        lines.insert(lines.index(b), b.replace("2026-05-01", "2026-04-01"))
        lines.remove(c)
        times.write_text("".join(lines), encoding="utf-8")
        keys = [key(), key("b"), key("c"), key("none")]
        state = self.codec.load(self.dumps)
        nodes = all_times(state.rows, state.times).of_nodes()
        kept = RowTimes(**json.loads(json.dumps({"since": nodes.since, "rows": nodes.rows})))
        seen = set()
        for days in (-40, -1, 0, 1, 2, 9):
            now = self.NOW + timedelta(days=days)
            told = self.codec.record_dates(self.dumps, keys, now)
            self.assertEqual(kept.of(keys, now), told)
            seen |= {when.recorded_unknown_reason for when in told.values()}
        self.assertEqual(seen, {"", ELSEWHERE, IN_FUTURE, NO_LINE})


class ShownTest(GitKBCase):
    def dated_kb(self) -> None:
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        self.register()

    def test_query_and_answer_show_it(self) -> None:
        self.dated_kb()
        self.assertRegex(self.ok("query", "apply_refund"), r"; in this KB: since \d{4}-\d\d-\d\d")
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json"))
        nodes = [f for f in packet["facts"] if f["type"] != "chunk"]
        self.assertTrue(nodes)
        self.assertTrue(packet["edges"])  # a relation in an answer carries more than what is stored
        self.assertEqual({(f["recorded_precision"], f["first_recorded_precision"]) for f in nodes + packet["edges"]}, {("exact", "exact")})
        listed = [line for line in self.ok("answer", "apply_refund").split("## 1a.")[1].split("## 2.")[0].splitlines() if line.startswith("    - ")]
        self.assertTrue(listed)
        for line in listed:
            self.assertRegex(line, r"위키에 \d{4}-\d\d-\d\d 기록")
        asked = [line for line in self.ok("query", "apply_refund").split("[relations]")[1].split("[s1]")[0].splitlines() if line.startswith("    - ")]
        self.assertTrue(asked)
        for line in asked:
            self.assertRegex(line, r"in this KB: since \d{4}-\d\d-\d\d")
        items = [i for r in packet["relations"] for g in r["groups"] for i in g["items"]]
        self.assertEqual({(i["recorded_precision"], i["first_recorded_precision"]) for i in items}, {("exact", "exact")})
        plan = self.tmp / "graph.json"
        steps = [("Seed", {"text": "apply_refund", "limit": 1}, "s"), ("Expand", {"var": "s"}, "g")]
        plan.write_text(json.dumps({"question": "apply_refund", "steps": [{"op": op, "args": args, "out": out} for op, args, out in steps]}), encoding="utf-8")
        relations = [line for line in self.ok("answer", "--plan", str(plan)).splitlines() if "--> `" in line]
        self.assertTrue(relations)
        for line in relations:
            self.assertRegex(line, r"위키에 \d{4}-\d\d-\d\d 기록")

    def test_a_change_of_the_evidence_alone_moves_the_date(self) -> None:
        self.dated_kb()
        row = {"id": "fn.refund_rule", "type": "function", "label": "refund rule", "summary": "what is paid back", "origin": "owner",
               "confidence": "heuristic", "attrs_json": json.dumps({"path": "app.py", "symbol": "apply_refund"})}

        def recorded(*ranges: tuple[int, int]) -> str:
            time.sleep(1.1)  # a stored time counts in seconds: this write is a later one than the last
            proofs = [json.dumps({"kind": "code", "source": "app", "locator_json": json.dumps({"path": "app.py", "line": a, "line_end": b})}) for a, b in ranges]
            self.ok("record", "node", "--json", json.dumps(row), *(part for proof in proofs for part in ("--evidence", proof)))
            packet = json.loads(self.ok("answer", "refund rule", "--format", "json"))
            return next(f["recorded_at"] for f in packet["facts"] if f["id"] == row["id"])

        first = recorded((1, 1), (2, 2))
        other_text = recorded((1, 2), (2, 2))  # the row says the same, what it cites does not
        time.sleep(1.1)
        codec = WikiCodec()
        rows = codec.read(str(self.kb / "dumps"))
        rows.set_table("evidence", [e for e in rows.table("evidence") if not (e["row_key"] == f"node:{row['id']}" and int(e["seq"]) == 2)])
        codec.write(str(self.kb / "dumps"), rows)
        packet = json.loads(self.ok("answer", "refund rule", "--format", "json"))
        one_left = next(f["recorded_at"] for f in packet["facts"] if f["id"] == row["id"])
        same_again = recorded((1, 2))
        self.assertLess(first, other_text)
        self.assertLess(other_text, one_left)
        self.assertEqual(same_again, one_left)

    def test_a_lead_has_its_dates_too(self) -> None:
        self.dated_kb()
        codec = WikiCodec()
        rows = codec.read(str(self.kb / "dumps"))
        led_to = next(n["id"] for n in rows.table("node") if n["label"] == "apply_refund")
        said(rows, led_to, "sprocket")
        codec.write(str(self.kb / "dumps"), rows)
        self.ok("build")
        packet = json.loads(self.ok("answer", "sprocket", "--format", "json"))
        self.assertEqual([f["id"] for f in packet["leads"]], [led_to])
        self.assertEqual(packet["leads"][0]["recorded_precision"], "exact")
        self.assertTrue(packet["leads"][0]["evidence"][0]["source_date"])
        for command, dated in (("query", "in this KB: since 20"), ("answer", "위키에 20")):
            line = next(x for x in self.ok(command, "sprocket").splitlines() if led_to in x)
            self.assertIn(dated, line)

    def test_every_item_says_which_kb_it_is_from(self) -> None:
        pin = {"kind": "code", "source": "s", "seq": 1, "locator_json": "{}", "anchor_json": "{}"}
        row = {"id": "a", "type": "function", "attrs_json": "{}"}
        for kbs, name in (((), ""), (({"name": "shop", "id": "k1", "visibility": "private"},), "shop")):
            found = build_answer_packet(
                question="q", kb="kb", ev_by_key={"node:a": [pin], "node:b": [pin]}, adapter_by_kind={}, kbs=kbs, leads=[dict(row, id="b")],
                bundle={"g": {"kind": "graph", "items": [row], "edges": [{"src": "a", "rel": "calls", "dst": "b"}]},
                        "c": {"kind": "counts", "items": [{"count": 1}]}, "d": {"kind": "drifts", "items": [{"status": "same"}]}},
                stale=[{"id": "a"}]).to_dict()
            self.assertEqual((found["kb"], found["kbs"], found["schema_version"]), ("kb", list(kbs), 3))
            for part in ("facts", "leads", "edges", "stale", "counts", "drifts"):
                self.assertEqual([item["kb"] for item in found[part]], [name], part)
            passage = build_answer_packet(
                question="q", kb="kb", ev_by_key={}, adapter_by_kind={}, kbs=kbs,
                bundle={"p": {"kind": "chunks", "items": [{"chunk_id": "c", "source": "s", "text": "t"}]}}).to_dict()["facts"][0]
            self.assertEqual((passage["kb"], passage["evidence"][0]["kb"]), (name, name))
            self.assertEqual([p["kb"] for part in ("facts", "leads") for f in found[part] for p in f["evidence"]], [name, name])

    def test_an_answer_states_what_its_kb_says_of_itself(self) -> None:
        self.register()
        ask = lambda: json.loads(self.ok("answer", "refund", "--format", "json"))["kbs"]  # noqa: E731
        toml = self.kb / "kb.toml"
        toml.write_text(re.sub(r"(?m)^\[kb\]\n(?:\w+ = .*\n)*", "", toml.read_text(encoding="utf-8")), encoding="utf-8")
        self.assertEqual(ask(), [])
        with toml.open("a", encoding="utf-8") as out:
            out.write('\n[kb]\nid = "' + "a" * 32 + '"\nname = "shop"\nvisibility = "private"\n')
        self.assertEqual(ask(), [{"name": "shop", "id": "a" * 32, "visibility": "private"}])

    def test_a_relation_without_evidence_has_its_date_too(self) -> None:
        edge = {"src": "a", "rel": "calls", "dst": "b"}
        when = RecordDate("2025-06-07", "exact", "2024-01-02", "commit_date")
        packet = build_answer_packet(
            question="q", kb="kb", bundle={"p": {"kind": "edges", "items": [edge]}}, ev_by_key={}, adapter_by_kind={}, edge_by_key={("a", "calls", "b"): edge},
            record_by_key={"edge:a|calls|b": when}, answered_at="2026-12-23T00:00:00+00:00")
        self.assertEqual(when.to_dict().items() - packet.edges[0].items(), set())
        self.assertIn("`b` · 위키에 2025-06-07 기록, 처음은 2024-01-02 커밋", render_answer_markdown(packet))


if __name__ == "__main__":
    unittest.main()
