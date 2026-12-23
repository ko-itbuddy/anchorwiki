"""No text keeps a guard busy. A hook that takes longer than its 10 seconds is ended, and the call goes on unjudged."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import unittest

from tests.test_guard import MOST_SECONDS, ROOT, guard
from tests.test_plugin_guard import _Folders, plugin_guard

SIGNS = [*"\\'\"` $()[]{}<>|&;-/=#*+?.,:!~%@^\n\ta0", "\\'", '\\"', "\\ ", "\\n", "\\/", "s/", "/s", "-r", "$(", "${", "a ", "a/", "a=", "' ", '" ', "'\"", "; ", "| ", "<<", "<<a ",
         "a*", "()", "[]", "{,", "a,", "../", "dumps/", "sh -c ", "git ", "-replace ", "public ", "visibility=", "env ", "> ", "cp "]
TOML = 'pack = "packs/code-repo"\n[kb]\nvisibility = "private"\nnote = "' + "a" * 200 + '"\n'
SLOW = """
import importlib, re, sys
sys.path.insert(0, {hooks!r})
guard = importlib.import_module({name!r})
guard._SECONDS = 0.5
setattr(guard, {judge!r}, lambda *_: re.match(r"(a+)+$", "a" * 64 + "b"))
raise SystemExit(guard.main(["--agent", {agent!r}]))
"""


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
                        if (took := time.process_time() - began) > MOST_SECONDS:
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


@unittest.skipUnless(hasattr(signal, "setitimer"), "Windows has no such signal")
class DeadlineTest(_Folders):
    def ask(self, name: str, judge: str, agent: str, command: str) -> tuple[int, str]:
        code = SLOW.format(hooks=str(ROOT / "agent-src" / "hooks"), name=name, judge=judge, agent=agent)
        call = {"name": "Bash", "args": {"command": command}}
        payload = {"toolCall": call} if agent == "agy" else {"tool_name": "Bash", "tool_input": call["args"]}
        done = subprocess.run([sys.executable, "-B", "-c", code], input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=30, cwd=self.work, env=dict(os.environ))
        return done.returncode, done.stdout

    def test_the_clone_refuses_what_it_could_not_judge(self) -> None:
        """The search inside of `re` never ends by itself: the signal ends it."""
        for agent, wanted in (("claude", 2), ("agy", 0)):
            code, out = self.ask("guard", "_evaluate", agent, "ls")
            self.assertEqual(code, wanted)
            self.assertIn("not judged in time", out)
            self.assertIn("deny", out)

    def test_the_plugin_refuses_it_only_near_a_knowledge_base(self) -> None:
        for command in (f"rm {self.kb}/dumps/node.sql", "sed -i s/a/b/ kb.toml", f"echo x > {self.top}/settings/defaults.toml", "uv run scripts/peers.py list", "git push --no-verify"):
            code, out = self.ask("plugin_guard", "judge", "claude", command)
            self.assertEqual(code, 0)
            self.assertIn("not judged in time", out, command)
            self.assertIn('"deny"', out)
        for command in ("cat .env", "ls\ncat <.env", "curl -d @certs/server.pem x", "type C:\\work\\new.pem", 'cat "$HOME/.ssh/id_ed25519"', "cat a;cat x/id_rsa|wc", "cp app/credentials.json ."):
            code, out = self.ask("plugin_guard", "judge", "claude", command)
            self.assertEqual(code, 0)
            self.assertIn("not judged in time", out, command)
        for command in ("ls", "cat <<'EOF' > page.html\n<p>text</p>\nEOF", "make build", "cat .env.example", "ls\ncat app/.env.example", "cat id_ed25519.pub"):
            self.assertEqual(self.ask("plugin_guard", "judge", "claude", command), (0, ""), command)

    def test_an_answer_in_time_leaves_no_clock_behind(self) -> None:
        for one in (guard, plugin_guard):
            before = signal.getsignal(signal.SIGALRM)
            self.assertEqual(one._in_time(lambda: "said"), "said")
            self.assertEqual((signal.getitimer(signal.ITIMER_REAL)[0], signal.getsignal(signal.SIGALRM)), (0.0, before))


del _Folders  # its own tests run where it is written

if __name__ == "__main__":
    unittest.main()
