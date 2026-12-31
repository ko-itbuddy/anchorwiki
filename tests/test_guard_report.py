"""The report-only rule about knowledge-base agents, and its replay over invented records."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "agent-src" / "hooks" / "guard.py"
GAP = "gap.web/src/kites.ts::loadAny#http:0a1b2c3d"
NO_GAP = "told to read code without a gap id"
NO_ROW = "reviewer started without a row to review"


def claude(role: str, prompt: str) -> dict:
    return {"tool_name": "Agent", "tool_input": {"subagent_type": role, "description": "x", "prompt": prompt}}


# (label, hook input, expected verdicts); None = the rule does not look at this call at all
CASES: list[tuple[str, dict, list[str] | None]] = [
    ("writer reads code freely", claude("kb-writer", "Read the source files of web and find the links."), [NO_GAP]),
    ("writer reads code freely, Korean", claude("kb-writer", "web 저장소 코드를 읽고 연결을 찾아 줘"), [NO_GAP]),
    ("reader told to browse", claude("kb-reader", "Browse the repository and tell me what calls what."), [NO_GAP]),
    ("writer with gaps", claude("kb-writer", f"Fill these rows. Read the code at each row.\n{GAP}"), [""]),
    (
        "gap id with a space and a second hash",
        claude("kb-writer", "Read the code at gap.api/src/My Store.java::Service.run#call:1a2b3c4d~5e6f7a8b only."),
        [""],
    ),
    ("gap id cut short", claude("kb-writer", "Read the code at gap.api/src/Store.java#call:1a2b3c."), [NO_GAP]),
    (
        "reviewer with row keys",
        claude("kb-reviewer", "Review edge:fn.api/src/A.java::A.run|calls|fn.api/src/B.java::B.save and node:bind.web/API."),
        [""],
    ),
    ("reviewer with a bare word", claude("kb-reviewer", "Review the edge: is the node: right?"), ["reviewer started without a row to review"]),
    ("writer without code", claude("kb-writer", "Record this paragraph of the policy document."), [""]),
    ("reader asks the KB", claude("kb-reader", 'Run scripts/query.py --kb kb "late fee".'), [""]),
    ("told not to read code", claude("kb-reader", "Use query.py only. Do not read the source files."), [""]),
    ("told not to, Korean", claude("kb-reader", "질문에만 답해. 코드를 읽지 마."), [""]),
    ("a word that looks like a gap id", claude("kb-writer", "Read the code for gap.web/x#http:zz."), [NO_GAP]),
    ("reviewer with a row", claude("kb-reviewer", '{"row_key": "edge:a|requests|b"} Read the source it cites.'), [""]),
    ("reviewer without a row", claude("kb-reviewer", "Check whether the map is right."), [NO_ROW]),
    ("other agent does KB work", claude("general-purpose", "지도 빈 곳을 채워. 소스를 읽어서 찾아."), [NO_GAP]),
    ("ordinary development", claude("general-purpose", "Read the code of the parser and fix the bug."), None),
    ("plain tool", {"tool_name": "Read", "tool_input": {"file_path": "README.md"}}, None),
    (
        "codex",
        {"tool_name": "spawn_agent", "tool_input": {"agent_type": "kb-writer", "message": "Search the codebase."}},
        [NO_GAP],
    ),
    (
        "gemini",
        {"tool_name": "invoke_agent", "tool_input": {"agent_name": "kb-writer", "prompt": "Search the codebase."}},
        [NO_GAP],
    ),
    (
        "agy starts two",
        {
            "toolCall": {
                "name": "invoke_subagent",
                "args": {
                    "Subagents": [
                        {"TypeName": "kb-writer", "Prompt": "Scan the sources."},
                        {"TypeName": "kb-writer", "Prompt": f"Read the code at {GAP}"},
                    ]
                },
            }
        },
        [NO_GAP, ""],
    ),
    (
        "separate space",
        {
            "tool_name": "Bash",
            "tool_input": {
                "command": 'uv run scripts/collab.py open-space --name a --role kb-writer --task "Read the source files"'
            },
        },
        [NO_GAP],
    ),
]


class TestGuardReport(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _guard(self, *args: str, raw: str = "") -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "GUNGYE_WIKI_CACHE_DIR": str(self.folder / "cache")}
        return subprocess.run(
            [sys.executable, str(GUARD), *args], input=raw, capture_output=True, text=True, encoding="utf-8", env=env
        )

    def _reported(self) -> list[dict]:
        path = self.folder / "cache" / "guard-report.jsonl"
        if not path.exists():
            return []
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        path.unlink()
        return lines

    def test_every_case_is_allowed_and_only_reported(self) -> None:
        for label, call, expected in CASES:
            agent = "agy" if "toolCall" in call else "claude"
            with self.subTest(label=label):
                done = self._guard("--agent", agent, raw=json.dumps(call))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout, '{"decision":"allow"}\n' if agent == "agy" else "")
                lines = self._reported()
                self.assertEqual([line["would_block"] for line in lines], expected or [])
                for line in lines:
                    self.assertEqual(set(line), {"at", "cli", "role", "would_block"})  # no prompt text

    def test_a_report_that_cannot_be_written_changes_nothing(self) -> None:
        (self.folder / "cache").write_text("a file, not a folder", encoding="utf-8")
        done = self._guard("--agent", "claude", raw=json.dumps(CASES[0][1]))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_real_blocks_still_block(self) -> None:
        call = {"tool_name": "Write", "tool_input": {"file_path": "kb/dumps/node.sql", "content": "x"}}
        self.assertEqual(self._guard("--agent", "claude", raw=json.dumps(call)).returncode, 2)

    def test_replay_counts_hits_and_prints_no_prompt(self) -> None:
        record = self.folder / "record.jsonl"
        lines = [json.dumps(call, ensure_ascii=False) for _, call, _ in CASES]
        block = {"type": "tool_use", "name": "Agent", "input": CASES[0][1]["tool_input"]}
        lines.append(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}, block]}}))
        lines.append(json.dumps({"type": "user", "message": {"content": "Read the source files. kb-writer"}}))
        lines.append("{broken")
        record.write_text("\n".join(lines) + "\n", encoding="utf-8")
        done = self._guard("--replay", str(record))
        verdicts = [v for _, _, expected in CASES for v in expected or []] + [NO_GAP]
        self.assertEqual(done.returncode, 0, done.stderr)
        out = done.stdout.splitlines()
        self.assertEqual(
            out[-1],
            f"knowledge-base agents started {len(verdicts)}, would block {sum(map(bool, verdicts))}, unreadable lines 1",
        )
        self.assertEqual(out[0], f"line 1: would block kb-writer: {NO_GAP}")
        self.assertIn(f"line {len(CASES) + 1}: would block kb-writer: {NO_GAP}", out)
        for words in ("find the links", "연결을", "codebase", GAP):
            self.assertNotIn(words, done.stdout + done.stderr)
        self.assertEqual(self._reported(), [])  # a replay is not a live report

    def test_replay_of_nothing_is_not_a_pass(self) -> None:
        empty = self.folder / "empty.jsonl"
        empty.write_text(json.dumps(next(call for label, call, _ in CASES if label == "plain tool")) + "\n", encoding="utf-8")
        self.assertEqual(self._guard("--replay", str(empty)).returncode, 1)
        self.assertEqual(self._guard("--replay", str(self.folder / "missing")).returncode, 2)
        self.assertEqual(self._guard("--replay").returncode, 2)


if __name__ == "__main__":
    unittest.main()
