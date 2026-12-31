"""Shell grammar parsing in the hooks that guard terminal commands."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.accepted_lines import STORE_NAME
from tests.test_guard import guard
from tests.test_plugin_guard import OURS, ROOT, _Folders, plugin_guard


class ShellGrammarGuardTest(_Folders):
    def both(self, text: str, tool: str = "Bash") -> list[bool]:
        given = {"command": text}
        root = str(self.kb)

        def verdicts() -> tuple[str | None, str | None]:
            return (guard._evaluate(tool, given) or guard._as_the_plugin(tool, given, root),
                    plugin_guard.judge(tool, given, root))

        observed = verdicts()
        with mock.patch.dict(sys.modules, {"gungye_wiki_rs": None}):
            self.assertEqual(verdicts(), observed)
        return [bool(verdict) for verdict in observed]

    def test_passive_memo_and_nested_programs(self) -> None:
        call = f"uv run {OURS}/trust.py --accept-line code:module.py:1 --kb ."
        for shell in ("bash", "sh", "zsh"):
            with self.subTest(shell=shell):
                self.assertEqual(self.both(f"{shell} -c \"sh -c '{call}'\""), [True, True])
                self.assertEqual(self.both(f"{shell} -c \"printf '%s' '{call}'\""), [False, False])

    def test_unfamiliar_syntax_with_no_protected_target(self) -> None:
        for text in ("bash -c 'echo \"'", "echo '", "echo ok >", "echo $(date", "echo ok &&", "fish -c 'printf hello'"):
            with self.subTest(text=text):
                self.assertEqual(self.both(text), [False, False])

    def test_unfamiliar_syntax_with_protected_target(self) -> None:
        for text in (f"cat '{STORE_NAME}", f"fish -c 'cat {STORE_NAME}'",
                     f"fish --command 'cat {STORE_NAME}'", "bash -c 'echo x > dumps/node.sql ('"):
            with self.subTest(text=text):
                self.assertEqual(self.both(text), [True, True])

    def test_accepted_lines_store_requires_a_person(self) -> None:
        for text in (f"cat {STORE_NAME}", f"printf item > {STORE_NAME}", f"cat < {STORE_NAME}"):
            self.assertEqual(self.both(text), [True, True])
        self.assertEqual(self.both(f"Get-Content {STORE_NAME}", "PowerShell"), [True, True])
        self.assertEqual(self.both(f"cmd /c type {STORE_NAME}"), [True, True])
        for tool in ("Read", "Write"):
            given = {"file_path": STORE_NAME}
            self.assertTrue(guard._evaluate(tool, given))
            self.assertTrue(plugin_guard.judge(tool, given, str(self.kb)))

    def test_incomplete_shell_list_with_a_protected_target(self) -> None:
        for operator in ("&&", "||", "|"):
            with self.subTest(operator=operator):
                self.assertEqual(self.both(f"printf '%s' {STORE_NAME} {operator}"), [True, True])
        self.assertEqual(self.both(f"printf '%s' {STORE_NAME} &&\nprintf done"), [False, False])


class HookSizeTest(unittest.TestCase):
    def test_each_hook_function_is_at_most_100_lines(self) -> None:
        hooks = ROOT / "agent-src" / "hooks"
        for file in ("guard.py", "plugin_guard.py"):
            tree = ast.parse(Path(hooks, file).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    with self.subTest(file=file, function=node.name):
                        self.assertIsNotNone(node.end_lineno)
                        self.assertLessEqual((node.end_lineno or 0) - node.lineno + 1, 100)
