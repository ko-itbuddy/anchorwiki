"""Every tool of Claude Code, Codex, Gemini CLI and Antigravity that reads, writes or runs something is judged by both guards.

Each call below has the names under which that program hands over the path and the text. Antigravity compares names
letter by letter and has old and new ones side by side.
"""

from __future__ import annotations

import json
import unittest
from itertools import permutations

from tests.test_activity_visibility import activity
from tests.test_guard import guard
from tests.test_guards_agree import OURS, PRIVATE, _Both
from tests.test_plugin_guard import plugin_guard

WRITERS: list[tuple[str, str, dict[str, object]]] = [  # tool, the name of its path, more that it is told
    ("Write", "file_path", {"content": "x"}), ("Edit", "file_path", {"old_string": "a", "new_string": "b"}), ("MultiEdit", "file_path", {"edits": []}),
    ("NotebookEdit", "notebook_path", {"new_source": "x"}),
    ("write_file", "file_path", {"content": "x"}), ("replace", "file_path", {"old_string": "a", "new_string": "b"}),  # Gemini CLI
    ("write_file", "Path", {"Content": "x"}), ("edit_file", "Path", {"Target": "a", "Replacement": "b"}),  # Antigravity, then its older names
    ("write_to_file", "TargetFile", {"CodeContent": "x"}), ("replace_file_content", "TargetFile", {"TargetContent": "a", "ReplacementContent": "b"}),
    ("multi_replace_file_content", "TargetFile", {"ReplacementChunks": []}), ("notebook_edit", "NotebookPath", {}), ("notebook_edit", "notebook_path", {}),
    ("notebook_execution", "NotebookPath", {"CellIDs": ["1"]}), ("sed_file", "Path", {}), ("delete_file", "Path", {}),
]
READERS = [
    ("Read", "file_path"), ("Grep", "path"), ("NotebookRead", "notebook_path"), ("LSP", "filePath"), ("Artifact", "file_path"), ("SendUserFile", "files"),
    ("read_file", "file_path"), ("read_many_files", "paths"), ("grep_search", "dir_path"), ("search_file_content", "dir_path"),
    ("read_file", "Path"), ("view_file", "AbsolutePath"), ("grep_search", "SearchPath"), ("grep_search", "Paths"),
]
MANY = {"files", "paths", "Paths"}
RUNNERS = [
    ("Bash", {"command": "{}"}), ("Monitor", {"command": "{}"}), ("PowerShell", {"command": "{}"}), ("run_shell_command", {"command": "{}"}),
    ("shell", {"command": "{}"}), ("local_shell", {"command": "{}"}), ("exec_command", {"cmd": "{}"}), ("run_command", {"CommandLine": "{}"}),
    ("manage_task", {"Action": "send_input", "TaskId": "1", "Input": "{}"}), ("send_command_input", {"CommandId": "1", "Input": "{}"}),
]


class NamesOfToolsTest(_Both):
    def test_no_tool_writes_a_dump_file(self) -> None:
        dump = str(self.kb / "dumps" / "node.sql")
        for tool, name, more in WRITERS:
            with self.subTest(tool=tool, name=name):
                self.assertEqual(self.both(tool, {name: dump, **more}), [True, True])
                self.assertEqual(self.both(tool, {name: str(self.work / "notes.md"), **more}), [False, False])

    def test_a_patch_wherever_its_text_stands(self) -> None:
        dump = self.kb / "dumps" / "node.sql"
        for name in ("command", "input", "patch"):  # Codex says command
            for line in (f"*** Update File: {dump}", f"*** Delete File: {dump}", f"*** Update File: {self.work / 'a.md'}\n*** Move to: {dump}"):
                with self.subTest(name=name, line=line):
                    self.assertEqual(self.both("apply_patch", {name: f"*** Begin Patch\n{line}\n@@\n-a\n+b\n*** End Patch"}), [True, True])
            self.assertEqual(self.both("apply_patch", {name: f"*** Begin Patch\n*** Update File: {self.work / 'a.md'}\n@@\n-a\n+b\n*** End Patch"}), [False, False])

    def test_no_tool_reads_or_sends_a_file_of_keys(self) -> None:
        for tool, name in READERS:
            for file, wanted in ((".env", True), ("notes.md", False)):
                path = str(self.work / file)
                (self.work / file).write_text("x\n", encoding="utf-8")
                with self.subTest(tool=tool, name=name, file=file):
                    self.assertEqual(self.both(tool, {name: [path] if name in MANY else path}), [wanted, wanted])

    def test_no_tool_runs_what_changes_a_dump_file(self) -> None:
        for tool, given in RUNNERS:
            for line, wanted in ((f"rm {self.kb}/dumps/node.sql", True), ("git status", False)):
                with self.subTest(tool=tool, line=line):
                    self.assertEqual(self.both(tool, {k: v.format(line) for k, v in given.items()}), [wanted, wanted])
        self.assertEqual(self.both("manage_task", {"Action": "list"}), [False, False])

    def test_only_a_person_makes_a_kb_public_whatever_the_names(self) -> None:
        toml, public = str(self.toml), PRIVATE.replace("private", "public")
        cases: tuple[tuple[bool, str, dict[str, object]], ...] = (
            (True, "write_file", {"Path": toml, "Content": public}), (False, "write_file", {"Path": toml, "Content": PRIVATE + 'more = "x"\n'}),
            (True, "write_file", {"Path": toml, "Content": 'visibility = "public"\n', "Append": True}),
            (True, "edit_file", {"Path": toml, "Target": "private", "Replacement": "public"}), (False, "edit_file", {"Path": toml, "Target": "wiki", "Replacement": "team"}),
            (True, "write_to_file", {"TargetFile": toml, "CodeContent": public}),
            (True, "replace_file_content", {"TargetFile": toml, "TargetContent": "private", "ReplacementContent": "public"}),
            (True, "multi_replace_file_content", {"TargetFile": toml, "ReplacementChunks": [
                {"TargetContent": "private", "ReplacementContent": "pub"}, {"TargetContent": "pub", "ReplacementContent": "public"}]}),
            (True, "Edit", {"file_path": toml, "old_string": "private", "new_string": "public", "Content": "x"}),  # a name of another program added
            (True, "Edit", {"file_path": toml, "old_string": "rivate", "new_string": "ublic", "CodeContent": "x"}),
            (True, "write_file", {"Path": toml, "Content": public, "content": "x"}),
            (True, "Write", {"file_path": toml, "content": public, "Append": True}),
            (False, "replace_file_content", {"TargetFile": toml, "TargetContent": "a (b)", "ReplacementContent": "not public"}),
            (False, "write_to_file", {"TargetFile": toml, "CodeContent": PRIVATE.replace("a (b)", "not public")}),
        )
        for wanted, tool, given in cases:
            with self.subTest(tool=tool, given=given):
                self.assertEqual(self.both(tool, given), [wanted, wanted])

    def test_a_name_that_is_added_hides_no_edit(self) -> None:
        """A program passes over names that it does not know, so whatever stands beside an edit, the edit counts."""
        public = PRIVATE.replace("private", "public")
        swaps: list[dict[str, object]] = [{old: "private", new: "public"} for old, new in (("old_string", "new_string"), ("TargetContent", "ReplacementContent"), ("Target", "Replacement"))]
        bad: list[dict[str, object]] = [{key: public} for key in ("content", "Content", "CodeContent")]
        bad.extend(swaps)
        bad.extend({key: [swap]} for key in ("edits", "ReplacementChunks") for swap in swaps)
        beside: list[dict[str, object]] = [{key: "x"} for key in ("content", "Content", "CodeContent", "old_string", "TargetContent", "Target", "edits")]
        edits: tuple[list[dict[str, str]], ...] = ([], [{}], [{"old_string": "wiki", "new_string": "team"}])
        beside.extend({key: value} for key in ("edits", "ReplacementChunks") for value in edits)
        beside.append({"Append": True})
        beside += [{"old_string": "wiki", "new_string": "team"}, {"TargetContent": "wiki", "ReplacementContent": "team"}, {"Target": "wiki", "Replacement": "team"}]
        for tool, name, _ in WRITERS:
            for edit in bad:
                for more in beside:
                    given = {name: str(self.toml), **more, **edit}
                    if self.both(tool, given) != [True, True]:
                        with self.subTest(tool=tool, given=given):
                            self.assertEqual(self.both(tool, given), [True, True])

    def test_every_command_of_a_call_is_judged(self) -> None:
        """Which of two names a program runs is its own affair: the call is refused when any of them would be."""
        bad = f"uv run {OURS}/peers.py name --visibility public --kb {self.kb.as_posix()}"
        names = ("command", "CommandLine", "cmd", "Input")
        for tool, _ in RUNNERS:
            for one, two in permutations(names, 2):
                with self.subTest(tool=tool, one=one, two=two):
                    self.assertEqual(self.both(tool, {one: "ls", two: bad}), [True, True])
                    self.assertEqual(self.both(tool, {one: "ls", two: "git status"}), [False, False])

    def test_a_command_in_pieces_is_judged_whole(self) -> None:
        bad = ["uv", "run", f"{OURS}/peers.py", "name", "--visibility", "public", "--kb", self.kb.as_posix()]
        for given in (bad, ["bash", "-lc", " ".join(bad)], ["bash", "-lc", " ".join(bad), "name"]):
            with self.subTest(given=given):
                self.assertEqual(self.both("shell", {"command": given}), [True, True])
                self.assertEqual(self.both("shell", {"command": "ls", "cmd": given}), [True, True])
        for given in (["ls", "-l"], ["bash", "-lc", "git status"], []):
            with self.subTest(given=given):
                self.assertEqual(self.both("shell", {"command": given}), [False, False])

    def test_a_command_counts_in_every_folder_that_is_named(self) -> None:
        line = "sed -i s/private/public/ kb.toml"
        for one, two in permutations(("cwd", "Cwd", "workdir", "dir_path"), 2):
            with self.subTest(one=one, two=two):
                self.assertTrue(plugin_guard.judge("Bash", {"command": line, one: str(self.work), two: str(self.kb)}, str(self.work)))
                self.assertFalse(plugin_guard.judge("Bash", {"command": "ls", one: str(self.work), two: str(self.kb)}, str(self.work)))

    def test_every_command_of_a_call_may_start_an_agent(self) -> None:
        line = "uv run scripts/collab.py open-space --role kb-reviewer --prompt review"
        for one, two in permutations(("command", "CommandLine", "cmd", "Input"), 2):
            with self.subTest(one=one, two=two):
                self.assertEqual(guard.judge_agent_start("Bash", {one: "ls", two: line}), guard.judge_agent_start("Bash", {"command": line}))

    def test_as_antigravity_hands_it_over(self) -> None:
        raw = json.dumps({"toolCall": {"id": "1", "name": "notebook_edit", "args": {"NotebookPath": str(self.kb / "dumps" / "node.sql")}}, "cwd": str(self.work)})
        self.assertTrue(plugin_guard.decide(raw, str(self.work)))
        self.assertTrue(guard._evaluate(*guard._normalize_input("agy", json.loads(raw))))

    def test_the_lists_agree(self) -> None:
        for name in ("_WRITE_TOOLS", "_READ_TOOLS", "_SHELL_TOOLS"):
            with self.subTest(name):
                self.assertEqual(getattr(guard, name) - {"Glob", "glob"}, getattr(plugin_guard, name))  # names of files only: the clone refuses these too
        self.assertEqual(guard._AGENT_TOOLS, activity._AGENT_TOOLS)
        self.assertEqual(plugin_guard._WRITE_TOOLS, {tool for tool, *_ in WRITERS} | {"apply_patch"})
        self.assertEqual(plugin_guard._READ_TOOLS, {tool for tool, _ in READERS})
        self.assertEqual(plugin_guard._SHELL_TOOLS, {tool for tool, _ in RUNNERS})


if __name__ == "__main__":
    unittest.main()
