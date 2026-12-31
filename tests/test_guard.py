"""Tests for agent-src/hooks/guard.py across Claude, Codex, and Antigravity adapters."""

from __future__ import annotations

import importlib.util
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from tests.effort import steps  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "agent-src" / "hooks" / "guard.py"

_spec = importlib.util.spec_from_file_location("guard", GUARD)
assert _spec and _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def _run_guard(agent: str, payload: str | dict[str, object]) -> tuple[int, str, str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    cp = subprocess.run(
        [sys.executable, str(GUARD), "--agent", agent],
        input=raw,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return cp.returncode, cp.stdout, cp.stderr


def _payload(agent: str, tool: str, args: dict[str, object]) -> dict[str, object]:
    if agent == "agy":
        return {"toolCall": {"name": tool, "args": args}}
    return {"tool_name": tool, "tool_input": args}


class TestGuard(unittest.TestCase):
    def _assert_blocked(self, agent: str, payload: str | dict[str, object]) -> None:
        rc, out, err = _run_guard(agent, payload)
        if agent == "agy":
            self.assertEqual(rc, 0, f"agy must always exit 0, got {rc} stderr={err}")
            data = json.loads(out)
            self.assertEqual(data["decision"], "deny", out)
            self.assertTrue(data.get("reason"))
        else:
            self.assertEqual(rc, 2, f"{agent} must exit 2 on block, got {rc} out={out}")
            data = json.loads(out)
            self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")

    def _assert_allowed(self, agent: str, payload: dict[str, object]) -> None:
        rc, out, err = _run_guard(agent, payload)
        self.assertEqual(rc, 0, f"{agent} should allow: rc={rc} out={out} err={err}")
        if agent == "agy":
            self.assertEqual(json.loads(out)["decision"], "allow")

    def test_blocks_dump_writes_all_agents(self) -> None:
        for agent in ("claude", "codex", "agy"):
            with self.subTest(agent=agent):
                wtool = "write_file" if agent == "agy" else "Write"
                pkey = "Path" if agent == "agy" else "file_path"
                self._assert_blocked(agent, _payload(agent, wtool, {pkey: "examples/shop/kb/dumps/node.sql"}))
                self._assert_blocked(agent, _payload(agent, wtool, {pkey: "examples/shop/kb/dumps/node/0a.sql"}))
                self._assert_blocked(agent, _payload(agent, wtool, {pkey: "kb/kb.db"}))
                self._assert_blocked(agent, _payload(agent, wtool, {pkey: "packs/code-repo/migrations/0001_init.toml"}))

                stool = "run_command" if agent == "agy" else "Bash"
                ckey = "CommandLine" if agent == "agy" else "command"
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "echo bad >> kb/dumps/node.sql"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "sed -i s/a/b/ kb/dumps/node/0a.sql"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "rm -r kb/dumps/node"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "rm kb/kb.db"}))

    def test_a_refused_write_names_what_met_and_a_read_alone_passes(self) -> None:
        for command, write, place in (
            ("git pull --ff-only; cat team/kb/.gitignore 2>/dev/null; git check-ignore -v kb.db", "2>/dev/null;", "kb.db"),
            ("git rm -r --cached --ignore-unmatch .state kb.db 'kb.db-*'", "rm", "kb.db"),
            ("sed -i s/a/b/ kb/dumps/node.sql", "-i", "kb/dumps/node.sql"),
            ("head -3 kb/dumps/node.sql 2>&1", "2>&1", "kb/dumps/node.sql"),
        ):
            with self.subTest(command=command):
                rc, _, err = _run_guard("claude", _payload("claude", "Bash", {"command": command}))
                self.assertEqual(rc, 2)
                self.assertIn(f"`{write}` counts as a write and `{place}` stands in the same command", err)
                self.assertIn("Nothing of this command ran", err)
        for command in ("git pull --ff-only", "head -3 kb/dumps/node.sql", "git check-ignore -v kb.db", "ls nothing 2>/dev/null"):
            with self.subTest(command=command):
                self.assertEqual(_run_guard("claude", _payload("claude", "Bash", {"command": command}))[0], 0)

    def test_blocks_secret_reads_and_allows_config_toml_all_agents(self) -> None:
        for agent in ("claude", "codex", "agy"):
            with self.subTest(agent=agent):
                rtool = "read_file" if agent == "agy" else "Read"
                pkey = "Path" if agent == "agy" else "file_path"
                stool = "run_command" if agent == "agy" else "Bash"
                ckey = "CommandLine" if agent == "agy" else "command"

                self._assert_blocked(agent, _payload(agent, rtool, {pkey: ".env"}))
                self._assert_blocked(agent, _payload(agent, rtool, {pkey: "keys/server.pem"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "cat .env"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "head id_ed25519"}))

                # Allowed non-secret config & .env.example
                self._assert_allowed(agent, _payload(agent, rtool, {pkey: "kb/kb.toml"}))
                self._assert_allowed(agent, _payload(agent, rtool, {pkey: "packs/code-repo/types.toml"}))
                self._assert_allowed(agent, _payload(agent, rtool, {pkey: "pyproject.toml"}))
                self._assert_allowed(agent, _payload(agent, rtool, {pkey: ".env.example"}))

                # Paired exclusion-glob test: excluding .env* is allowed, reading/searching .env* is blocked.
                self._assert_allowed(agent, _payload(agent, stool, {ckey: "rg 환불 -g '!.env*'"}))
                self._assert_allowed(agent, _payload(agent, stool, {ckey: "grep -rn 환불 --exclude '.env*' ."}))
                self._assert_allowed(agent, _payload(agent, stool, {ckey: "grep -rn 환불 --exclude=.env* ."}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "cat .env*"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "grep 환불 .env*"}))
                self._assert_blocked(agent, _payload(agent, stool, {ckey: "rg -g '.env*' 환불"}))

    def test_blocks_a_verdict_in_a_persons_name_all_agents(self) -> None:
        add = "review.py add --kb kb --row-key 'edge:a|calls|b' --verdict pass --reason 'read a.py:3'"
        blocked = (
            f"uv run scripts/{add} --by-person",
            f"uv run scripts/{add} --by",  # argparse accepts a shortened option
            "uv run scripts/review.py add --by-person \\\n  --row-key 'node:x' --verdict pass --reason ok",
            f"script -q /dev/null uv run scripts/{add} --by-person",
            "gye review add --row-key 'node:x' --verdict pass --reason ok --by-person",
            "uv run scripts/import_items.py old.json --apply --with-reviews --kb kb",
            "yes | gye import_items old.json --apply --w --kb kb",
        )
        allowed = (
            f"uv run scripts/{add}",
            "uv run scripts/review.py add --row-key 'node:x' --verdict pass --reason 'found with --base /api'",
            "uv run scripts/review.py next --filled --kb kb",
            "grep -n -- --by-person scripts/review.py",
            "uv run scripts/import_items.py old.json --apply --kb kb",
        )
        for agent, tool, key in (("claude", "Bash", "command"), ("codex", "Bash", "command"), ("agy", "run_command", "CommandLine")):
            for cmd in blocked:
                with self.subTest(agent=agent, blocked=cmd):
                    self._assert_blocked(agent, _payload(agent, tool, {key: cmd}))
            for cmd in allowed:
                with self.subTest(agent=agent, allowed=cmd):
                    self._assert_allowed(agent, _payload(agent, tool, {key: cmd}))

    def test_only_the_user_accepts_what_a_kb_may_read(self) -> None:
        run = "uv run scripts/trust.py --kb kb"
        blocked = (
            run, f"cd x && {run}", f"yes | {run}", f"script -q /dev/null {run}", f"bash -lc '{run}'", "gye trust --kb kb",
            "uv run \\\n scripts/trust.py --remove /x", "python3 scripts/trust.py", "python3 -m scripts.trust --kb kb", "uv run python -Im scripts.trust", "python3 -mscripts.trust", "./scripts/trust.py", "uv run scripts/gye.py trust",
        )
        allowed = (
            "cat scripts/trust.py", "grep -n yes scripts/trust.py", "git diff scripts/trust.py", "uv run scripts/check.py --kb trust",
            "uv run python -m unittest tests.test_trust", "python3 -m py_compile gungye_wiki/adapters/vcs/trust.py", "gye check --kb kb",
        )
        for agent, tool, key in (("claude", "Bash", "command"), ("codex", "Bash", "command"), ("agy", "run_command", "CommandLine")):
            for cmd in blocked:
                with self.subTest(agent=agent, blocked=cmd):
                    self._assert_blocked(agent, _payload(agent, tool, {key: cmd}))
            for cmd in allowed:
                with self.subTest(agent=agent, allowed=cmd):
                    self._assert_allowed(agent, _payload(agent, tool, {key: cmd}))

    def test_the_arguments_that_may_declare_a_kb_public_are_written_out(self) -> None:
        for cmd in (
            'A="--visibility public"; uv run scripts/split.py --apply f.md --to ../part $A', "uv run scripts/peers.py name ${A} --kb kb",
            "uv run scripts/init.py --pack p $(cat words)",
        ):
            with self.subTest(cmd):
                self._assert_blocked("claude", _payload("claude", "Bash", {"command": cmd}))
        for cmd in ("uv run scripts/split.py --row 'costs 5 $ a day' --out f.md --kb kb", "echo $A; uv run scripts/peers.py list"):
            with self.subTest(cmd):
                self._assert_allowed("claude", _payload("claude", "Bash", {"command": cmd}))

    def test_only_a_person_declares_a_kb_public_or_pushes_unchecked(self) -> None:
        for cmd in (
            "uv run scripts/peers.py name --visibility public --kb kb",
            "uv run scripts/peers.py name --visibility=public",
            "uv run scripts/peers.py name --vis 'public'",
            "uv run scripts/init.py --pack p --visibility \\\n public",
            "uv run scripts/split.py --apply f.md --to ../part --visibility public",
            'uv run scripts/peers.py name --visibility "$(echo public)"', "uv run scripts/init.py --pack p --visibility=pub\\lic",
            "cd x && python -m scripts.peers name --visibility public",
            "gye peers name --visibility public",
            "uv run scripts\\peers.py name --visibility public",
            "bash -lc 'uv run scripts/peers.py name --visibility public'",
            "bash <<'EOF'\ngit push --no-verify\nEOF",
            "git push --no-verify",
            "git -C ../team-wiki push origin main --no-verify",
            "true; X=1 git push --no-veri origin",
            "git -c core.hooksPath=/dev/null push",
            "echo \"$(git push --no-verify)\"",
            "uv run scripts/push_check.py --off --kb kb",
            "gye push_check --all --off",
            "gye push_check --not-public https://git.example.invalid/a",
            "uv run scripts/push_check.py --not-public=https://git.example.invalid/a",
            "sed -i 's/private/public/' kb/kb.toml",
            "echo 'visibility = \"public\"' >> kb/kb.toml",
            "cat > kb/kb.toml <<EOF\n[kb]\nvisibility = \"public\"\nEOF",
            "echo 'not-public x' >> ~/.config/gungye-wiki/push-check.txt",
            "cp x ~/.config/gungye-wiki/push-check.txt",
            "mv /tmp/x ~/.config/gungye-wiki/push-check.txt",
            "ln -sf /tmp/x '/home/a b/.config/gungye-wiki/push-check.txt'",
            "cp /tmp/push-check.txt ~/.config/gungye-wiki/",
            "echo '{}' > ~/.config/gungye-wiki/lesson-places.json",
            "echo '{}' > ~/.config/gungye-wiki/lesson-places-apart.json",
            "rm ~/.config/gungye-wiki/push-check.txt",
            "dd if=x of=/h/.config/gungye-wiki/push-check.txt",
            "install -m 600 x ~/.config/gungye-wiki/push-check.txt",
            "rsync x ~/.config/gungye-wiki/push-check.txt",
            "sed -i '' 's/a/b/' ~/.config/gungye-wiki/push-check.txt",
            "echo x | tee -a ~/.config/gungye-wiki/push-check.txt",
            "python3 -c \"open('/h/.config/gungye-wiki/push-check.txt', 'a').write('off x')\"",
            "bash -c 'cp x ~/.config/gungye-wiki/push-check.txt'",
            "env cp x ~/.config/gungye-wiki/push-check.txt",
            "sudo -u root cp x ~/.config/gungye-wiki/push-check.txt",
            "X=1 env -u Y Z=2 nice -n 5 /bin/mv x ~/.config/gungye-wiki/push-check.txt",
            "echo x | sudo tee -a ~/.config/gungye-wiki/push-check.txt",
            "sudo sed -i 's/a/b/' ~/.config/gungye-wiki/push-check.txt",
            "command rm .git/hooks/pre-push",
            "echo 'visibility = \"public\"' | sudo tee -a kb/kb.toml",
            "sudo git push --no-verify origin mv",
            "install -m 755 x .git/hooks/pre-push",
            "rm -f ../team-wiki/.git/hooks/pre-push", r"rm D:\team-wiki\.git\hooks\pre-push",
            "mv .git/hooks/pre-push /tmp/x",
            "chmod -x .git/hooks/pre-push",
            "cd x; rm .git/gungye-wiki-pre-push",
            "echo 'exit 0' > .git/hooks/pre-push",
            "git config core.hooksPath /dev/null",
            "git -C x config --local core.hookspath none",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git push",
        ):
            with self.subTest(cmd=cmd):
                self._assert_blocked("claude", _payload("claude", "Bash", {"command": cmd}))
        self._assert_blocked("agy", _payload("agy", "run_command", {"CommandLine": "git push --no-verify"}))
        self._assert_blocked("codex", _payload("codex", "shell", {"command": "git push --no-verify"}))

    def test_talking_about_it_is_no_push(self) -> None:
        for cmd in (
            "git commit -m 'docs: git push --no-verify goes past the check'",
            "git commit -m \"scripts/peers.py name --visibility public asks; push_check.py --off too\"",
            "git commit -F - <<'EOF'\nfix: the hook\n\ngit push --no-verify\nuv run scripts/peers.py name --visibility public\nEOF",
            "git commit --no-verify -m x && git push",
            "git push -u origin main  # not with --no-verify",
            "grep -rn 'git push --no-verify' docs",
            "rg -- '--visibility public' scripts/peers.py",
            "cat scripts/push_check.py",
            "echo git push --no-verify",
            "uv run scripts/record.py fact --text 'peers.py --visibility public'",
            "uv run scripts/peers.py name --name public --visibility private",
            "uv run scripts/push_check.py --on --kb kb",
            "uv run scripts/push_check.py --status",
            "grep public kb/kb.toml > out.txt",
            "uv run scripts/peers.py list; echo \"it's",
            "cat .git/hooks/pre-push; ls -l .git/hooks/pre-push",
            "cat ~/.config/gungye-wiki/push-check.txt && grep off ~/.config/gungye-wiki/push-check.txt",
            "bash -c 'cat ~/.config/gungye-wiki/push-check.txt'",
            "sudo cat ~/.config/gungye-wiki/push-check.txt && env X=1 ls .git/hooks/pre-push",
            "env cp docs/a.md /tmp/x",
            "git commit -m 'docs: what stands in push-check.txt'",
            "uv run scripts/record.py fact --text 'the answers lie in push-check.txt of the user'",
            "cp docs/push-check.md /tmp/x",
            "git config --get core.hooksPath",
            "git config core.hooksPath",
            "rm hooks/pre-push.bak && chmod +x .husky/pre-push",
            "sed -i 's/a/b/' kb/kb.toml && ls public/",
            "bash -c \"sh -c 'git status'\"",
        ):
            with self.subTest(cmd=cmd):
                self._assert_allowed("claude", _payload("claude", "Bash", {"command": cmd}))

    def test_commands_inside_of_commands_do_not_explode(self) -> None:
        """A text twice as long takes about twice the steps."""
        def took(cmd: str) -> int:
            return steps(lambda: guard._evaluate("Bash", {"command": cmd}))

        nested = ["git push --no-verify"]
        while len(nested[-1]) <= 12_000:
            nested.append("bash -c '" + nested[-1].replace("'", "'\\''") + "'")
        repeated = (("", "bash -c ", "x", 1500), ("bash -c '", "bash -c ", "x'", 1500), ("", "eval ", "x", 2400), ("", '"$(', "", 4000), ("", "$(", "", 6000), ("", "x<<E ", "", 2400))
        for short, long in (*((a + b * n + c, a + b * 2 * n + c) for a, b, c, n in repeated), (nested[-2], nested[-1])):
            with self.subTest(cmd=short[:40]):
                first, second = took(short), took(long)
                self.assertLess(second, 3 * len(long) / len(short) * first + 1000, f"{first} steps, then {second}")
        self.assertIn("too deep", guard._evaluate("Bash", {"command": '"$(' * 40 + "x"}))

    def test_an_edit_is_judged_by_the_file_it_leaves(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            toml = Path(folder) / "kb.toml"
            toml.write_text('[kb]\nvisibility = "private"\na = 1\n', encoding="utf-8")
            edit = {"file_path": str(toml), "old_string": "private", "new_string": "public"}
            self._assert_blocked("claude", _payload("claude", "Edit", edit))
            self._assert_allowed("claude", _payload("claude", "Edit", {**edit, "old_string": "a = 1", "new_string": "a = 1  # public"}))
            toml.write_text('[kb]\nvisibility = "public"\na = 1\n', encoding="utf-8")  # a person did
            self._assert_allowed("claude", _payload("claude", "Write", {"file_path": str(toml), "content": '[kb]\nvisibility = "public"\na = 2\n'}))

    def test_a_write_tool_does_not_declare_a_kb_public(self) -> None:
        patch = '*** Begin Patch\n*** Update File: kb/kb.toml\n@@\n-visibility = "private"\n+visibility = "public"\n*** End Patch'
        for tool, args in (
            ("Write", {"file_path": "kb/kb.toml", "content": '[kb]\nvisibility = "public"\n'}),
            ("Edit", {"file_path": "/a/kb/kb.toml", "old_string": "private", "new_string": "public"}),
            ("MultiEdit", {"file_path": "kb/kb.toml", "edits": [{"old_string": "a", "new_string": 'visibility = "public"'}]}),
            ("apply_patch", {"patch": patch}),
            ("apply_patch", {"input": patch}),
            ("Write", {"file_path": "/h/.config/gungye-wiki/push-check.txt", "content": "not-public x"}),
            ("Write", {"file_path": "/a/.git/hooks/pre-push", "content": "exit 0"}),
            ("Edit", {"file_path": "/a/.git/gungye-wiki-pre-push", "old_string": "3", "new_string": "9"}),
        ):
            with self.subTest(tool=tool, args=args):
                self._assert_blocked("claude", _payload("claude", tool, args))
        for tool, args in (
            ("Edit", {"file_path": "kb/kb.toml", "old_string": 'visibility = "private"\na = 1', "new_string": 'visibility = "private"\na = 2'}),
            ("Write", {"file_path": "docs/reference.md", "content": 'kb.toml: visibility = "public"'}),
            ("Write", {"file_path": "kb/kb.toml", "content": '# not public\n[kb]\nvisibility = "private"\n'}),
            ("Write", {"file_path": "/a/.husky/pre-push", "content": "npm test"}),
            ("apply_patch", {"patch": patch.replace("kb/kb.toml", "docs/a.md")}),
        ):
            with self.subTest(tool=tool, args=args):
                self._assert_allowed("claude", _payload("claude", tool, args))

    def test_allows_gateway_calls_all_agents(self) -> None:
        for agent in ("claude", "codex", "agy"):
            with self.subTest(agent=agent):
                stool = "run_command" if agent == "agy" else "Bash"
                ckey = "CommandLine" if agent == "agy" else "command"
                self._assert_allowed(
                    agent,
                    _payload(agent, stool, {ckey: "uv run scripts/record.py node --kb kb --json '{}'"}),
                )
                for words in ("--review", "--row a --add 'x; y'", "--judge verdicts.json 2>&1 | tail -3"):
                    self._assert_allowed(agent, _payload(agent, stool, {ckey: f"uv run scripts/words.py --kb kb {words}"}))
                self._assert_allowed(
                    agent,
                    _payload(agent, stool, {ckey: "uv run scripts/check.py --kb examples/shop/kb"}),
                )
                self._assert_allowed(
                    agent,
                    _payload(agent, stool, {ckey: "uv run scripts/design_unit.py parse-url 'https://www.figma.com/design/Abc/App?node-id=1-2'"}),
                )

    def test_no_script_opens_the_way_to_a_secret_file(self) -> None:
        scripts = sorted(f.name for f in (ROOT / "scripts").glob("[a-z]*.py"))
        self.assertGreater(len(scripts), 20)
        env, key = ".env", "server.pem"
        after = (f"> {env}", f">{env}", f"2>'{env}'", f"> app/{env}", f"> {env}.local", f"&& cp {env} /tmp/x", f"; cp {env}; ls",
                 f"&& cat {env}", f"> {key}", f"> '{key}'", "&& cp keys/id_ed25519 /tmp/x", "&& mv .netrc /tmp/x", f"&& cat {key}",
                 "> kb/dumps/node.sql")
        for script in scripts:
            for tail in after:
                command = f"uv run scripts/{script} --kb kb {tail}"
                with self.subTest(command=command):
                    self.assertTrue(guard._evaluate("Bash", {"command": command}))
            if script == "trust.py":
                continue  # a person runs it; the guard refuses it whatever follows
            for tail in ("", "> /tmp/log 2>&1", f"> {env}.example", "2>&1 | tail -3"):
                command = f"uv run scripts/{script} --kb kb {tail}"
                with self.subTest(command=command):
                    self.assertIsNone(guard._evaluate("Bash", {"command": command}))

    def test_a_secret_file_is_guarded_in_every_spelling_all_agents(self) -> None:
        for agent in ("claude", "codex", "agy"):
            tool, key = ("run_command", "CommandLine") if agent == "agy" else ("Bash", "command")
            for command in ("echo x >.env", "echo x > '.env'", 'cp ".env" /tmp/x', "echo x > server.pem",
                            "uv run scripts/record.py node --kb kb --json '{}' > .env"):
                with self.subTest(agent=agent, command=command):
                    self._assert_blocked(agent, _payload(agent, tool, {key: command}))
            for command in ("uv run scripts/record.py node --kb kb --json '{\"summary\": \"the secret -> a header\"}'",
                            "cp .env.example /tmp/x", "grep -rn x --exclude '.env*' . > /tmp/found", "cp src/environment.ts /tmp/x", "rm -r build && echo keys"):
                with self.subTest(agent=agent, command=command):
                    self._assert_allowed(agent, _payload(agent, tool, {key: command}))

    def test_fails_closed_on_bad_input_all_agents(self) -> None:
        for agent in ("claude", "codex", "agy"):
            with self.subTest(agent=agent):
                self._assert_blocked(agent, "")
                self._assert_blocked(agent, "{not valid json")


class InnerShellTest(unittest.TestCase):
    """A command inside of a command is judged as if it stood alone; talking about one is not."""

    KEYS = "." + "env"

    def refused(self, line: str) -> bool:
        return bool(guard._evaluate("Bash", {"command": line}))

    def test_what_an_inner_shell_reads(self) -> None:
        for inner in (f"cat {self.KEYS}", f"cat ./app/{self.KEYS}", f"cat {self.KEYS}; ls", f"ls; head -3 {self.KEYS}", f"cat<{self.KEYS}", "cat id_" + "rsa"):
            for line in (
                f"bash -c '{inner}'", f'sh -c "{inner}"', f"bash -lc '{inner}'", f"zsh -ic '{inner}'", f"bash -cx '{inner}'", f"bash -c -e '{inner}'",
                f"bash -c '{inner}' name", f"/bin/sh -c '{inner}'", f"sudo -u x bash -o pipefail -c '{inner}'", f"env A=1 sh -c '{inner}'",
                f"find . -exec sh -c '{inner}' \\;", f"ls && bash -c '{inner}'", f"eval '{inner}'", f"eval \"{inner}\"", f"command eval '{inner}'",
                f"bash <<< '{inner}'", f"bash <<'E'\n{inner}\nE", f"echo \"$({inner})\"", f"echo \"`{inner}`\"", f"bash -c \"bash -c '{inner}'\"",
                f"pwsh -Command '{inner}'",
            ):
                with self.subTest(line):
                    self.assertTrue(self.refused(line))

    def test_what_only_talks_about_it(self) -> None:
        for line in (
            f"git commit -m 'fix: do not cat {self.KEYS}'", f'git commit -m "docs: bash -c reads {self.KEYS} never"', f"echo 'cat {self.KEYS} is refused'",
            "bash -c 'ls -l; git status'", "bash -c 'cat README.md' name", "eval 'cat notes.md'", f"bash -c 'cat {self.KEYS}.example'", "bash <<< 'cat a.md'",
            "sh run.sh --all", "echo \"$(cat a.md)\"", "man bash", f"bash -c \"git commit -m 'fix: do not cat {self.KEYS}'\"",
            "for f in *.md; do bash -c 'wc -l \"$1\"' _ \"$f\"; done", "python3 -c 'print(1)'",
        ):
            with self.subTest(line):
                self.assertFalse(self.refused(line))

    def test_too_deep_is_refused(self) -> None:
        line = "ls"
        for depth in range(9):
            line = f"bash -c {shlex.quote(line)}"
            if depth < 4:
                self.assertFalse(self.refused(line), depth)
        self.assertTrue(self.refused(line))


if __name__ == "__main__":
    unittest.main()
