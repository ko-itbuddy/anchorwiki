"""Workflow approval is step-specific, and only a tool check completes a step."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.domain.workflow_steps import Check, Step  # noqa: E402
from scripts import log  # noqa: E402
from tests.test_log_index import LogCase  # noqa: E402


class WorkflowTest(unittest.TestCase):
    def test_waiting_is_step_scoped(self) -> None:
        first = Step("first", "Merge", irreversible=True).wait("owner", "merge", "inspect the commit", "a")
        second = Step("second", "Release", irreversible=True).wait("owner", "release", "inspect the tag", "b")
        evidence = Check(1, "a" * 40, "pass", first.how_to_verify)
        with self.assertRaisesRegex(ValueError, "approval"):
            second.complete(evidence, first.approval)
        self.assertEqual(first.complete(evidence, "a").state, "done")
        self.assertLessEqual(len(second.prompt().splitlines()), 10)

    def test_zero_checks_cannot_complete_and_skip_needs_reason(self) -> None:
        step = Step("step", "Check", rollback="earlier")
        with self.assertRaisesRegex(ValueError, "check"):
            step.complete(Check(0, "abc", "pass"))
        with self.assertRaisesRegex(ValueError, "reason"):
            step.skip("")
        self.assertEqual(step.skip("scope changed").rollback, "earlier")


class WorkflowCliTest(LogCase):
    def test_completion_requires_matching_report(self) -> None:
        kb = ("--kb", str(self.kb))
        self.run_ok(log, "workflow", "add", "release", "Release", *kb)
        complete = ("workflow", "complete", "release", "--commit", "HEAD", *kb)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        report = self.tmp / "verify.json"
        valid = {"step": "release", "commit": sha, "checked_count": 2, "verdict": "pass"}
        for overrides in (None, {"step": "other"}, {"commit": sha[:12]}, {"commit": "0" * len(sha)},
                          {"verdict": "fail"}, {"checked_count": 0}, {"checked_count": True}):
            with self.subTest(overrides=overrides):
                evidence: tuple[str, ...] = ()
                if overrides is not None:
                    report.write_text(json.dumps({**valid, **overrides}), encoding="utf-8")
                    evidence = ("--verify-report", str(report))
                code, out = self.call(log, *complete, *evidence)
                self.assertEqual(code, 1, out)
        report.write_text(json.dumps(valid), encoding="utf-8")
        done = self.run_ok(log, *complete, "--verify-report", str(report))
        self.assertIn(f"Checked: 2, {sha}, pass", done)

    def test_waiting_requires_evidence_of_the_recorded_verification(self) -> None:
        kb = ("--kb", str(self.kb))
        self.run_ok(log, "workflow", "add", "release", "Release", "--irreversible", *kb)
        waiting = self.run_ok(log, "workflow", "wait", "release", "--whom", "owner", "--what", "approve",
                              "--how-to-verify", "false", *kb)
        token = waiting.split("Step approval token: ")[1].splitlines()[0]
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        report = self.tmp / "verify.json"
        report.write_text(json.dumps({"step": "release", "commit": sha, "checked_count": 1, "verdict": "pass"}), encoding="utf-8")
        with mock.patch.object(log, "_agrees", return_value=True):
            complete = ("workflow", "complete", "release", "--commit", "HEAD", "--approval", token)
            code, out = self.call(log, *complete, *kb)
            self.assertEqual(code, 1, out)
            code, out = self.call(log, *complete, "--verify-report", str(report), *kb)
            self.assertEqual(code, 1, out)
            self.assertIn("how_to_verify", out)
            report.write_text(json.dumps({"step": "release", "commit": sha, "checked_count": 1,
                                          "verdict": "pass", "how_to_verify": "false"}), encoding="utf-8")
            code, out = self.call(log, *complete, "--verify-report", str(report), *kb)
            self.assertEqual(code, 1, out)
            self.assertIn("cannot pass", out)
            self.run_ok(log, "workflow", "wait", "release", "--whom", "owner", "--what", "approve",
                        "--how-to-verify", "Inspect release checks", *kb)
            waiting = self.run_ok(log, "workflow", "show", "release", *kb)
            token = waiting.split("Step approval token: ")[1].splitlines()[0]
            report.write_text(json.dumps({"step": "release", "commit": sha, "checked_count": 1, "verdict": "pass",
                                          "how_to_verify": "Inspect release checks"}), encoding="utf-8")
            done = self.run_ok(log, "workflow", "complete", "release", "--commit", sha, "--approval", token,
                               "--verify-report", str(report), *kb)
            self.assertIn("State: done", done)

    def test_step_relations_and_waiting_survive_reopening(self) -> None:
        self.write("## 교훈\n- [shop] A check was missed -> Read the review first ^abc1\n")
        self.index()
        lesson = next(row["id"] for row in self.rows().table("node") if row["type"] == "lesson")
        kb = ("--kb", str(self.kb))
        self.run_ok(log, "workflow", "add", "first", "Prepare", *kb)
        self.run_ok(log, "workflow", "add", "review", "Review", "--irreversible", "--after", "first",
                    "--rollback", "first", "--skill", "review-steps", "Check change evidence", "--lesson", lesson, *kb)
        self.run_ok(log, "workflow", "wait", "review", "--whom", "owner", "--what", "approve review",
                    "--how-to-verify", "inspect the commit", *kb)
        prompt = self.run_ok(log, "workflow", "show", "review", *kb)
        self.assertIn("owner", prompt)
        self.assertNotIn("Check change evidence", prompt)
        self.assertLessEqual(len(prompt.splitlines()), 10)
        links = {(edge["src"], edge["rel"], edge["dst"]) for edge in self.rows().table("edge")}
        self.assertIn(("workflow.first", "next_step", "workflow.review"), links)
        self.assertIn(("workflow.review", "uses_skill", "skill.review-steps"), links)
        self.assertIn((lesson, "in_skill", "skill.review-steps"), links)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        report = self.tmp / "verify.json"
        report.write_text(json.dumps({"step": "review", "commit": sha, "checked_count": 1, "verdict": "pass",
                                      "how_to_verify": "inspect the commit"}), encoding="utf-8")
        with mock.patch.object(log, "_agrees", return_value=True):
            code, out = self.call(log, "workflow", "complete", "review", "--commit", "HEAD",
                                  "--verify-report", str(report), "--approval", "wrong", *kb)
        self.assertEqual(code, 1, out)
        self.assertIn("approval", out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(prompt, self.run_ok(log, "workflow", "show", "review", *kb))
        self.assertIn("scope changed", self.run_ok(log, "workflow", "skip", "review", "scope changed", *kb))
