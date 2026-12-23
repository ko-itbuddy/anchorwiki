"""No text keeps a guard busy. A hook that takes longer than its 10 seconds is ended, and the call goes on unjudged."""

from __future__ import annotations

import time
import unittest

from tests.test_guard import guard
from tests.test_plugin_guard import _Folders, plugin_guard

SIGNS = [*"\\'\"` $()[]{}<>|&;-/=#*+?.,:!~%@^\n\ta0", "\\'", '\\"', "\\ ", "\\n", "\\/", "s/", "/s", "-r", "$(", "${", "a ", "a/", "a=", "' ", '" ', "'\"", "; ", "| ", "<<", "<<a ",
         "a*", "()", "[]", "{,", "a,", "../", "dumps/", "sh -c ", "git ", "-replace ", "public ", "visibility=", "env ", "> ", "cp "]
TOML = 'pack = "packs/code-repo"\n[kb]\nvisibility = "private"\nnote = "' + "a" * 200 + '"\n'


class LongRunsTest(_Folders):
    def sweep(self, signs: list[str]) -> None:
        toml = self.kb / "kb.toml"
        toml.write_text(TOML, encoding="utf-8")
        slow = []
        for sign in signs:
            for size in (50, 2000, 50_000):
                run = (sign * size)[: max(size, len(sign))]
                for tool, given in (
                    *((tool, {"command": line}) for tool in ("Bash", "PowerShell") for line in (f"cat {toml} {run}", f"echo {run} > {self.kb}/a.md")),
                    ("Bash", {"command": f"sed -i 's/{run}/x/' {toml}"}), ("Bash", {"command": f"sed -i 's/x/{run}' {toml}"}), ("Bash", {"command": f"sed -i -E 's/{run}' {toml}"}),
                    ("PowerShell", {"command": f"(Get-Content {toml}) -replace '{run}', 'x' | Set-Content {toml}"}),
                    ("Edit", {"file_path": str(toml), "old_string": "private", "new_string": run}), ("Write", {"file_path": str(toml), "content": TOML + run}),
                ):
                    for name, ask in (("clone", guard._evaluate), ("plugin", lambda *call: plugin_guard.judge(*call, str(self.kb)))):
                        began = time.process_time()
                        ask(tool, given)
                        if (took := time.process_time() - began) > 2:
                            slow.append((round(took, 1), name, tool, sign, size))
        self.assertEqual(slow, [])

    def test_signs(self) -> None:
        self.sweep(SIGNS[::2])

    def test_other_signs(self) -> None:
        self.sweep(SIGNS[1::2])

    def test_what_no_system_opens_hides_nothing_else_in_the_line(self) -> None:
        for word in ("a" * 300, "a/" * 3000):
            for ask in (guard._evaluate, lambda *call: plugin_guard.judge(*call, str(self.kb))):
                self.assertTrue(ask("Bash", {"command": f"rm {word} {self.kb}/dumps/node.sql"}))


del _Folders  # its own tests run where it is written

if __name__ == "__main__":
    unittest.main()
