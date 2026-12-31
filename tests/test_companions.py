"""`gye doctor` names the programs that work beside Gungye Wiki: one line for each that is there, and none is a fault."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters import companions  # noqa: E402
from gungye_wiki.domain.versions_fit import FITS, NOTE  # noqa: E402

ALL = {name: f"/tools/{name}" for name in ("skillshare", "claude", "ollama")}


class CompanionsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.said: dict[str, str] = {"/tools/skillshare": "[]", "/tools/claude": "[]"}
        self.started: list[tuple[list[str], dict[str, str]]] = []
        self.enterContext(mock.patch.object(companions.subprocess, "run", self.run_program))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("GUNGYE_WIKI_READER_BACKEND", None)

    def run_program(self, command: list[str], **how: object) -> subprocess.CompletedProcess[str]:
        self.started.append((command, dict(how["env"])))
        out = self.said.get(command[0])
        return subprocess.CompletedProcess(command, 1 if out is None else 0, out or "", "")

    def seen(self, found: dict[str, str] = ALL) -> dict[str, tuple[str, str]]:
        return {one.about: (one.state, one.said) for one in companions.companions(ROOT, found.get)}

    def test_a_program_that_is_missing_has_no_line(self) -> None:
        self.assertEqual((self.seen({}), self.started), ({}, []))
        self.assertEqual(list(self.seen()), ["skillshare", "ollama"])  # claude is there, the plugin of JAO is not

    def test_skillshare_counts_only_the_skills_of_this_program(self) -> None:
        self.assertIn("none of the skills of Gungye Wiki", self.seen()["skillshare"][1])
        self.said["/tools/skillshare"] = json.dumps([
            {"name": "ask", "source": "github.com/ko-itbuddy/gungye-wiki/skills/ask"},
            {"name": "map", "source": str(ROOT / "skills" / "map")},
            {"name": "other", "source": "github.com/someone/skills/other"}, {"name": "own"},
        ])
        self.assertEqual(self.seen()["skillshare"], (FITS, "installed; 2 skills of Gungye Wiki come through it"))

    def test_jao_is_found_by_the_list_of_claude_code(self) -> None:
        plugin = {"id": "jao-orchestrator@jao", "version": "0.13.0", "enabled": True}
        self.said["/tools/claude"] = json.dumps([{"id": "another@x", "enabled": True}, plugin])
        state, said = self.seen()["jao"]
        self.assertEqual(state, FITS)
        self.assertIn("jao-orchestrator 0.13.0 is on in Claude Code", said)
        self.said["/tools/claude"] = json.dumps([{**plugin, "enabled": False}])
        self.assertIn("switched off", self.seen()["jao"][1])

    def test_ollama_is_connected_when_the_passage_reader_is_set_to_it(self) -> None:
        self.assertIn("not connected", self.seen()["ollama"][1])
        os.environ["GUNGYE_WIKI_READER_BACKEND"] = "ollama"
        self.assertIn("the passage reader uses it", self.seen()["ollama"][1])

    def test_what_a_program_does_not_tell_is_a_note_and_no_fault(self) -> None:
        self.said = {"/tools/skillshare": "config not found"}
        found = self.seen()
        for about in ("skillshare", "jao"):
            self.assertEqual(found[about][0], NOTE)
            self.assertIn("not known", found[about][1])

    def test_no_program_is_asked_in_a_way_that_reaches_a_server(self) -> None:
        self.seen()
        self.assertEqual([command[1:3] for command, _ in self.started], [["list", "-g"], ["plugin", "list"]])
        for _, env in self.started:
            self.assertEqual((env["SKILLSHARE_AUTO_UPDATE_CHECK"], env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"]), ("0", "1"))


if __name__ == "__main__":
    unittest.main()
