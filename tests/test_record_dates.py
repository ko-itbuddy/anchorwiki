"""Since when a row says what it says: stored with it, or read once from the history of the dumps."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.vcs.dump_history import GitDumpHistory  # noqa: E402
from kagkit.application.record_dates_uc import dates_of_all  # noqa: E402
from kagkit.domain.answer_schema import build_answer_packet, render_answer_markdown  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.source_date import IN_FUTURE, day_of  # noqa: E402
from kagkit.domain.record_date import ELSEWHERE, NO_TIMES, NOT_STORED as NO_LINE, RecordDate, RowTimes, Seen, all_times, describe_record, describe_record_korean  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402
from test_leads import said  # noqa: E402
from test_source_dates import git, rezone  # noqa: E402


def node(name: str = "a", summary: str = "one", **more: str) -> dict:
    return {"id": f"fn.s/{name}.py::it's", "type": "function", "label": name, "summary": summary, "attrs_json": "{}",
            "origin": "extract", "confidence": "heuristic", **more}


def proof(name: str = "a", text: str = "t1", commit: str = "c1", seq: int = 1, line: int = 1) -> dict:
    return {"row_key": f"node:fn.s/{name}.py::it's", "seq": seq, "kind": "code", "source": "s",
            "locator_json": json.dumps({"path": f"{name}.py", "line": line}), "anchor_json": json.dumps({"commit": commit, "sha256": text})}


def key(name: str = "a") -> str:
    return f"node:fn.s/{name}.py::it's"


class RecordDatesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.kb = self.repo / "my kb"
        self.codec = SqlDumpCodec()
        self.write([], [], "2020-01-01")  # an empty KB comes first

    def write(self, nodes: list[dict], evidence: list[dict], day: str = "") -> None:
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", nodes)
        rows.set_table("evidence", evidence)
        self.codec.write(str(self.kb / "dumps"), rows)
        if day:
            self.commit(day)

    def commit(self, day: str, *args: str) -> None:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", day, "--allow-empty", *args, at=f"{day}T12:00:00+09:00")

    @command_scope()  # as every command runs
    def date(self, name: str = "a", kb: Path | None = None) -> str:
        dumps = (kb or self.kb) / "dumps"
        first, since = dates_of_all(self.codec.read(str(dumps)), self.codec, GitDumpHistory(dumps))[key(name)]

        def text(seen: Seen) -> str:
            return f"{day_of(seen.at)}{' or earlier' if seen.or_earlier else ''}"

        told = f"committed {text(since)}" if since else "not committed yet"
        return told + (f", first committed {text(first)}" if first and (not since or day_of(first.at) != day_of(since.at)) else "")

    def test_only_what_the_row_says_moves_the_date(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.assertEqual(self.date(), "committed 2021-01-01")
        self.write([node(confidence="confirmed"), node("b")], [proof(commit="c2", line=9), proof("b")], "2022-01-01")
        self.assertEqual((self.date(), self.date("b")), ("committed 2021-01-01", "committed 2022-01-01"))
        self.write([node(summary="two")], [proof(commit="c2")], "2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")
        self.write([node(summary="two")], [proof(text="t2", commit="c3")], "2024-01-01")
        self.assertEqual(self.date(), "committed 2024-01-01, first committed 2021-01-01")

    def test_the_evidence_belongs_to_what_the_row_says(self) -> None:
        both = [proof(), proof(text="t2", seq=2)]
        self.write([node()], both, "2021-01-01")
        self.write([node()], [proof(text="t2", seq=1), proof(seq=2)], "2022-01-01")  # numbered anew
        self.assertEqual(self.date(), "committed 2021-01-01")
        self.write([node()], [proof(text="t2", seq=1)])  # one is gone, and so the review no longer fits
        self.assertEqual(self.date(), "not committed yet, first committed 2021-01-01")
        self.commit("2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")

    def test_old_content_that_is_not_committed_again(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.write([node()], [proof()])
        self.assertEqual(self.date(), "not committed yet, first committed 2021-01-01")

    def test_a_time_zone_that_no_clock_has(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        rezone(self.repo, "+5117")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        rezone(self.repo, "-7530")
        self.assertEqual(self.date(), "committed 2022-01-01, first committed 2021-01-01")

    def test_a_copy_in_a_folder_below_is_not_the_dump(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        shutil.copytree(self.kb / "dumps", self.repo / "copy")
        shutil.move(self.repo / "copy", self.kb / "dumps" / "old")
        self.commit("2022-01-01")
        self.assertEqual(self.date(), "committed 2021-01-01")

    def test_a_text_that_came_back_counts_from_its_return(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.write([node()], [proof(commit="c2")], "2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")
        self.write([node(confidence="confirmed")], [proof(commit="c3", seq=2)], "2023-06-01")  # no break
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")
        self.write([node()], [proof(text="t2")], "2024-01-01")
        self.write([node()], [proof()], "2025-01-01")  # the same for a cited text
        self.assertEqual(self.date(), "committed 2025-01-01, first committed 2021-01-01")
        self.write([], [], "2025-06-01")
        self.write([node()], [proof()], "2026-01-01")  # and for a row that was gone
        self.assertEqual(self.date(), "committed 2026-01-01, first committed 2021-01-01")

    def test_not_committed_until_it_is(self) -> None:
        self.write([node()], [proof()])
        self.assertEqual(self.date(), "not committed yet")
        self.commit("2021-01-01")
        self.assertEqual(self.date(), "committed 2021-01-01")
        self.write([node(summary="two")], [proof()])
        self.assertEqual(self.date(), "not committed yet, first committed 2021-01-01")

    def test_where_the_history_begins_the_row_may_be_older(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        for name in ("renamed", "shallow", "imported"):
            with self.subTest(name):
                if name == "renamed":
                    git(self.repo, "mv", "my kb", "kb2")
                    self.commit("2022-01-01")
                    self.assertEqual(self.date(kb=self.repo / "kb2"), "committed 2022-01-01 or earlier")
                elif name == "shallow":
                    git(self.repo, "clone", "-q", "--depth", "1", self.repo.as_uri(), str(self.repo.parent / "shallow"))
                    git(self.repo.parent / "shallow", "remote", "set-url", "origin", "https://example.com/kb.git")
                    self.assertEqual(self.date(kb=self.repo.parent / "shallow" / "kb2"), "committed 2022-01-01 or earlier")
                else:
                    other = self.repo.parent / "other"
                    other.mkdir()
                    git(other, "init", "-q", "-b", "main")
                    shutil.copytree(self.repo / "kb2", other / "kb")
                    git(other, "add", "-A")
                    git(other, "commit", "-qm", "import", at="2023-01-01T00:00:00Z")
                    self.assertEqual(self.date(kb=other / "kb"), "committed 2023-01-01 or earlier")

    def test_ids_that_moved_may_be_older(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        (self.kb / "id-migration-1234.json").write_text("{}", encoding="utf-8")
        self.write([node("b")], [proof("b")], "2022-01-01")
        self.assertEqual(self.date("b"), "committed 2022-01-01 or earlier")

    def test_merges(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        git(self.repo, "checkout", "-q", "-b", "side")
        self.write([node(summary="side"), node("b")], [proof(), proof("b")], "2022-01-01")
        git(self.repo, "checkout", "-q", "main")
        self.write([node(summary="main")], [proof()], "2023-01-01")
        with self.assertRaises(subprocess.CalledProcessError) as stopped:
            git(self.repo, "merge", "-q", "side")
        self.assertEqual(stopped.exception.returncode, 1)  # a conflict
        self.assertTrue((self.repo / ".git" / "MERGE_HEAD").is_file())
        for file in (self.kb / "dumps").glob("*.sql"):
            file.unlink()
        self.write([node(summary="both"), node("b")], [proof(), proof("b")], "2024-01-01")
        self.assertEqual(len(git(self.repo, "log", "-1", "--format=%P").split()), 2)
        self.assertEqual(self.date(), "committed 2024-01-01, first committed 2021-01-01")  # written while solving it
        self.assertEqual(self.date("b"), "committed 2022-01-01")  # not the day it was merged

    def test_a_change_undone_on_a_branch_does_not_touch_the_other(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        git(self.repo, "checkout", "-q", "-b", "side")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.write([node(), node("b")], [proof(), proof("b")], "2022-06-01")
        git(self.repo, "checkout", "-q", "main")
        (self.repo / "other.txt").write_text("x", encoding="utf-8")
        self.commit("2023-01-01")
        self.assertEqual(self.date(), "committed 2021-01-01")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2024-01-01T00:00:00Z")
        self.assertEqual(self.date("b"), "committed 2022-06-01")
        self.assertEqual(self.date(), "committed 2021-01-01")

    def test_the_first_commit_is_the_oldest_on_any_branch(self) -> None:
        git(self.repo, "branch", "side")
        for name, older, newer in (("b", "side", "main"), ("c", "main", "side")):
            with self.subTest(older):
                git(self.repo, "checkout", "-q", "main")
                git(self.repo, "branch", "-f", "side")
                for branch, day in ((older, "2021-02-01"), (newer, "2021-04-01")):
                    git(self.repo, "checkout", "-q", branch)
                    self.write([node(name)], [proof(name)], day)
                git(self.repo, "checkout", "-q", "main")
                git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2021-05-01T12:00:00Z")
                self.write([node(name, summary="two")], [proof(name)], "2022-01-01")
                self.assertEqual(self.date(name), "committed 2022-01-01, first committed 2021-02-01")

    def test_a_merge_with_a_slow_clock_did_not_bring_the_row_first(self) -> None:
        git(self.repo, "checkout", "-qb", "side")
        self.write([node()], [proof()], "2021-02-01")
        git(self.repo, "checkout", "-q", "main")
        self.commit("2021-03-01")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2020-05-01T12:00:00Z")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.assertEqual(self.date(), "committed 2022-01-01, first committed 2021-02-01")

    def test_a_row_in_a_new_file_may_be_older_though_its_evidence_stayed(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        (self.kb / "dumps" / "node.sql").unlink()
        self.commit("2022-01-01")
        self.write([node()], [proof()], "2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01 or earlier, first committed 2021-01-01")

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


class StoredDatesTest(unittest.TestCase):
    """What an answer reads: the lines of the asked rows alone."""

    NOW = datetime(2026, 5, 1, 12, tzinfo=timezone.utc)

    def setUp(self) -> None:
        self.dumps = str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "dumps")
        self.clock = FixedClock(self.NOW)
        self.codec = SqlDumpCodec("sqldump-3", clock=self.clock)
        self.write(node(), node("b"))

    def write(self, *nodes: dict) -> None:
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", list(nodes))
        rows.set_table("edge", [{"src": n["id"], "rel": "calls", "dst": n["id"], "origin": "map", "confidence": "heuristic"} for n in nodes])
        rows.set_table("evidence", [proof(n["label"]) for n in nodes])
        self.codec.write(self.dumps, rows)

    def dates(self, *keys: str, days: int = 0) -> list[tuple[str, str, str]]:
        found = self.codec.record_dates(self.dumps, keys, self.NOW + timedelta(days=days))
        self.assertEqual(list(found), list(keys))
        return [(w.recorded_at[:10], w.first_recorded_at[:10], w.recorded_unknown_reason) for w in found.values()]

    def test_nodes_and_relations_have_their_own(self) -> None:
        self.clock.set(self.NOW + timedelta(days=1))
        self.write(node(summary="two"), node("b"))
        edge = f"edge:{node()['id']}|calls|{node()['id']}"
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

    def test_a_kb_of_the_older_format_says_why(self) -> None:
        old = str(Path(self.dumps).parent / "old")
        codec = SqlDumpCodec()
        codec.write(old, Rows.empty())
        self.assertEqual(codec.record_dates(old, [key()], self.NOW)[key()], RecordDate(recorded_unknown_reason=NO_TIMES))


class ShownTest(GitKBCase):
    def dated_kb(self) -> None:
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        config = self.kb / "kb.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('"sqldump"', '"sqldump-3"'), encoding="utf-8")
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

    def test_a_kb_without_dates_says_so(self) -> None:
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        self.register()
        self.assertIn(f"; in this KB: date unknown ({NO_TIMES})", self.ok("query", "apply_refund"))
        self.assertIn("위키에 날짜 알 수 없음 (이 위키는 아직 날짜를 저장하지 않음)", self.ok("answer", "apply_refund"))

    def test_a_lead_has_its_dates_too(self) -> None:
        self.dated_kb()
        codec = SqlDumpCodec("sqldump-3")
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
        row = {"id": "a", "type": "function"}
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
