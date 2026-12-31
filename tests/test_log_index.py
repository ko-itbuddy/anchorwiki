"""`gye log index`: each line of a day's file becomes one row, and a line of a model never looks like a checked one."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.vcs import git_env  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from scripts import add_source, answer, build, check, init, log, peers, record, update  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.hashes import sha_of  # noqa: E402
from tests.living_codec import read_rows  # noqa: E402

DAY, NEXT = "2026-12-14.md", "2026-12-15.md"
FULL = """# 2026-12-14

## 한 일
- [shop] 환불 기한 계산을 고침 (result: 시험 12개 통과, repo: shop, commit: 1a2b3c4, by: git) ^k3f9

## 결정
- [shop] 환불 기한은 7일로 한다 (decided_by: 운영 담당, why: 5일은 짧다, 는 문의가 많다, rejected: 5일 (배송이 늦으면 모자람), rejected: 10일, by: person) ^d7q2

## 미룬 일
- [library] 연체 알림 문구 다듬기 (due: 2026-12-18, by: person) ^t5m1

## 답 대기
- [shop] 부분 환불도 받나? (whom: 운영 담당, default: 받지 않음, by: person) ^w8c4

## 교훈
- [shop] 공휴일을 빼지 않아 하루 짧았다 -> 공휴일이 든 주로 먼저 시험한다 (when: 날짜 계산을 고칠 때, from: ^k3f9, files: refund.py, by: person) ^l2x6
"""


class LogCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp), "GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache")}))
        self.kb = self.tmp / "work"
        self.run_ok(init, "--pack", "packs/work-log", "--kb", str(self.kb))
        self.run_ok(peers, "name", "--name", "work", "--visibility", "private", "--kb", str(self.kb))
        (self.kb / "log").mkdir()

    def call(self, command, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = command.main(list(args))
        return code, out.getvalue()

    def run_ok(self, command, *args: str) -> str:
        code, out = self.call(command, *args)
        self.assertEqual(code, 0, out)
        return out

    def write(self, text: str, day: str = DAY) -> None:
        (self.kb / "log" / day).write_bytes(text.encode("utf-8"))

    def read(self, day: str = DAY) -> str:
        return (self.kb / "log" / day).read_bytes().decode("utf-8")

    def index(self, expected: int = 0) -> str:
        code, out = self.call(log, "index", "--kb", str(self.kb))
        self.assertEqual(code, expected, out)
        return out

    def rows(self) -> Rows:
        ctx = load_kb_context(str(self.kb), sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def nodes(self) -> dict[str, dict]:
        """By the id of the line, without its day."""
        return {n["id"].rpartition(".")[2]: {**n, **json.loads(n["attrs_json"])} for n in self.rows().table("node") if n["id"].startswith("log.")}

    def files(self) -> dict[str, bytes]:
        return {
            str(p.relative_to(self.kb)): p.read_bytes() for p in sorted(self.kb.rglob("*"))
            if p.is_file() and ".state" not in p.parts and p.name != "dumps.lock"}


class TestTheGrade(LogCase):
    def test_a_line_of_a_model_or_of_nobody_is_never_better_than_heuristic(self) -> None:
        kinds = {
            "한 일": "- [{p}] 고침 ({by}result: 됨) ^aa{n}",
            "결정": "- [{p}] 7일로 한다 ({by}rejected: 5일) ^bb{n}",
            "미룬 일": "- [{p}] 다듬기 ({by}due: 2026-12-20) ^cc{n}",
            "답 대기": "- [{p}] 받나? ({by}whom: 담당) ^dd{n}",
            "교훈": "- [{p}] 짧았다 -> 먼저 시험한다 ({by}from: ^aa{n}) ^ee{n}",
        }
        writers = (("m", "by: agent, "), ("u", ""), ("h", "by: person, "), ("g", "by: git, repo: shop, commit: 1a2b3c4, "))
        self.write("".join(
            f"## {name}\n" + "".join(line.format(p=p, by=by, n=n) + "\n" for n, (p, by) in enumerate(writers))
            for name, line in kinds.items()))
        self.index()
        rows = self.rows()
        grades: dict[str, set[str]] = {}
        for table in ("node", "edge"):
            for row in rows.table(table):
                grades.setdefault(row["id"] if table == "node" else row["src"], set()).add(row["confidence"])
        self.assertEqual(len([k for k in grades if k.startswith("log.")]), 20)
        for key, found in grades.items():
            of_a_person = key == "project.h" or not key.startswith("project.") and key.split(".")[2][-1] == "2"
            self.assertEqual(found, {"tool-checked"} if of_a_person else {"heuristic"}, key)

    def test_an_ending_by_a_model_makes_the_ended_row_unchecked(self) -> None:
        self.write("## 미룬 일\n- [shop] 다듬기 (by: person) ^t1\n- [shop] 옮기기 (by: person) ^t2\n")
        self.write("## 한 일\n- [shop] 다듬음 (ends: ^t1, by: agent) ^a1\n- [shop] 옮김 (ends: ^t2, by: person) ^a2\n", NEXT)
        self.index()
        found = self.nodes()
        self.assertEqual(
            [(found[t]["status"], found[t]["ended_on"], found[t]["confidence"]) for t in ("t1", "t2")],
            [("ended", "2026-12-15", "heuristic"), ("ended", "2026-12-15", "tool-checked")])

    def test_only_a_person_can_lift_a_line_of_an_unknown_model(self) -> None:
        self.write("## 한 일\n- [shop] 고침 (by: agent) ^a1\n")
        self.index()
        ctx = load_kb_context(str(self.kb), sources="skip")
        place, key = str(ctx.dump_dir), "node:log.2026-12-14.a1"
        for by_person, expected in ((False, "heuristic"), (True, "confirmed")):  # which AI wrote it is not known: tests/test_log_checked_by_an_ai.py
            done = add_review_verdict(
                ctx.codec, ctx.clock, place, ctx.pack, faults_of, row_key=key, expected_sha256=sha_of(place, key), verdict="pass", reason="x", by_person=by_person)
            self.assertEqual(done.ok, by_person, done.error)
            self.assertEqual(promote_row(ctx.codec, place, ctx.pack, faults_of, key).ok, by_person)
            self.index()
            self.assertEqual(self.nodes()["a1"]["confidence"], expected)
        self.write("## 한 일\n- [shop] 다르게 고침 (by: agent) ^a1\n")
        self.index()
        self.assertEqual(self.nodes()["a1"]["confidence"], "heuristic")

    def test_a_project_rests_on_a_line_of_a_person_and_stays_there(self) -> None:
        model, person = "- [shop] 하나 (by: agent) ^a1\n", "- [shop] 둘 (by: person) ^a2\n"

        def project() -> tuple[str, int]:
            rows = self.rows()
            proof = [json.loads(e["locator_json"])["line"] for e in rows.table("evidence") if e["row_key"] == "node:project.shop"]
            return rows.get("node", ("project.shop",))["confidence"], *proof

        self.write("## 한 일\n" + model)
        self.index()
        self.assertEqual(project(), ("heuristic", 2))
        self.write("## 한 일\n" + model + person)
        self.index()
        self.assertEqual(project(), ("tool-checked", 3))
        self.write("## 한 일\n" + "- [shop] 먼저 (by: person) ^a0\n" + model + person)
        self.index()
        self.assertEqual(project(), ("tool-checked", 3))  # still the line of ^a2, as it was stored

    def test_a_refuted_line_ends_nothing(self) -> None:
        self.write("## 미룬 일\n- [shop] 다듬기 (by: person) ^t1\n## 한 일\n- [shop] 다듬음 (ends: ^t1, by: agent) ^a1\n")
        self.index()
        ctx = load_kb_context(str(self.kb), sources="skip")
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, faults_of, row_key="node:log.2026-12-14.a1", verdict="refuted", reason="x").ok)
        self.index()
        self.assertEqual((self.nodes()["t1"]["status"], self.nodes()["t1"]["confidence"]), ("open", "tool-checked"))


class TestTheRows(LogCase):
    def test_a_full_day(self) -> None:
        self.write(FULL)
        self.index()
        n = self.nodes()
        self.assertEqual(
            {k: v["type"] for k, v in n.items()}, {"k3f9": "done", "d7q2": "decision", "t5m1": "todo", "w8c4": "waiting", "l2x6": "lesson"})
        self.assertEqual((n["k3f9"]["done_on"], n["k3f9"]["result"], n["k3f9"]["commits"]), ("2026-12-14", "시험 12개 통과", "1a2b3c4"))
        self.assertEqual((n["d7q2"]["state"], n["d7q2"]["decided_by"], n["d7q2"]["why"]), ("valid", "운영 담당", "5일은 짧다, 는 문의가 많다"))
        self.assertEqual((n["t5m1"]["status"], n["t5m1"]["due"], n["w8c4"]["default"]), ("open", "2026-12-18", "받지 않음"))
        self.assertEqual((n["l2x6"]["label"], n["l2x6"]["applies_when"]), ("공휴일이 든 주로 먼저 시험한다", "날짜 계산을 고칠 때"))
        self.assertEqual((n["k3f9"]["summary"], n["t5m1"]["summary"]), ("환불 기한 계산을 고침; 시험 12개 통과; [commit not proven: no folder named shop on this computer]", ""))
        rows = self.rows()
        options = [(o["label"], json.loads(o["attrs_json"])) for o in rows.table("node") if o["type"] == "option"]
        self.assertEqual(options, [("5일", {"rejected_because": "배송이 늦으면 모자람"}), ("10일", {})])
        rels = sorted((e["src"], e["rel"], e["dst"]) for e in rows.table("edge") if e["rel"] != "in_project")
        self.assertEqual(rels, [
            ("log.2026-12-14.l2x6", "learned_from", "log.2026-12-14.k3f9"),
            ("option.2026-12-14.d7q2.1", "option_of", "log.2026-12-14.d7q2"),
            ("option.2026-12-14.d7q2.2", "option_of", "log.2026-12-14.d7q2")])
        lines = {e["row_key"]: json.loads(e["locator_json"])["line"] for e in rows.table("evidence")}
        self.assertEqual(lines["node:log.2026-12-14.t5m1"], 10)

    def test_the_kb_is_sound_and_answers_with_file_and_line(self) -> None:
        self.write(FULL)
        self.index()
        self.run_ok(update, "--kb", str(self.kb))
        self.assertIn("nothing to change", self.index())  # the other steps leave the rows as they are
        failed = {x.split()[1] for x in self.call(check, "--kb", str(self.kb))[1].split("\n") if x.startswith("FAIL")}
        self.assertEqual(failed, set())
        out = self.run_ok(answer, "환불 기한은 며칠", "--kb", str(self.kb))
        self.assertIn("log.2026-12-14.d7q2", out)
        self.assertIn("2026-12-14.md#2026-12-14 > 결정:7", out)
        out = self.run_ok(answer, "--type", "todo", "--where", "status = open", "--kb", str(self.kb))
        self.assertIn("연체 알림 문구 다듬기", out)

    def test_nobody_writes_such_a_row_by_hand(self) -> None:
        self.write(FULL)
        self.index()
        row = {"id": "log.2026-12-14.zz99", "type": "done", "label": "x", "summary": "", "confidence": "heuristic",
               "attrs_json": '{"done_on": "2026-12-14", "line_id": "zz99", "project": "shop"}'}
        proof = {"source": "log", "kind": "log", "locator_json": {"doc_id": DAY, "section": "2026-12-14 > 한 일", "line": 4}}
        for origin in ("agent", "owner", "extract"):
            code, out = self.call(record, "node", "--json", json.dumps({**row, "origin": origin}), "--evidence", json.dumps(proof), "--kb", str(self.kb))
            self.assertEqual(code, 1, out)
        self.assertNotIn("zz99", self.nodes())

    def test_the_same_file_twice_changes_no_byte(self) -> None:
        self.write(FULL)
        self.index()
        before = self.files()
        self.assertIn("nothing to change", self.index())
        self.assertEqual(self.files(), before)

    def test_one_changed_line_changes_one_row(self) -> None:
        self.write(FULL)
        self.index()
        before = self.rows()
        self.write(FULL.replace("## 미룬 일\n", "## 미룬 일\n글을 하나 끼워 넣음\n\n").replace("(due: 2026-12-18", "(due: 2026-12-19"))
        self.index()
        after = self.rows()

        def said(rows: Rows, table: str) -> set[str]:
            return {json.dumps(r, sort_keys=True) for r in rows.table(table)}

        self.assertEqual([json.loads(r)["id"] for r in said(after, "node") - said(before, "node")], ["log.2026-12-14.t5m1"])
        self.assertEqual(said(after, "edge"), said(before, "edge"))
        touched = {json.loads(r)["row_key"] for r in said(after, "evidence") - said(before, "evidence")}
        # Its project has no other line, so what proves the project changes with it.
        self.assertEqual(touched, {"node:log.2026-12-14.t5m1", "edge:log.2026-12-14.t5m1|in_project|project.library", "node:project.library"})

    def test_an_ending_taken_back_opens_the_item_again(self) -> None:
        self.write("## 미룬 일\n- [shop] 다듬기 (by: person) ^t1\n")
        self.write("## 한 일\n- [shop] 다듬음 (ends: ^t1, by: person) ^a1\n", NEXT)
        self.index()
        self.assertEqual(sum(e["row_key"] == "node:log.2026-12-14.t1" for e in self.rows().table("evidence")), 2)
        self.write("## 한 일\n- [shop] 다듬음 (by: person) ^a1\n", NEXT)
        self.index()
        found = self.nodes()["t1"]
        self.assertEqual((found["status"], "ended_on" in found), ("open", False))
        self.assertEqual(sum(e["row_key"] == "node:log.2026-12-14.t1" for e in self.rows().table("evidence")), 1)
        self.assertFalse([e for e in self.rows().table("edge") if e["rel"] == "follows"])

    def test_a_new_decision_replaces_the_old_one(self) -> None:
        self.write("## 결정\n- [shop] 5일로 한다 (by: person) ^d1\n- [shop] 7일로 한다 (replaces: ^d1, on: 2026-12-13, by: person) ^d2\n")
        self.index()
        ties = {(e["src"], e["rel"], e["dst"]) for e in self.rows().table("edge")}
        self.assertIn(("log.2026-12-14.d2", "replaces", "log.2026-12-14.d1"), ties)
        self.assertEqual((self.nodes()["d2"]["decided_on"], self.nodes()["d1"]["decided_by"]), ("2026-12-13", "not recorded"))

    def test_a_value_may_hold_commas_and_parentheses(self) -> None:
        self.write("## 한 일\n- [shop] 고침 (급함) (result: 됨, 둘 다 (느림, by: agent 라고 적힘), link: https://example.com/a) (by: person) ^a1\n")
        self.index()
        found = self.nodes()["a1"]
        self.assertEqual((found["label"], found["result"], found["link"], found["by"]),
                         ("고침 (급함)", "됨, 둘 다 (느림, by: agent 라고 적힘)", "https://example.com/a", "person"))

    def test_a_line_that_is_gone_keeps_its_row_and_is_named(self) -> None:
        self.write(FULL)
        self.index()
        self.write(FULL.replace(next(x for x in FULL.split("\n") if "^w8c4" in x) + "\n", ""))
        out = self.index()
        self.assertIn("w8c4", self.nodes())
        self.assertIn("delete.py node:log.2026-12-14.w8c4 --reason", out)

    def test_index_and_learn_keep_store_fresh(self) -> None:
        self.write(FULL)
        self.index()
        code, checked = self.call(check, "--kb", str(self.kb))
        self.assertEqual(code, 0, checked)
        self.assertIn("ok C4_store_fresh", checked)
        code, out = self.call(log, "learn", "캐시가 늦게 갱신됐다", "색인 직후 저장소를 맞춘다", "--project", "shop", "--when", "색인할 때", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        code, checked = self.call(check, "--kb", str(self.kb))
        self.assertEqual(code, 0, checked)
        self.assertIn("ok C4_store_fresh", checked)

    def test_lesson_summary_does_not_repeat_when_already_in_text(self) -> None:
        self.write("## 교훈\n- [shop] 설정이 낡았다 -> 배포 전 설정을 확인한다 (when: 배포 전 설정을 확인한다, by: person) ^l9x1\n")
        self.index()
        self.assertEqual(self.nodes()["l9x1"]["summary"], "설정이 낡았다 -> 배포 전 설정을 확인한다")

    def test_store_rebuild_failure_is_reported_with_nonzero_exit(self) -> None:
        from gungye_wiki.application.build_uc import BuildResult

        self.write(FULL)
        with mock.patch.object(log, "build_kb", return_value=BuildResult(ok=False, errors=["diverged"])):
            code, out = self.call(log, "index", "--kb", str(self.kb))
        self.assertEqual(code, 1, out)
        self.assertIn("derived store (kb.db) could not be rebuilt", out)
        self.assertIn("build.py", out)
        self.assertIn("k3f9", self.nodes())

    def test_confirm_and_share_stop_when_initial_store_rebuild_fails(self) -> None:
        from gungye_wiki.application.build_uc import BuildResult

        self.write("## 교훈\n- [shop] 캐시가 늦다 -> 바로 맞춘다 (by: person) ^l1x1\n")
        other = self.tmp / "other"
        self.run_ok(init, "--pack", "packs/work-log", "--kb", str(other))
        self.run_ok(peers, "name", "--name", "other", "--visibility", "private", "--kb", str(other))
        with mock.patch.object(log, "build_kb", return_value=BuildResult(ok=False, errors=["diverged"])), \
                mock.patch.object(log, "_a_person_there", return_value=True):
            code, out = self.call(log, "confirm", "^l1x1", "--kb", str(self.kb))
        self.assertEqual(code, 1, out)
        self.assertIn("derived store (kb.db) could not be rebuilt", out)
        self.write("## 교훈\n- [shop] 캐시가 늦다 -> 바로 맞춘다 (by: person) ^l1x1\n- [shop] 다시 확인 -> 로그를 본다 (by: person) ^l2x2\n")
        with mock.patch.object(log, "build_kb", return_value=BuildResult(ok=False, errors=["diverged"])), \
                mock.patch("gungye_wiki.application.log_add_uc.add_lines") as added:
            code, out = self.call(log, "share", "^l1x1", "--to", str(other), "--kb", str(self.kb))
        self.assertEqual(code, 1, out)
        self.assertIn("derived store (kb.db) could not be rebuilt", out)
        added.assert_not_called()


class TestIds(LogCase):
    def test_a_line_without_an_id_gets_one_in_the_file(self) -> None:
        text = "\ufeff## 한 일\r\n- [shop] 고침 (by: person)  \r\n- [shop] 또 고침 ^a1\r\n- [shop] 긴 줄은\r\n  이어서 적음 (by: person)\r\n"
        self.write(text)
        out = self.index()
        found = {v["label"]: k for k, v in self.nodes().items()}
        first, long = found["고침"], found["긴 줄은 이어서 적음"]
        self.assertRegex(first, r"^[a-z0-9]{4}$")
        self.assertEqual(
            self.read(), text.replace("(by: person)  \r\n", f"(by: person) ^{first}  \r\n").replace("적음 (by: person)\r\n", f"적음 (by: person) ^{long}\r\n"))
        self.assertIn(f"{DAY}:2: ^{first}", out)
        before = self.files()
        self.index()
        self.assertEqual(self.files(), before)

    @unittest.skipIf(os.name == "nt", "Windows has no such modes")
    def test_the_file_stays_as_private_as_it_was(self) -> None:
        self.write("## 한 일\n- [shop] 고침\n")
        (self.kb / "log" / DAY).chmod(0o600)
        self.index()
        self.assertEqual((self.kb / "log" / DAY).stat().st_mode & 0o777, 0o600)

    def test_a_file_that_changes_meanwhile_is_not_overwritten(self) -> None:
        self.write("## 한 일\n- [shop] 고침\n")
        later = "## 한 일\n- [shop] 고침\n- [shop] 방금 더 적음\n"

        def slow() -> str:
            self.write(later)
            return "zz99"

        with mock.patch.object(log, "new_line_id", slow):
            out = self.index(1)
        self.assertEqual(self.read(), later)
        self.assertIn("changed", out)
        self.assertEqual(self.nodes(), {})

    def test_the_same_id_twice(self) -> None:
        self.write("## 한 일\n- [shop] 고침 ^a1\n- [shop] 고침 ^a1\n")
        self.write("## 한 일\n- [shop] 다른 일 ^a1\n", NEXT)
        out = self.index(5)
        self.assertIn(f"{DAY}:3: ", out)
        self.assertIn(f"{NEXT}:2: ", out)
        self.assertEqual([n["label"] for n in self.nodes().values()], ["고침"])

    def test_existing_unnumbered_log_stops_before_writing_ids_until_confirmed(self) -> None:
        self.write("## 한 일\n- [shop] 첫 번째 일\n- [shop] 두 번째 일\n- [shop] 세 번째 일\n", DAY)
        self.write("## 한 일\n- [shop] 네 번째 일\n- [shop] 다섯 번째 일\n", NEXT)
        before = self.files()
        code, out = self.call(log, "index", "--kb", str(self.kb))
        self.assertEqual(code, 4, out)
        self.assertIn("5 line(s) across 2 file(s)", out)
        self.assertIn("--write-ids", out)
        self.assertEqual(self.files(), before)
        code, out = self.call(log, "index", "--write-ids", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.nodes()), 5)
        self.assertNotIn("세 번째 일\n", self.read(DAY))

    def test_small_unnumbered_addition_in_one_file_indexes_without_flag(self) -> None:
        self.write("## 한 일\n- [shop] 첫 번째 일\n- [shop] 두 번째 일\n", DAY)
        code, out = self.call(log, "index", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.nodes()), 2)


class TestWrongLines(LogCase):
    GOOD = "- [shop] 고침 (by: person) ^ok1"

    def test_each_is_named_by_number_and_the_others_go_in(self) -> None:
        wrong = {
            "한 일": [
                "- 프로젝트가 없음", "- [ ] 할 일 칸", "- [shop]", "- [shop] 고침 (result: a, result: b)", "- [shop] 고침 (reslt: 됨)",
                "- [shop] 고침 (on: 2026-02-30)", "- [shop] 고침 (on: 12/14)", "- [shop] 고침 (by: robot)", "- [shop] 고침 (by: git)",
                "- [shop] 고침 (due: 2026-12-18)", "- [shop] 고침 (ends: ^nope)", "- [shop] 고침 (ends: ^ok1)", "- [shop] 고침 (from: k3f9)", "- [shop] 고침 (ends: ^tt1, on: 2026-12-13)",
                "- [shop] 고침 ^ABC", "- [shop] 고침 (result: 됨", "- [shop] 고침 (result: 됨) 그리고", "- [shop] 고침 (result: )",
                "[shop] 줄표가 없음",
            ],
            "교훈": ["- [shop] 한쪽만 있음", "- [shop] 짧았다 -> ", "- [shop] 가 -> 나 -> 다"],
            "결정": ["- [shop] 언제? (state: open)", "- [shop] 7일 (state: maybe)", "- [shop] 7일 (replaces: ^dd2) ^dd1"],
            "그냥 글": ["- [shop] 자리가 틀림 ^xy12"],
        }
        lines, bad = ["## 한 일", self.GOOD], []
        for name, items in wrong.items():
            lines.append(f"## {name}")
            for item in items:
                lines += [item, ""]
                bad.append((len(lines) - 1, item))
        lines += ["## 결정", "- [shop] 나중 결정 (by: person) ^dd2", "", "## 미룬 일", "- [shop] 다듬기 ^tt1", "", "## 메모", "- 아무 글", "- [link](x.md) 참고", "- [x] 다 산 것", "- [ ] 살 것", "```", "- [shop] 본보기", "```"]
        self.write("\n".join(lines) + "\n")
        out = self.index(5)
        self.assertEqual(set(self.nodes()), {"ok1", "dd2", "tt1"}, out)
        for number, item in bad:
            self.assertIn(f"{DAY}:{number}: ", out, item)
        self.assertEqual(out.count(f"{DAY}:"), len(bad), out)
        self.assertEqual(self.read(), "\n".join(lines) + "\n")  # nothing was written into a wrong line

    def test_no_line_is_left_out_without_a_word(self) -> None:
        for text, number in (
            ("## 오늘 한 일\n- [shop] 고침\n", 2), ("- [shop] 고침\n", 1), (f"# {DAY[:10]}\n\n- [shop] 고침\n", 3),
            ("## 한 일\n오전에 한 일:\n  - [shop] 고침\n", 3), ("## 메모\n오전:\n\t- [shop] 고침\n", 3), ("## 메모\n- 오전\n  - [shop] 고침\n", 3),
        ):
            with self.subTest(text=text):
                self.write(text)
                self.assertIn(f"{DAY}:{number}: ", self.index(5))
                self.assertIn("1 line(s) are not in this answer yet", self.call(log, "ask", "--type", "done", "--kb", str(self.kb))[1])
                self.assertEqual(self.read(), text)

    def test_two_spellings_of_a_project_are_told(self) -> None:
        self.write("## 한 일\n- [Shop] 하나 ^a1\n- [shop] 둘 ^a2\n- [library] 셋 ^a3\n")
        self.assertIn("note projects Shop, shop: ", self.index())

    def test_a_log_lies_in_its_own_knowledge_base(self) -> None:
        other = self.kb.parent / "notes"
        other.mkdir()
        (other / DAY).write_text("## 한 일\n- [shop] 고침\n", encoding="utf-8")
        self.assertEqual(self.call(add_source, "diary", str(other), "--kind", "log", "--kb", str(self.kb))[0], 0)
        self.assertIn("of its own knowledge base", self.index(1))
        self.assertEqual((other / DAY).read_text(encoding="utf-8"), "## 한 일\n- [shop] 고침\n")

    def test_a_line_that_leans_on_a_wrong_one_is_wrong_too(self) -> None:
        self.write("## 한 일\n- [shop] 하나 (reslt: x) ^a1\n- [shop] 둘 (from: ^a1) ^a2\n- [shop] 셋 (from: ^a2) ^a3\n- [shop] 넷 ^a4\n")
        out = self.index(5)
        self.assertEqual(set(self.nodes()), {"a4"})
        for number in (2, 3, 4):
            self.assertIn(f"{DAY}:{number}: ", out)

    def test_a_token_is_left_out_and_shown_nowhere(self) -> None:
        value = "ghp_" + "Zk3" * 12
        self.write(f"## 한 일\n{self.GOOD}\n- [shop] 열쇠 {value} 를 씀 (by: person) ^s1\n- [shop] 새 줄 {value}\n\n메모 {value}\n\n## 메모\n그냥 {value}\n  - [shop] 아래 {value}\n\n- [shop] 자리 {value}\n")
        text = self.read()
        out = self.index(5)
        for number in (3, 4, 6, 9, 12):
            self.assertIn(f"{DAY}:{number}: ", out)
        self.assertIn("still stands in the file", out)
        self.assertNotIn(value, out)
        self.assertEqual(self.read(), text)
        for name, content in self.files().items():
            if not name.startswith("log"):
                self.assertNotIn(value.encode(), content, name)
        self.assertEqual(set(self.nodes()), {"ok1"})

    def test_an_answer_does_not_show_it_as_the_new_text_either(self) -> None:
        self.write(f"## 한 일\n{self.GOOD}\n")
        self.index()
        self.run_ok(build, "--kb", str(self.kb))
        value = "ghp_" + "Zk3" * 12
        self.write(f"## 한 일\n- [shop] 고침 {value} (by: person) ^ok1\n")
        self.index(5)
        for options in ((), ("--format", "json")):
            out = self.call(answer, "고침", *options, "--kb", str(self.kb))[1]
            self.assertIn("ok1", out)
            self.assertNotIn(value, out)

    def test_what_is_no_day_is_named_and_left_alone(self) -> None:
        self.write(f"## 한 일\n{self.GOOD}\n")
        self.write(f"## 한 일\n{self.GOOD}\n", "notes.md")
        self.write(f"## 한 일\n{self.GOOD}\n", "2026-02-30.md")
        out = self.index()
        self.assertIn("notes.md", out)
        self.assertIn("2026-02-30.md", out)
        (self.kb / "log" / NEXT).write_bytes(b"## \xff\xfe\n")
        self.assertIn(NEXT, self.index(5))
        self.assertEqual(set(self.nodes()), {"ok1"})


class TestStopping(LogCase):
    def test_a_conflict_stops_all_and_destroys_nothing(self) -> None:
        self.write(FULL)
        self.index()
        self.write(FULL + "\n<<<<<<< HEAD\n- [shop] 하나\n=======\n- [shop] 둘\n>>>>>>> other\n")
        before = self.files()
        self.assertIn("conflict", self.index(1))
        self.assertEqual(self.files(), before)
        self.write(FULL)
        dump = self.kb / "dumps" / "node.sql"
        dump.write_bytes(b"<<<<<<< HEAD\n" + dump.read_bytes())
        before = self.files()
        self.assertIn("conflict", self.index(1))
        self.assertEqual(self.files(), before)

    def test_a_kb_that_is_not_private_gets_nothing(self) -> None:
        kb = self.tmp / "team"
        self.run_ok(init, "--pack", "packs/work-log", "--kb", str(kb))
        (kb / "log").mkdir()
        (kb / "log" / DAY).write_text(FULL, encoding="utf-8")
        code, out = self.call(log, "index", "--kb", str(kb))
        self.assertEqual(code, 1)
        self.assertIn("private", out)
        self.assertEqual(read_rows(load_kb_context(str(kb), sources="skip").codec, str(kb / "dumps")).table("node"), [])

    def test_no_log_or_another_pack(self) -> None:
        self.assertIn("no day", self.index(1))
        kb = self.tmp / "code"
        self.run_ok(init, "--pack", "packs/code-repo", "--kb", str(kb))
        self.run_ok(peers, "name", "--name", "code", "--visibility", "private", "--kb", str(kb))
        code, out = self.call(log, "index", "--kb", str(kb))
        self.assertEqual(code, 1)
        self.assertIn("work-log", out)

    def test_it_needs_no_other_program(self) -> None:
        self.write(FULL)
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a program was started")), \
                mock.patch("socket.socket", side_effect=AssertionError("the network was used")), \
                mock.patch.object(git_env, "on_path", lambda name: None):
            self.index()

    def test_where_there_is_git_it_is_only_asked_about_the_folder_of_the_kb(self) -> None:
        self.write(FULL)
        seen, real = [], subprocess.Popen.__init__

        def counted(process, args, *rest, **how):
            seen.append(next(str(a) for a in args[1:] if str(a) == "--exec-path" or not str(a).startswith("-") and "=" not in str(a)))
            return real(process, args, *rest, **how)

        with mock.patch.object(subprocess.Popen, "__init__", counted), mock.patch("socket.socket", side_effect=AssertionError("the network was used")):
            self.index()
        self.assertLessEqual(set(seen), {"config", "rev-parse", "--exec-path"})  # the last asks where git itself is installed


if __name__ == "__main__":
    unittest.main()
