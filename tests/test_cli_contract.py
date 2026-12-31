"""CLI JSON and confirmation contracts."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.cli_prompt import answer_line
from gungye_wiki.domain.answer_schema import AnswerPacket, CitedFact, EvidencePin
from gungye_wiki.domain.answer_set import render_topic, topic_bundle
from gungye_wiki.domain.cli_contract import CommandIO, option_present
from scripts import gye
from tests.test_fresh_read import GitKBCase


class CLIContractTest(unittest.TestCase):
    def test_oversized_topic_can_select_its_last_decision(self) -> None:
        citation = EvidencePin("guide", "doc", "guide.md:4", "version", excerpt="Use return labels", drift_status="unchecked")
        facts = tuple(
            CitedFact(str(i), "decision", f"Decision {i}", "For returns", "confirmed",
                      evidence=(citation,), decision={"state": "valid"})
            for i in range(1, 14)
        )
        packet = AnswerPacket("returns", "wiki", "", "", "offline", (), facts, ({"src": "13", "rel": "replaces", "dst": "1"},))
        summary = topic_bundle(packet)
        self.assertTrue(summary["summary"])
        self.assertEqual(summary["details_left_out"], 13)
        self.assertEqual(summary["items"][-1]["number"], 13)
        selected = topic_bundle(packet, 13)
        self.assertEqual(selected["items"][0]["decision"], {"state": "valid"})
        self.assertEqual(selected["relations"][0]["rel"], "replaces")
        self.assertIn("Use return labels", render_topic(selected))
        self.assertIn("unchecked", render_topic(selected))
        with self.assertRaises(ValueError):
            topic_bundle(packet, 14)

    def test_interactive_requires_both_terminals_and_no_machine_flags(self) -> None:
        self.assertTrue(CommandIO(True, True).interactive)
        self.assertFalse(CommandIO(True, False).interactive)
        self.assertFalse(CommandIO(True, True, json=True).interactive)
        self.assertFalse(CommandIO(True, True, yes=True).interactive)
        self.assertFalse(option_present(["parsers", "--", "--yes"], "--yes"))

    def test_json_reads_piped_stdin_without_a_prompt_and_yes_does_not_read(self) -> None:
        output = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("y\nnext\n")):
            self.assertEqual(answer_line("confirm?", output=output, mode=CommandIO(json=True)), "y")
            self.assertEqual(answer_line("confirm?", output=output, mode=CommandIO(yes=True)), "y")
            self.assertEqual(answer_line("enter row key", wanted="row", output=output, mode=CommandIO(yes=True)), "")
            self.assertEqual(sys.stdin.readline(), "next\n")
        self.assertEqual(output.getvalue(), "")

    def test_version_does_not_load_command_adapters(self) -> None:
        output = io.StringIO()
        with mock.patch.object(sys, "stdout", output), mock.patch.object(gye, "_run_here") as run:
            self.assertEqual(gye.main(["--version"]), 0)
        run.assert_not_called()
        self.assertTrue(output.getvalue().strip())

    def test_importing_the_launcher_keeps_the_process_bytecode_cache(self) -> None:
        probe = "import sys\nbefore = sys.pycache_prefix\nfrom scripts import gye\nassert sys.pycache_prefix == before\n"
        result = subprocess.run(
            [sys.executable, "-B", "-c", probe], cwd=gye.ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_package_launcher_sets_its_bytecode_cache_on_launch(self) -> None:
        probe = (
            "import os, sys\n"
            "from gungye_wiki.cli import main\n"
            "sys.argv = ['gye', '--version']\n"
            "assert main() == 0\n"
            "assert sys.pycache_prefix == os.path.join(os.environ['GUNGYE_WIKI_CACHE_DIR'], 'pycache')\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", probe], cwd=gye.ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_script_populates_its_bytecode_cache_on_launch(self) -> None:
        with tempfile.TemporaryDirectory() as cache:
            result = subprocess.run(
                [sys.executable, "-I", str(gye.ROOT / "scripts" / "gye.py"), "--version"],
                cwd=gye.ROOT, env={**os.environ, "GUNGYE_WIKI_CACHE_DIR": cache},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(list((Path(cache) / "pycache").rglob("installation.*.pyc")))


class JSONParityTest(GitKBCase):
    def test_answer_query_and_ask_use_one_json_shape(self) -> None:
        self.register()
        args = ("apply_refund", "--json", "--sync", "manual")
        answer = self.cli("answer", *args)
        self.assertEqual(answer.returncode, 0, answer.stderr)
        payload = json.loads(answer.stdout)
        for verb in ("query", "ask"):
            result = self.cli(verb, *args)
            self.assertEqual(result.returncode, answer.returncode, result.stderr)
            found = json.loads(result.stdout)
            self.assertEqual(found["facts"], payload["facts"])
            self.assertEqual(found["result"], payload["result"])
