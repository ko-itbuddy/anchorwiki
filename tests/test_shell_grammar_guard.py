from __future__ import annotations

import unittest

from kagkit.adapters.accepted_lines import STORE_NAME
from tests.test_guard import guard
from tests.test_plugin_guard import OURS, _Folders, plugin_guard


class ShellGrammarGuardTest(_Folders):
    def both(self, text: str, tool: str = "Bash") -> list[bool]:
        given = {"command": text}
        root = str(self.kb)
        return [bool(guard._evaluate(tool, given) or guard._as_the_plugin(tool, given, root)),
                bool(plugin_guard.judge(tool, given, root))]

    def test_passive_memo_and_nested_programs(self) -> None:
        call = f"uv run {OURS}/trust.py --accept-line code:module.py:1 --kb ."
        for shell in ("bash", "sh", "zsh"):
            with self.subTest(shell=shell):
                self.assertEqual(self.both(f"{shell} -c \"sh -c '{call}'\""), [True, True])
                self.assertEqual(self.both(f"{shell} -c \"printf '%s' '{call}'\""), [False, False])

    def test_unfamiliar_syntax_with_no_protected_target(self) -> None:
        for text in ("bash -c 'echo \"'", "echo '", "echo ok >", "echo $(date", "fish -c 'printf hello'"):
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
        for tool in ("Read", "Write"):
            given = {"file_path": STORE_NAME}
            self.assertTrue(guard._evaluate(tool, given))
            self.assertTrue(plugin_guard.judge(tool, given, str(self.kb)))
