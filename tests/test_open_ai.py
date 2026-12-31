"""`gye claude|codex|agy` opens the tool in the folder of Gungye Wiki, tells it a named wiki, hands the options on and ends with its code."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki import __version__
from gungye_wiki.adapters.ai_folder import keep_rules
from gungye_wiki.adapters.system.processes import changed_by_cmd
from gungye_wiki.domain.shell_words import quoted

ROOT = Path(__file__).resolve().parents[1]
_FAKE = "import json, os, sys\njson.dump([os.getcwd(), sys.argv[1:], os.environ.get('GUNGYE_WIKI_WIKIS')], open(os.environ['SEEN'], 'w'))\nsys.exit(7)\n"


class OpenAiToolTest(unittest.TestCase):
    """The tools are small programs of the test: no real one is started, and HOME is an empty folder."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        top = Path(temporary.name).resolve()
        self.home, self.programs, self.seen = top / "home", top / "programs", top / "seen.json"
        self.config = top / "config"
        for folder in (self.home, self.programs, self.config):
            folder.mkdir(mode=0o700)  # a settings folder that others can write counts for nothing
        fake = top / "fake.py"
        fake.write_text(_FAKE, encoding="utf-8")
        for name in ("claude", "codex", "agy"):
            if os.name == "nt":
                (self.programs / f"{name}.cmd").write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
            else:
                program = self.programs / name
                program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
                program.chmod(0o755)

    def gye(self, *words: str, programs: Path | None = None) -> subprocess.CompletedProcess[str]:
        system = os.path.join(os.environ.get("SystemRoot", ""), "System32") if os.name == "nt" else "/usr/bin:/bin"
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), GUNGYE_WIKI_CONFIG_DIR=str(self.config),
                   SEEN=str(self.seen), PATH=os.pathsep.join((str(programs or self.programs), system)))
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "gye.py"), *words], env=env, cwd=self.home.parent,
                              capture_output=True, encoding="utf-8", errors="replace")

    def opened(self) -> tuple[Path, list[str]]:
        folder, options, _ = json.loads(self.seen.read_text(encoding="utf-8"))
        if "--plugin-dir" == next(iter(options), ""):
            self.assertEqual(options[1], str(ROOT))
            return Path(folder), options[2:]
        return Path(folder), options

    def made(self) -> list[str]:
        return sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))

    def test_each_tool_opens_in_the_folder_of_gungye_wiki_and_gets_the_options(self) -> None:
        for name in ("claude", "codex", "agy"):
            with self.subTest(name):
                done = self.gye(name, "--model", "a b", "--help", "--version")
                self.assertEqual(done.returncode, 7, done.stderr)
                self.assertEqual("not its skills and guards" in done.stderr, name != "claude", done.stderr)
                self.assertEqual(self.opened(), (self.home / "gungye-wiki", ["--model", "a b", "--help", "--version"]))
        self.assertEqual(self.made(), ["gungye-wiki", "gungye-wiki/AGENTS.md", "gungye-wiki/CLAUDE.md"])

    def test_the_rules_are_kept_at_this_version_until_the_user_changes_them(self) -> None:
        folder = self.home / "gungye-wiki"
        folder.mkdir()
        keep_rules(folder, "old rules")
        (folder / "AGENTS.md").write_text((folder / "AGENTS.md").read_text(encoding="utf-8") + "my line\n", encoding="utf-8")
        done = self.gye("claude")
        self.assertIn(f"{folder / 'AGENTS.md'} is yours", done.stderr)
        self.assertNotIn(f"{folder / 'CLAUDE.md'} is yours", done.stderr)
        written = (folder / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(written.startswith(f"<!-- Gungye Wiki {__version__} "), written[:80])
        self.assertNotIn("old rules", written)
        self.assertNotIn(".claude", self.made())
        self.assertTrue((folder / "AGENTS.md").read_text(encoding="utf-8").endswith("old rules\nmy line\n"))

        (folder / "AGENTS.md").write_text("my own rules\n", encoding="utf-8")
        done = self.gye("claude")
        self.assertIn(f"{folder / 'AGENTS.md'} is yours", done.stderr)
        self.assertNotIn(f"{folder / 'CLAUDE.md'} is yours", done.stderr)
        self.assertEqual((folder / "AGENTS.md").read_text(encoding="utf-8"), "my own rules\n")
        self.assertEqual((folder / "CLAUDE.md").read_text(encoding="utf-8"), written)

    def test_a_named_wiki_is_found_on_the_list_and_then_in_the_folder(self) -> None:
        listed, beside = self.home.parent / "elsewhere", self.home / "gungye-wiki" / "design"
        listed.mkdir()
        beside.mkdir(parents=True)
        (self.config / "knowledge-bases.toml").write_text(
            f'[backend]\nid = "0123456789abcdef0123456789abcdef"\npath = {json.dumps(str(listed))}\n', encoding="utf-8")
        (self.config / "knowledge-bases.toml").chmod(0o600)  # one that others can write counts for nothing
        (listed / "CLAUDE.md").write_text("instructions of the wiki\n", encoding="utf-8")
        for words, kb, options in (
            (("backend", "-p", "x"), "@backend", ["-p", "x"]),
            (("@design",), str(beside), []),
            (("--", "fix it"), "", ["fix it"]),
        ):
            with self.subTest(words):
                done = self.gye("claude", *words)
                self.assertEqual(done.returncode, 7, done.stderr)
                self.assertEqual(self.opened(), (self.home / "gungye-wiki", options))
                told = json.loads(self.seen.read_text(encoding="utf-8"))[2] or ""
                self.assertEqual("The wiki meant in this session is" in told, bool(kb), told)
                self.assertIn(kb, told)

    def told(self, *words: str) -> str | None:
        """What the hook at the start of the session gets to tell."""
        done = self.gye(*words)
        self.assertEqual(done.returncode, 7, done.stderr)
        return json.loads(self.seen.read_text(encoding="utf-8"))[2]

    def test_the_session_gets_the_names_of_the_wikis_and_nothing_else_of_them(self) -> None:
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_WIKIS": "of the session around this one"}):
            self.assertIsNone(self.told("claude"), "there is no list")
        listed, entries = self.config / "knowledge-bases.toml", []
        for number in range(13):
            folder = self.home.parent / f"place{number}"
            if number != 3:  # one that is not on this computer now
                folder.mkdir()
            entries.append(f'[wiki-{number}]\nid = "{number:032x}"\npath = {json.dumps(str(folder))}\n')
        listed.write_text("".join(entries[:2]), encoding="utf-8")
        listed.chmod(0o600)
        head = "Gungye Wiki wikis on this computer, for `--kb @<name>`:\n"
        for tool in ("claude", "codex", "agy"):
            with self.subTest(tool):
                self.assertEqual(self.told(tool), f"{head}- wiki-0\n- wiki-1")
        listed.write_text("".join(entries), encoding="utf-8")
        said = str(self.told("claude", "wiki-12"))
        meant = f"The wiki meant in this session is wiki-12: give --kb {quoted('@wiki-12')} to Gungye Wiki commands, unless the user names another.\n"
        self.assertTrue(said.startswith(f"{meant}{head}- wiki-12 (meant here)\n- wiki-0\n"), said)
        self.assertTrue(said.endswith("- wiki-9\nand 2 more: gye peers list"), said)
        self.assertEqual(said.count("\n- "), 10)
        self.assertNotIn("wiki-3", said)
        self.assertNotIn("place", said)
        listed.write_text("no list", encoding="utf-8")
        self.assertIsNone(self.told("claude"), "a list that cannot be read does not keep the tool from opening")

    def test_a_wiki_that_is_not_there_starts_nothing_and_makes_nothing(self) -> None:
        for word in ("nothing", "../.."):
            with self.subTest(word):
                done = self.gye("claude", word)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("FAIL claude", done.stderr)
        self.assertFalse(self.seen.exists())
        self.assertEqual(self.made(), [])

    def test_a_tool_that_is_not_installed_is_told_how_to_get(self) -> None:
        done = self.gye("codex", programs=self.config)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("https://github.com/openai/codex", done.stderr)
        self.assertEqual(self.made(), [])

    def test_what_a_cmd_file_would_change_is_named(self) -> None:
        options = ["a b", "x&y", "100%"]
        self.assertEqual(changed_by_cmd(r"C:\bin\codex.CMD", options, windows=True), ["x&y", "100%"])
        self.assertEqual(changed_by_cmd(r"C:\bin\claude.exe", options, windows=True), [])
        self.assertEqual(changed_by_cmd("/usr/bin/codex.cmd", options, windows=False), [])


if __name__ == "__main__":
    unittest.main()
