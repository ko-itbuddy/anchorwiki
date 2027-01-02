"""Past a limit an AI is told to move lessons into skills: once in a conversation, a few at a time, and a mark only where the skill has the lesson."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests import test_lesson_hooks as base

from gungye_wiki.adapters.lesson_move_store import LocalLessonMoveStore
from gungye_wiki.adapters.lessons_shown import note_shown
from gungye_wiki.adapters.plugin_sync import stage_plugin_bundle
from gungye_wiki.application.lesson_move_uc import LessonMoves
from gungye_wiki.domain.lesson_files import new_lesson, read_lessons
from gungye_wiki.domain.lesson_move import MOVE_AT_ONCE, MOVE_PAST, MOVE_TELLINGS, move_page

COMMAND = "lessons --to-move"  # behind the program that the next test names
FILLER = "The same kind of reason is repeated so that a few dozen lessons weigh as much as hundreds of short ones. " * 2


def _git_bash() -> str:
    """The bash of Git for Windows, "" when there is none."""
    git = shutil.which("git") or ""
    return next((str(up / "bin" / "bash.exe") for up in Path(git).parents if (up / "bin" / "bash.exe").is_file()), "")


class TestMovingLessons(unittest.TestCase):
    setUp_of_hooks = base.TestLessonHooks.setUp
    _run = base.TestLessonHooks._run

    def setUp(self) -> None:
        self.setUp_of_hooks()
        own_folders = mock.patch.dict(os.environ, {**self.env, "CLAUDE_CONFIG_DIR": "", "CODEX_HOME": "", "CLAUDE_PROJECT_DIR": ""})
        own_folders.start()
        self.addCleanup(own_folders.stop)
        self.moves = LessonMoves(LocalLessonMoveStore())
        self.lessons = self._write_lessons(120)

    def _write_lessons(self, number: int) -> list:
        lessons = [new_lesson(f"Rule number {n} about the refund ledger (환불).", FILLER[:180], f"2026-01-{1 + n // 10:02d}") for n in range(number)]
        self.source.write_text("".join(one.raw + "\n" for one in lessons), encoding="utf-8")
        return lessons

    def _skill(self, ids: list[str], relative: str = ".config/skillshare/skills/refunds/SKILL.md", head: str = "") -> Path:
        file = self.home / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        marks = "".join(f"<!-- lesson:{one} -->\n" for one in ids)
        file.write_text(f"{head}# refunds\n\nWhat to do with refunds.\n{marks}", encoding="utf-8")
        return file

    def _told(self, session: str, prompt: str = "unrelated words", **more: object) -> bool:
        raw = self._run("skill_hint.py", "claude", {"session_id": session, "prompt": prompt, **more}).strip()
        return bool(raw) and COMMAND in json.loads(raw).get("hookSpecificOutput", {}).get("additionalContext", "")

    def _batch(self) -> list[str]:
        return [one.id for one, _ in self.moves.to_move(str(self.project), date.today())[0]]

    def test_the_page_says_that_evidence_decides_before_a_date_and_asks_when_nothing_does(self) -> None:
        lesson = new_lesson("Refunds take a day", "seen", "2026-01-01")
        page = move_page([(lesson, False)], 1, "gye log")
        for said in ("decide by evidence", "newer is no reason by itself", "official documentation", "the user's own words", "only between two sayings of the user", "ask one question", "do not mark the lesson", "by which evidence"):
            self.assertIn(said, page)
        self.assertLess(page.index("decide by evidence"), page.index("later one count"), "evidence stands before any date")
        self.assertLess(page.index("ask one question"), page.index("Take out"), "nothing is taken out before it was decided")

    def test_the_line_that_is_printed_runs_as_it_stands_where_no_gye_is_on_the_path(self) -> None:
        repo = base.HOOKS.parent.parent
        plugin = stage_plugin_bundle(repo, self.home / ".claude" / "plugins" / "cache" / "a market")
        clone = stage_plugin_bundle(repo, self.home / "my 한글 clone")
        (clone / ".git").mkdir()
        system = [str(Path(os.environ["SystemRoot"]) / part) for part in ("System32", "System32/WindowsPowerShell/v1.0")] if os.name == "nt" else [
            "/usr/bin", "/bin"]
        if not shutil.which("git", path=os.pathsep.join(system)):  # moving lessons asks git; only gye is to be missing
            system.append(str(Path(shutil.which("git") or sys.executable).parent))
        path = os.pathsep.join([str(Path(sys.executable).parent), *system])
        self.assertIsNone(shutil.which("gye", path=path))
        env = {**os.environ, "PATH": path, "PYTHONUTF8": "1"}

        def start(argv: list[str], given: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.run(argv, input=given, capture_output=True, text=True, encoding="utf-8", cwd=self.project, env=env, check=False)

        shells: list[str] = ["powershell", "cmd", "bash"] if os.name == "nt" else ["sh"]  # whichever of them an AI tool hands the line to

        def shell(line: str, name: str = shells[0]) -> subprocess.CompletedProcess[str]:
            if name == "powershell":
                return start(["powershell", "-NoProfile", "-Command", line])
            if name == "cmd":
                return subprocess.run(f'cmd /d /s /c "{line}"', capture_output=True, text=True, encoding="utf-8", cwd=self.project,
                                      env=env, check=False, stdin=subprocess.DEVNULL)
            if name == "bash":  # of Git for Windows: the one of System32 is another system
                return start([_git_bash(), "-s"], line + "\n")
            return start(["sh", "-c", line])

        def hook(copy: Path, name: str, *mode: str, **data: object) -> str:
            payload = json.dumps({"session_id": str(copy), "cwd": str(self.project), **data})
            done = start([sys.executable, "-I", str(copy / "agent-src" / "hooks" / name), "--agent", "claude", *mode], payload)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return json.loads(done.stdout).get("hookSpecificOutput", {}).get("additionalContext", "") if done.stdout.strip() else ""

        listed_for_the_hooks = self.config_file.read_bytes()
        for copy, mode in ((plugin, ("--plugin",)), (clone, ())):
            with self.subTest(mode=mode):
                line = hook(copy, "skill_hint.py", prompt="unrelated words").rpartition("move a batch: ")[2]
                self.assertTrue(line.endswith(" lessons --to-move"), line)
                first = shell(line.removesuffix("lessons --to-move") + 'add done "[shop] started"')
                self.assertEqual(first.returncode, 0, first.stderr)
                self.config_file.write_bytes(listed_for_the_hooks)
                self.config_file.chmod(0o600)  # as the program writes its list: one the group may write says nothing
                for name in shells:
                    listed = shell(line, name)
                    self.assertEqual((listed.returncode, listed.stdout.count(f"original: {self.source}:")), (0, MOVE_AT_ONCE), (name, listed.stderr))
                    self.assertIn("(환불)", listed.stdout, name)
                    then = listed.stdout.partition("5. Then: ")[2].partition("\n")[0]
                    marked = shell(then.replace("ID [ID ...] SKILL", "ffffff eeeeee refunds"), name)
                    self.assertIn("NOT moved eeeeee", marked.stdout, (name, marked.stderr))
                for command in (line, then):
                    said = hook(copy, "guard.py", *mode, tool_name="Bash", tool_input={"command": command})
                    self.assertNotIn("deny", said)

    def test_nothing_is_said_below_the_limit(self) -> None:
        few = self._write_lessons(20)
        self.assertLess(sum(len(one.raw) for one in few), MOVE_PAST)
        self.assertFalse(self._told("small"))

    def test_said_once_in_a_conversation_and_never_to_a_helper(self) -> None:
        self.assertGreater(sum(len(one.raw) for one in self.lessons), MOVE_PAST)
        self.assertFalse(self._told("one", agent_id="helper-1"))
        self.assertTrue(self._told("one"))
        self.assertFalse(self._told("one"))
        self._run("session_start.py", "claude", {"session_id": "one", "source": "compact"})
        self.assertFalse(self._told("one"))

    def test_silent_after_some_conversations_without_one_more_mark_until_there_is_one(self) -> None:
        for number in range(MOVE_TELLINGS):
            self.assertTrue(self._told(f"stalled-{number}"), number)
        self.assertFalse(self._told("stalled-late"))
        self._skill([self.lessons[0].id])
        self.assertEqual(self.moves.moved([self.lessons[0].id], "refunds", str(self.project)), [(self.lessons[0].id, "")])
        self.assertTrue(self._told("after-progress"))

    def test_an_interrupted_batch_comes_back_after_all_that_were_never_listed(self) -> None:
        self._write_lessons(2 * MOVE_AT_ONCE + 3)
        ids = [one.id for one in read_lessons(self.source.read_bytes()).lessons]
        first, second, third, fourth = self._batch(), self._batch(), self._batch(), self._batch()
        self.assertEqual(first, ids[:MOVE_AT_ONCE])
        self.assertEqual(second, ids[MOVE_AT_ONCE:2 * MOVE_AT_ONCE])
        self.assertEqual(third, [*ids[2 * MOVE_AT_ONCE:], *first[:MOVE_AT_ONCE - 3]])
        self.assertEqual(fourth[:3], first[MOVE_AT_ONCE - 3:])

    def test_what_was_listed_still_counts_as_listed_months_later(self) -> None:
        self._write_lessons(3 * MOVE_AT_ONCE)
        ids = [one.id for one in read_lessons(self.source.read_bytes()).lessons]
        listed: list[str] = []
        for day in (date(2026, 1, 1), date(2026, 3, 2), date(2026, 5, 1)):  # 60 days apart, the last one 120 days after the first
            for conversation in ("a", "b"):
                note_shown(ids[:10], day, session_id=conversation)
            listed += [one.id for one, _ in self.moves.to_move(str(self.project), day)[0]]
        self.assertEqual(len(set(listed)), 3 * MOVE_AT_ONCE)
        self.moves.to_move(str(self.project), date(2026, 5, 2))
        marks = [one.id for one in LocalLessonMoveStore().history(date(2026, 5, 2)) if one.id.startswith("listed:")]
        self.assertEqual(len(marks), len(set(marks)), "one line for each lesson")

    def test_of_those_never_listed_the_ones_that_came_up_in_the_most_conversations_go_first(self) -> None:
        self._write_lessons(2 * MOVE_AT_ONCE + 3)
        ids = [one.id for one in read_lessons(self.source.read_bytes()).lessons]
        for conversation, shown in (("a", [ids[15], ids[12], ids[3]]), ("b", [ids[15], ids[12]]), ("c", [ids[15]]),
                                    ("a", [ids[3]]), ("a", [ids[3]])):
            note_shown(shown, date.today(), session_id=conversation)
        first = self._batch()
        self.assertEqual(first[:4], [ids[15], ids[12], ids[3], ids[0]])
        note_shown([ids[15]], date.today(), session_id="d")
        self.assertNotIn(ids[15], self._batch())  # what never was listed still goes before it

    def test_a_lesson_whose_instruction_holds_leaves_the_list_and_the_instruction_is_what_is_shown(self) -> None:
        lesson = self._write_lessons(1)[0]

        def context(session: str) -> str:
            raw = self._run("skill_hint.py", "claude", {"session_id": session, "prompt": "Help reconcile the refund ledger"}).strip()
            return json.loads(raw)["hookSpecificOutput"]["additionalContext"]

        self.assertIn("Rule number 0 about", context("before"))
        skill = self._skill([], ".claude/skills/refunds/SKILL.md")
        skill.write_text(skill.read_text(encoding="utf-8") + f"Refunds now take a week. <!-- lesson:{lesson.id} -->\n", encoding="utf-8")
        self.assertEqual(self.moves.moved([lesson.id], "refunds", str(self.project)), [(lesson.id, "")])
        self.assertEqual(self._batch(), [])
        said = context("after")
        self.assertIn(str(skill), said)
        self.assertNotIn("Rule number 0 about", said)
        self.assertIn("Rule number 0 about", self.source.read_text(encoding="utf-8"))

    def test_a_mark_is_set_only_where_the_source_of_the_skill_has_the_lesson(self) -> None:
        one, other = self.lessons[0].id, self.lessons[1].id
        self._skill([one, other], ".claude/plugins/cache/market/money/1.0.0/skills/refunds/SKILL.md")
        self._skill([one, other], ".claude/skills/refunds/SKILL.md", head="<!-- Generated by a program -->\n")
        before = self.source.read_bytes()
        self.assertTrue(all(why for _, why in self.moves.moved([one, other], "refunds", str(self.project))))
        self.assertEqual(self.source.read_bytes(), before)
        self._skill([one])
        results = dict(self.moves.moved([one, other, "ffffff"], "refunds", str(self.project)))
        self.assertEqual((results[one], bool(results[other]), bool(results["ffffff"])), ("", True, True))
        after = read_lessons(self.source.read_bytes()).lessons
        self.assertEqual([lesson.held_by for lesson in after[:2]], ["refunds", ""])
        changed = [(old, new) for old, new in zip(before.split(b"\n"), self.source.read_bytes().split(b"\n")) if old != new]
        self.assertEqual(len(changed), 1, changed)
        self.assertNotIn(one, self._batch())

    def _refused(self, one: str) -> bool:
        before = self.source.read_bytes()
        why = self.moves.moved([one], "refunds", str(self.project))[0][1]
        kept = self.source.read_bytes() == before
        self.source.write_bytes(before)
        return bool(why) and kept

    def test_no_place_where_an_ai_program_installs_copies_is_a_source(self) -> None:
        one = self.lessons[0].id
        homes = {"CLAUDE_CONFIG_DIR": str(self.home / "claude-home"), "CODEX_HOME": str(self.home / "codex-home"),
                 "GEMINI_CLI_HOME": str(self.home / "gemini-home")}
        places = (
            ".claude/plugins/cache/market/money/1.0.0", ".claude/plugins/marketplaces/market", ".claude/plugins/synced/money",
            ".claude/skills/synced", ".claude/skills/.trash", ".codex/plugins/cache/market/money/1.0.0", ".codex/skills/.system",
            ".codex/.tmp/marketplaces/market", ".codex/vendor_imports/skills", ".gemini/extensions/shop/skills",
            ".gemini/config/plugins/shop/skills", ".gemini/antigravity-cli/builtin/skills", ".gemini/antigravity/builtin/skills",
            ".gemini/antigravity-cli/plugins/shop/skills", "cache/plugin-bundle/gungye-wiki-plugin/skills",
            "project/.gemini/extensions/shop/skills", "claude-home/plugins/cache/market/money/1.0.0", "codex-home/skills/.system",
            "gemini-home/.gemini/extensions/shop/skills",
        )
        link = self.home / ".claude" / "skills" / "refunds"
        with mock.patch.dict(os.environ, homes):
            for place in places:
                with self.subTest(place=place):
                    copy = self._skill([one], f"{place}/refunds/SKILL.md")
                    self.assertTrue(self._refused(one))
                    link.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        link.symlink_to(copy.parent, target_is_directory=True)
                    except OSError:
                        pass  # a computer that makes no links: the place itself was tried
                    else:
                        self.assertTrue(self._refused(one), "by a link into it")
                        link.unlink()
                    copy.unlink()

    def test_a_linked_plugins_folder_stays_installed_and_a_linked_extension_counts_as_its_source(self) -> None:
        one = self.lessons[0].id
        elsewhere = self._skill([one], "disk/cache/market/money/1.0.0/skills/refunds/SKILL.md")
        plugins = self.home / ".claude" / "plugins"
        plugins.parent.mkdir(parents=True)
        try:
            plugins.symlink_to(self.home / "disk", target_is_directory=True)
        except OSError:
            self.skipTest("this computer makes no links")
        self.assertTrue(self._refused(one))
        elsewhere.unlink()
        developed = self._skill([one], "work/shop-extension/skills/refunds/SKILL.md")
        extension = self.home / ".gemini" / "extensions" / "shop"
        extension.parent.mkdir(parents=True)
        extension.symlink_to(developed.parents[2], target_is_directory=True)
        self.assertEqual(self.moves.moved([one], "refunds", str(self.project)), [(one, "")])

    def test_what_a_person_writes_beside_the_installed_places_is_a_source(self) -> None:
        for number, place in enumerate((".gemini/config/skills", ".gemini/antigravity-cli/skills", ".codex/skills", ".agents/skills")):
            with self.subTest(place=place):
                one = self.lessons[number].id
                written = self._skill([one], f"{place}/refunds/SKILL.md")
                self.assertEqual(self.moves.moved([one], "refunds", str(self.project)), [(one, "")])
                written.unlink()

    @unittest.skipUnless(hasattr(os, "getuid"), "Windows gives a file no such rights")
    def test_a_source_that_the_own_group_may_write_is_looked_in_and_one_that_everybody_may_is_not(self) -> None:
        # Imitates a Linux account with umask 0002, where every folder and file it makes is open to its own group.
        one = self.lessons[0].id
        source = self._skill([one])
        below = [source, *(parent for parent in source.parents if parent.is_relative_to(self.home) and parent != self.home)]
        for path in below:
            path.chmod(0o777 if path.is_dir() else 0o666)
        self.assertTrue(self._refused(one))
        for path in below:
            path.chmod(0o775 if path.is_dir() else 0o664)
        self.assertEqual(self.moves.moved([one], "refunds", str(self.project)), [(one, "")])

    def test_a_skill_built_from_a_source_in_the_project_is_marked_only_there(self) -> None:
        one = self.lessons[0].id
        self._skill([], "project/agent-src/skills/refunds/skill.src.md")
        built = self._skill([one], "project/skills/refunds/SKILL.md")
        self.assertTrue(self._refused(one))
        built.unlink()
        self._skill([one], "project/agent-src/skills/refunds/skill.src.md")
        self.assertEqual(self.moves.moved([one], "refunds", str(self.project)), [(one, "")])

    def test_a_mark_that_is_not_found_names_the_files_that_were_looked_in(self) -> None:
        shared = self._skill([])
        self._skill([self.lessons[0].id], "project/.claude/skills/refunds/SKILL.md")
        why = self.moves.moved([self.lessons[0].id], "refunds", str(self.project))[0][1]
        self.assertIn(str(shared), why)

    def test_a_mark_in_a_rule_that_is_linked_counts_at_its_source(self) -> None:
        one = self.lessons[0].id
        source = self._skill([one], "shared/rules/refunds.md")
        link = self.home / ".claude/rules/refunds.md"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(source)
        except OSError:
            self.skipTest("this computer makes no links")
        self.assertEqual(self.moves.moved([one], "refunds", str(self.project)), [(one, "")])

    def test_the_commands_print_a_batch_and_tell_what_was_not_marked(self) -> None:
        def log(*words: str) -> subprocess.CompletedProcess[str]:
            env = {**os.environ, "PYTHONUTF8": "1"}
            return subprocess.run([sys.executable, str(base.HOOKS.parent.parent / "scripts" / "log.py"), *words],
                                  capture_output=True, text=True, encoding="utf-8", cwd=self.project, env=env, check=False)

        listed_for_the_hooks = self.config_file.read_bytes()
        self.assertEqual(log("add", "done", "[shop] started").returncode, 0)
        self.config_file.write_bytes(listed_for_the_hooks)  # the first line of a log lists its own files
        self.config_file.chmod(0o600)  # as the program writes its list: one the group may write says nothing
        one, other = self.lessons[0].id, self.lessons[1].id
        listed = log("lessons", "--to-move")
        self.assertEqual((listed.returncode, listed.stdout.count(f"original: {self.source}:")), (0, MOVE_AT_ONCE), listed.stderr)
        self._skill([one])
        marked = log("lessons", "--moved", f"{one},{other}", "refunds")
        self.assertEqual(marked.returncode, 1, marked.stderr)
        self.assertIn(f"NOT moved {other}", marked.stdout)
        self.assertEqual([lesson.held_by for lesson in read_lessons(self.source.read_bytes()).lessons[:2]], ["refunds", ""])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_copy_that_git_ignores_is_no_source_and_a_file_that_git_does_not_keep_is_called_private(self) -> None:
        shutil.rmtree(self.project / ".git")

        def git(*words: str) -> None:
            subprocess.run(["git", "-C", str(self.project), *words], check=True, capture_output=True)

        git("init", "-q")
        one = self.lessons[0].id
        self._skill([one], "project/.claude/skills/refunds/SKILL.md")
        (self.project / ".gitignore").write_text(".claude/\n", encoding="utf-8")
        self.assertTrue(self.moves.moved([one], "refunds", str(self.project))[0][1])
        self.assertTrue(all(private for _, private in self.moves.to_move(str(self.project), date.today())[0]))
        (self.project / ".gitignore").write_text("", encoding="utf-8")
        self.assertEqual(self.moves.moved([one], "refunds", str(self.project)), [(one, "")])

# What cmd.exe would read again if one of these went through it: a redirection, a second command, a variable, quotes.
_HARD = ["1->2", "x>f", "a|ver", "a&ver", "a&echo.x>made.txt", "%USERNAME%", "!x!", "^", 'say "hi"', 'end\\', 'a\\"b', "", "-a:b", "한글 (환불)"]
_GIT_BASH_ITSELF_CHANGES = 'a\\"b'  # whatever program it starts, so the starter is not asked to mend it
_SAYS = "import json, sys\nprint(json.dumps([sys.argv[1:], sys.stdin.read()]))\nsys.exit(4)\n"


class TestGitBash(unittest.TestCase):
    def test_it_is_found_from_the_git_that_git_bash_itself_puts_first(self) -> None:
        # Imitates Git for Windows seen from inside its bash, as in CI: the git of mingw64/bin comes first there.
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)
            for name in ("bin/bash.exe", "cmd/git.exe", "mingw64/bin/git.exe"):
                (top / name).parent.mkdir(parents=True, exist_ok=True)
                (top / name).write_bytes(b"")
            for git in ("cmd/git.exe", "mingw64/bin/git.exe"):
                with self.subTest(git=git), mock.patch("shutil.which", return_value=str(top / git)):
                    self.assertEqual(_git_bash(), str(top / "bin" / "bash.exe"))


@unittest.skipUnless(os.name == "nt", "gye.ps1 starts the program on Windows only")
class TestTheWindowsStarter(unittest.TestCase):
    """The program gets every value as it was typed, and nothing in a value is run."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        scripts = Path(temporary.name) / "my 한글 starter" / "scripts"
        self.work = Path(temporary.name) / "work"
        scripts.mkdir(parents=True)
        self.work.mkdir()
        for name in ("gye.ps1", "gye.cmd"):
            shutil.copy(Path(__file__).resolve().parent.parent / "scripts" / name, scripts / name)
        (scripts / "gye.py").write_text(_SAYS, encoding="utf-8")
        self.starter = (scripts / "gye.ps1").as_posix()

    def run_it(self, command: list[str], given: str = "") -> tuple[int, str]:
        ran = subprocess.run(command, cwd=self.work, input=given.encode(), capture_output=True)
        self.assertEqual(list(self.work.iterdir()), [], "a value was run")
        return ran.returncode, ran.stdout.decode("utf-8", "replace") + ran.stderr.decode("utf-8", "replace")

    def test_every_value_arrives_as_typed(self) -> None:
        by_the_line = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", self.starter]
        from_bash = [_git_bash(), "-c", 'powershell -NoProfile -ExecutionPolicy Bypass -File "$0" "$@"', self.starter]
        from_git_bash = [word for word in _HARD if word != _GIT_BASH_ITSELF_CHANGES]
        for name, start, typed in (("a program", by_the_line, _HARD), ("Git Bash", from_bash, from_git_bash)):
            with self.subTest(called_by=name):
                code, said = self.run_it([*start, *typed], "typed in")
                self.assertEqual(code, 4, said)
                self.assertEqual(json.loads(said.strip().splitlines()[-1]), [typed, "typed in"])

    def test_called_inside_a_session_its_output_can_be_taken(self) -> None:
        typed = ["a b", "1->2", "a&ver", "x>f"]
        call = " ".join(f"'{word}'" for word in typed)
        code, said = self.run_it(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                                  f"$taken = & '{self.starter}' {call}; 'taken: ' + $taken; exit $LASTEXITCODE"])
        self.assertEqual(code, 4, said)
        line = next(line for line in said.splitlines() if line.startswith("taken: "))
        self.assertEqual(json.loads(line.removeprefix("taken: "))[0], typed)


if __name__ == "__main__":
    unittest.main()
