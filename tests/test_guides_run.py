"""The commands of the guides are taken out of them and run in their order, in both languages."""

from __future__ import annotations

import importlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import tests
from gungye_wiki.domain.faults import ChangedMeanwhile
from gungye_wiki.domain.model import DEFAULT_FORMAT
from gungye_wiki.ports.rows import Why
from scripts import check, init
from scripts._wiring import load_kb_context
from tests.living_codec import of_the_format_before
from tests.test_peers import PeersCase, run

ROOT = Path(__file__).resolve().parents[1]
# On Windows the shell that came with git: the name alone may start the one of WSL.
BASH = next((str(shell) for up in Path(shutil.which("git") or "git").parents if (shell := up / "bin" / "bash.exe").is_file()), "bash")
GUIDES = {"ko": ROOT / "docs" / "guide", "en": ROOT / "docs" / "guide" / "en"}
ONE_WIKI = ("start-a-team-kb.md", "update.md", "connect-repositories.md", "ask.md", "fill-gaps.md", "link-when-writing.md")
NO_WIKI = {"install.md": "loads the program from a server and installs it", "import-items.md": "tests/test_import_items.py runs its example",
           "one-wiki-or-many.md": "tests/test_one_wiki_or_many.py runs its commands"}
# What is not run here, by a part of the command, and why.
NOT_RUN = {
    "git clone ": "needs a server", " push": "needs a server", " remote add ": "needs a server", " fetch origin": "needs a server",
    "origin/main": "needs a server", " switch ": "names a branch of the reader", "<": "holds a value of the reader",
    "scripts/gye.py": "installs programs", "gye ddl ": "needs the language servers", "scripts/map.py": "needs the language servers",
    "bookshop/": "needs the language servers", "bind.web//api": "a gap of that map", "--row-key": "a person answers", "--auto-pull on": "only a person in a terminal turns it on", "scripts/eval.py --kb ../": "the questions of the reader", "scripts/review.py next --filled": "needs the map",
    "git remote set-branches": "tests/test_doctor.py runs these four", "git checkout main": "the same", "git pull": "needs a server",
}


def commands(guide: Path) -> list[list[str]]:
    """The lines of each block that a shell is given."""
    blocks = re.findall(r"^ *```bash\n(.*?)^ *```", guide.read_text(encoding="utf-8"), re.S | re.M)
    return [[line.strip() for line in block.splitlines() if line.strip() and not line.strip().startswith("#")] for block in blocks]


class GuidesTest(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        # The guides take it that git knows who commits; a computer that only runs tests has told it nothing.
        self.enterContext(mock.patch.dict(os.environ, {
            "GIT_AUTHOR_NAME": "Kim", "GIT_AUTHOR_EMAIL": "kim@example.org", "GIT_COMMITTER_NAME": "Kim", "GIT_COMMITTER_EMAIL": "kim@example.org"}))

    def one(self, line: str) -> str:
        """Runs one line as if it had been typed in the folder of the program, with the folders beside it in a place of its own."""
        line = line.replace("../", f"{self.tmp.as_posix()}/")
        for folder in ("docs", "github"):  # the folder of a source is written as seen from the wiki
            line = line.replace(f" {self.tmp.as_posix()}/{folder} ", f" ../{folder} ")
        line = line.replace(" eval.try.json", f" {self.tmp.as_posix()}/eval.try.json")
        if not (line.startswith("uv run ") or line.startswith("gye ")):
            done = subprocess.run([BASH, "-c", line], capture_output=True, text=True, encoding="utf-8", cwd=self.tmp)
            self.assertEqual(done.returncode, 0, f"{line}\n{done.stdout}{done.stderr}")
            return done.stdout
        words = shlex.split(line)
        rewritten = list(words)
        for idx, (option, kb) in enumerate(zip(words, words[1:])):  # a path that lost its way would make a wiki, and a hook of git, in the program itself
            example = kb.startswith("examples/") and (ROOT / kb / "kb.toml").exists()
            if option == "--kb":
                if example:
                    rewritten[idx + 1] = str(ROOT / kb)
                elif not (Path(kb).is_absolute() and Path(kb).resolve().is_relative_to(self.tmp.resolve())):
                    raise AssertionError(f"not in the folder of this test: {line}")
        if line.startswith("gye "):
            code, said = run(importlib.import_module(f"scripts.{rewritten[1]}"), *rewritten[2:])
            self.assertEqual(code, 0, f"{line}\n{said}")
            return said
        at = next(i for i, word in enumerate(rewritten) if word.startswith("scripts/"))
        code, said = run(importlib.import_module(f"scripts.{Path(rewritten[at]).stem}"), *rewritten[at + 1:])
        self.assertEqual(code, 0, f"{line}\n{said}")
        return said

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.tmp / "team-wiki"), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def test_every_guide_is_known(self) -> None:
        for folder in GUIDES.values():
            for guide in folder.glob("*.md"):
                self.assertTrue(guide.name in {*ONE_WIKI, *NO_WIKI} or not commands(guide), f"{guide}: its commands are run by no test")
            for name in NO_WIKI:
                self.assertTrue(commands(folder / name), f"{name} has no commands any more")

    def test_a_command_reaches_no_folder_but_its_own(self) -> None:
        for kb in ("team-wiki/kb", str(ROOT / "team-wiki" / "kb").replace("\\", "/"), (self.tmp.parent / "team-wiki" / "kb").as_posix(), "examples/new/kb"):
            with self.subTest(kb), mock.patch(f"{__name__}.run", side_effect=ValueError("it ran")), self.assertRaisesRegex(AssertionError, "not in the folder"):
                self.one(f"uv run scripts/init.py --pack packs/code-repo --kb {kb}")

    def test_the_commands_of_the_guides(self) -> None:
        for language, folder in GUIDES.items():
            with self.subTest(language=language):
                self.tmp = self.tmp / language
                self.tmp.mkdir()
                document = re.search(r"```markdown\n(.*?)```", (folder / "start-a-team-kb.md").read_text(encoding="utf-8"), re.S)
                questions = re.search(r"```json\n(\{\n  \"floor\".*?)```", (folder / "update.md").read_text(encoding="utf-8"), re.S)
                (self.tmp / "eval.try.json").write_text(questions[1], encoding="utf-8")
                ran, unused = [], set(NOT_RUN)
                with mock.patch("gungye_wiki.adapters.ci_files.sha256_of_release", return_value="a" * 64):
                    for name in ONE_WIKI:
                        for block in commands(folder / name):
                            if any("migrate.py" in line for line in block):
                                continue  # the test below
                            if any("add_source.py rules" in line for line in block):  # the reader has written it by now
                                (self.tmp / "team-wiki" / "docs").mkdir()
                                (self.tmp / "team-wiki" / "docs" / "orders.md").write_text(document[1], encoding="utf-8")
                            if any("add_source.py github" in line for line in block):  # sync above has a placeholder URL, so plant one sample fetched unit
                                gh_dir = self.tmp / "team-wiki" / "github"
                                gh_dir.mkdir(exist_ok=True)
                                shutil.copyfile(
                                    ROOT / "packs" / "github-projects" / "examples" / "gh-octo-demo-issue-42.unit.md",
                                    gh_dir / "gh-octo-demo-issue-42.unit.md",
                                )
                            for line in block:
                                if why := {part for part in NOT_RUN if part in line}:
                                    unused -= why
                                    continue
                                if " commit " in line and not self.git("status", "--porcelain"):
                                    continue
                                said = self.one(line)
                                ran.append(line)
                                if "scripts/answer.py" in line and name.startswith("start"):
                                    self.assertIn("orders.md", said)
                self.assertGreaterEqual(len(ran), 12, ran)
                self.assertEqual(unused, set(), "nothing in the guides is like this any more")

    def test_the_script_of_the_guide_reads_and_changes_rows(self) -> None:
        for guide in ("docs/guide/update.md", "docs/guide/en/update.md"):
            with self.subTest(guide=guide), tempfile.TemporaryDirectory() as folder:
                kb = Path(folder) / "shop" / "kb"
                shutil.copytree(ROOT / "examples" / "shop", kb.parent, ignore=tests.AS_IN_GIT)
                script = (ROOT / guide).read_text(encoding="utf-8").split("```python\n")[1].split("```")[0]
                self.assertEqual([script.count(path) for path in ('"/work/gungye-wiki"', '"../team-wiki/kb"')], [1, 1])
                script = script.replace('"/work/gungye-wiki"', repr(str(ROOT))).replace('"../team-wiki/kb"', repr(str(kb)))
                done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, encoding="utf-8")
                self.assertEqual((done.returncode, done.stdout), (0, "4\n"), done.stderr)
                self.assertIn("Orders over 50,000 won ship free.", (kb / "dumps" / "node.sql").read_text(encoding="utf-8"))

    def test_the_two_steps_of_the_guide_keep_what_somebody_else_wrote(self) -> None:
        for guide in ("docs/guide/update.md", "docs/guide/en/update.md"):
            text = (ROOT / guide).read_text(encoding="utf-8")
            for step in ("`rows, mark = look.everything(), look.mark()`", "`unit.become(rows, of=mark)`", "`unit.keep(Why(whole=True))`", "`ChangedMeanwhile`"):
                self.assertIn(step, text, guide)
        with tempfile.TemporaryDirectory() as folder:
            kb = Path(folder) / "shop" / "kb"
            shutil.copytree(ROOT / "examples" / "shop", kb.parent, ignore=tests.AS_IN_GIT)
            codec, dumps = load_kb_context(str(kb)).codec, str(kb / "dumps")
            with codec.look(dumps) as look:
                rows, mark = look.everything(), look.mark()
            with codec.change(dumps) as unit:
                row = unit.get("node", ("rule.free_shipping",))
                unit.put("node", [{**row, "summary": "Somebody else wrote this."}])
                self.assertEqual(unit.keep(Why(whole=True)), ())
            with self.assertRaises(ChangedMeanwhile), codec.change(dumps) as unit:
                unit.become(rows, of=mark)
                unit.keep(Why(whole=True))
            with codec.look(dumps) as look:
                self.assertEqual(look.get("node", ("rule.free_shipping",))["summary"], "Somebody else wrote this.")

    def test_an_old_knowledge_base_is_moved_as_the_guide_says(self) -> None:
        for language, folder in GUIDES.items():
            with self.subTest(language=language):
                self.tmp = self.tmp / language
                kb = self.tmp / "team-wiki" / "kb"
                kb.parent.mkdir(parents=True)
                self.git("init", "-q", "-b", "main")
                (kb.parent / "rules.md").write_text("# Refund\n\nSeven days.\n", encoding="utf-8")
                self.ok(init, "--pack", str(ROOT / "packs" / "code-repo"), "--kb", str(kb), "--name", "t", "--visibility", "private")
                of_the_format_before(kb)
                # A version that wrote no .gitignore let these be committed.
                (kb / ".gitignore").unlink()
                (kb / ".state").mkdir(exist_ok=True)
                (kb / ".state" / "fetch.json").write_text("{}", encoding="utf-8")
                (kb / "kb.db").write_bytes(b"")
                self.git("add", "-A")
                self.git("commit", "-q", "-m", "start")
                self.assertIn("kb.db", self.git("ls-files"))
                self.assertIn(" .state kb.db", self.refused(check, "--kb", str(kb)))
                block = next(block for block in commands(folder / "update.md") if any("migrate.py --format" in line for line in block))
                for line in block:
                    if " commit " not in line or self.git("status", "--porcelain"):
                        self.one(line)
                tracked = self.git("ls-files")
                self.assertNotRegex(tracked, r"\.state|kb\.db")
                self.assertIn("kb/.gitignore", tracked)
                self.assertEqual(self.git("status", "--porcelain"), "")
                self.assertTrue((kb / ".state" / "fetch.json").exists())
                self.assertIn(f'codec = "{DEFAULT_FORMAT}"', (kb / "kb.toml").read_text(encoding="utf-8"))

    def test_migrate_takes_what_one_machine_needs_out_of_git(self) -> None:
        (self.tmp / "team-wiki").mkdir()
        self.git("init", "-q", "-b", "main")
        kb = self.tmp / "team-wiki" / "kb"
        self.ok(init, "--pack", str(ROOT / "packs" / "code-repo"), "--kb", str(kb), "--name", "t", "--visibility", "private")
        (kb / ".gitignore").write_text(".state/\n", encoding="utf-8")
        (kb / "kb.db").write_bytes(b"")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        self.assertNotIn(".gitignore", self.one(f"uv run scripts/migrate.py --ids --kb {kb.as_posix()}"))  # a preview writes nothing
        self.assertEqual((kb / ".gitignore").read_text(encoding="utf-8"), ".state/\n")
        said = self.one(f"uv run scripts/migrate.py --ids --apply --kb {kb.as_posix()}")
        self.assertIn("kb.db", (kb / ".gitignore").read_text(encoding="utf-8"))
        command = re.search(r"on the disk: (git .*)", said)
        self.one(command[1].replace("\\", "/"))  # bash reads it here, and on Windows it is written for PowerShell
        self.assertNotIn("kb.db", self.git("ls-files"))
        self.assertTrue((kb / "kb.db").exists())
