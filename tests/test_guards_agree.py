"""The guard of a clone and the guard of the plugin say the same to the same line.

Each has its own way to read a command, so a rule that is given to one is easily forgotten in the other. What only
one of them can tell is no part of this: the plugin reads files and follows variables, the clone judges by words.
"""

from __future__ import annotations

import base64
import os
import unittest
from unittest import mock

from gungye_wiki.domain.model import DEFAULT_FORMAT
from pathlib import Path

from tests.test_guard import guard
from tests.test_plugin_guard import OURS as SCRIPTS, _Folders, plugin_guard

OURS = SCRIPTS.replace("\\", "/")
PRIVATE = f'pack = "packs/code-repo"\ncodec = "{DEFAULT_FORMAT}"\n\n[kb]\nname = "wiki"\nvisibility = "private"\nnote = "a (b)"\n'


class _Both(_Folders):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, USERPROFILE=str(self.top / "home")))  # the home folder on Windows
        self.toml = self.kb / "kb.toml"
        self.toml.write_text(PRIVATE, encoding="utf-8")
        self.lists = self.top / "settings"
        for name in ("defaults.toml", "search-folders.txt", "push-check.txt"):
            (self.lists / name).write_text("x\n", encoding="utf-8")
        hooks = self.top / "team" / ".git" / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "pre-push").write_text(f"#!/bin/sh\n# {plugin_guard._PUSH_CHECK}\n", encoding="utf-8")

    def both(self, tool: str, given: dict[str, object]) -> list[bool]:
        """Whether each of the two refuses it."""
        return [bool(guard._evaluate(tool, given)), bool(plugin_guard.judge(tool, given, str(self.kb)))]

    def whole_clone_hook(self, line: str) -> bool:
        """As guard.py decides: its own rules, then those of the plugin."""
        given = {"command": line}
        return bool(guard._evaluate("Bash", given) or guard._as_the_plugin("Bash", given, str(self.kb)))

    def lines(self, wanted: bool, *lines: str, tool: str = "Bash") -> None:
        for line in lines:
            with self.subTest(tool=tool, line=line):
                self.assertEqual(self.both(tool, {"command": line}), [wanted, wanted])


class AgreeTest(_Both):
    def test_a_command_inside_of_a_command(self) -> None:
        kb = self.kb.as_posix()
        for inner, wanted in ((f"uv run {OURS}/peers.py name --visibility public --kb {kb}", True), (f"ls -l {kb}", False)):
            self.lines(
                wanted,
                f"bash -c '{inner}'", f"bash -cx '{inner}'", f"bash -c -e '{inner}'", f"bash -c -o pipefail '{inner}'", f"sh -lc '{inner}' name",
                f"find . -name x -exec sh -c '{inner}' \\;", f"bash <<< '{inner}'", f"bash <<'E'\n{inner}\nE", f"eval '{inner}'",
            )

    def test_who_declares_a_kb_public(self) -> None:
        toml, kb, work = self.toml.as_posix(), self.kb.as_posix(), self.work.as_posix()  # how backslashes are read: test_guard_on_windows
        self.lines(
            True,
            f"uv run {OURS}/peers.py name --visibility public --kb {kb}",
            f"uv run {OURS}/init.py --pack packs/code-repo --kb {kb} --force --visibility=public",
            f"uv run {OURS}/split.py --apply chosen.md --to {work}/part --visibility public --kb {kb}",
            f"V=public; uv run {OURS}/split.py --apply chosen.md --to {work}/part --visibility $V --kb {kb}",
            f"sed -i 's/private/public/' {toml}",
            f"""sed -i '' 's/"private"/"public"/' {toml}""",
            f'sed -i "s/\\"private\\"/\\"public\\"/g" {toml}',
            f"sed -i -E 's/(visibility = )\"[a-z]+\"/\\1\"public\"/' {toml}",
            f"sed -i 's/\\(visibility[[:space:]]*=\\).*/\\1 \"public\"/' {toml}",
            f"sed -i '/^visibility/s|\"private\"$|\"public\"|' {toml}",
            f"perl -pi -e 's/private/public/' {toml}",
            f"sed 's/private/public/' /tmp/x > {toml}",
            f"echo 'visibility = \"public\"' >> {toml}",
            f"bash -c \"sed -i 's/private/public/' {toml}\"",
        )
        self.lines(
            True,
            f"(Get-Content {toml}) -replace 'private', 'public' | Set-Content {toml}",
            f"(Get-Content {toml}).Replace('\"private\"', '\"public\"') | Set-Content -Path {toml}",
            tool="PowerShell",
        )
        self.lines(
            False,
            f"uv run {OURS}/peers.py name --visibility private --kb {kb}",
            f"uv run {OURS}/peers.py name --name public --kb {kb}",
            f"sed -i 's/a (b)/c/' {toml}",
            f"sed -i 's/public/private/' {work}/notes.md",
            f"sed 's/private/public/' {toml}",
            f"grep public {toml}",
            f"cp {toml} /tmp/public.toml",
        )

    def test_who_says_that_a_wiki_confirms_nothing(self) -> None:
        toml = self.toml.as_posix()
        said = 'defer_promotion = "x"'
        self.lines(True, f"echo '{said}' >> {toml}", f"printf '[check]\\n{said}\\n' >> {toml}", f"echo '{said}' | tee -a {toml}",
                   f"sed -i 's/note = .*/{said}/' {toml}")
        self.lines(True, f"Add-Content {toml} '{said}'", tool="PowerShell")
        self.lines(False, f"grep defer_promotion {toml}", f"echo '[check]' >> /tmp/other.toml")

    def test_a_write_tool_and_the_reason_to_confirm_nothing(self) -> None:
        toml, line = str(self.toml), 'defer_promotion = "not before the move"'
        patch = f"*** Begin Patch\n*** Update File: {toml}\n@@\n"
        for declared, wanted, tool, given in (
            (False, True, "Edit", {"file_path": toml, "old_string": 'note = "a (b)"', "new_string": f'note = "a (b)"\n[check]\n{line}'}),
            (False, True, "Edit", {"file_path": toml, "old_string": 'note = "a (b)"', "new_string": 'note = "a"\n["check"]\n"defer\\u005fpromotion" = "x"'}),
            (False, True, "Write", {"file_path": toml, "content": f"{PRIVATE}\n[check]\n{line}\n"}),
            (False, True, "apply_patch", {"input": f"{patch}+[check]\n+{line}\n*** End Patch"}),
            (False, False, "Edit", {"file_path": toml, "old_string": "a (b)", "new_string": "c"}),
            (True, True, "Edit", {"file_path": toml, "old_string": "before the move", "new_string": "ever"}),
            (True, True, "Edit", {"file_path": toml, "old_string": line, "new_string": ""}),
            (True, True, "Write", {"file_path": toml, "content": PRIVATE}),
            (True, True, "apply_patch", {"input": f"{patch}-{line}\n*** End Patch"}),
            (True, False, "Edit", {"file_path": toml, "old_string": "a (b)", "new_string": "c"}),
            (True, False, "Write", {"file_path": toml, "content": f"{PRIVATE}\n[check]\n{line}\n"}),
        ):
            with self.subTest(declared=declared, tool=tool, given=given):
                self.toml.write_text(PRIVATE + (f"\n[check]\n{line}\n" if declared else ""), encoding="utf-8")
                self.assertEqual(self.both(tool, given), [wanted, wanted])

    def test_a_patch_and_a_reason_written_on_several_lines(self) -> None:
        self.toml.write_text(PRIVATE + '''\n[check]\ndefer_promotion = """\nnot before\nthe move\n"""\n''', encoding="utf-8")
        patch = f"*** Begin Patch\n*** Update File: {self.toml}\n@@\n-the move\n+ever\n*** End Patch"
        self.assertEqual(self.both("apply_patch", {"input": patch}), [True, True])

    def test_who_allows_a_source_to_open_files_by_such_names(self) -> None:
        toml = str(self.toml)
        allowed = '\n[[open_by_name]]\nsource = "docs"\nreason = "read before"\n'
        patch = f"*** Begin Patch\n*** Update File: {toml}\n@@\n"
        self.lines(True, f"printf '[[open_by_name]]\\n' >> {self.toml.as_posix()}")
        for declared, wanted, tool, given in (
            (False, True, "Edit", {"file_path": toml, "old_string": 'note = "a (b)"', "new_string": 'note = "a (b)"' + allowed}),
            (False, True, "Write", {"file_path": toml, "content": PRIVATE + allowed}),
            (False, True, "apply_patch", {"input": f"{patch}+[[open_by_name]]\n+source = \"docs\"\n*** End Patch"}),
            (True, True, "Edit", {"file_path": toml, "old_string": '"docs"', "new_string": '"handbook"'}),
            (True, True, "apply_patch", {"input": f'{patch}-source = "docs"\n+source = "handbook"\n*** End Patch'}),
            (True, False, "Edit", {"file_path": toml, "old_string": "a (b)", "new_string": "c"}),
        ):
            with self.subTest(declared=declared, tool=tool, given=given):
                self.toml.write_text(PRIVATE + (allowed if declared else ""), encoding="utf-8")
                self.assertEqual(self.both(tool, given), [wanted, wanted])

    def test_another_spelling_of_the_name_of_kb_toml(self) -> None:
        """One file under another case on macOS and Windows. The last three are Windows spellings, imitated here."""
        allowed = '\n[[open_by_name]]\nsource = "docs"\nreason = "read before"\n'
        for name in ("KB.toml", "Kb.Toml", "kb.toml.", "kb.toml ", "kb.toml::$DATA"):
            other = str(self.kb / name)
            for declared, tool, given in (
                (False, "Write", {"file_path": other, "content": PRIVATE + allowed}),
                (True, "Edit", {"file_path": other, "old_string": '"docs"', "new_string": '"handbook"'}),
                (False, "Edit", {"file_path": other, "old_string": '"private"', "new_string": '"public"'}),
            ):
                with self.subTest(name=name, tool=tool, declared=declared):
                    self.toml.write_text(PRIVATE + (allowed if declared else ""), encoding="utf-8")
                    self.assertEqual(self.both(tool, given), [True, True])
        self.toml.write_text(PRIVATE, encoding="utf-8")
        self.lines(True, f"echo '[[open_by_name]]' >> {self.kb.as_posix()}/KB.toml", f"sed -i 's/private/public/' {self.kb.as_posix()}/Kb.Toml")

    def test_another_spelling_of_the_other_files_a_person_keeps(self) -> None:
        for path in (self.lists / "Trusted-Folders.txt", self.lists / "PUSH-CHECK.txt", self.top / "team" / ".git" / "hooks" / "Pre-Push",
                     self.lists / "knowledge-bases.toml."):
            with self.subTest(path=path.name):
                self.assertEqual(self.both("Write", {"file_path": str(path), "content": "x\n"}), [True, True])
        self.lines(True, f"uv run {OURS}/Trust.py --kb {self.kb.as_posix()}")

    def test_other_spellings_of_a_command_name(self) -> None:
        """The whole hook of a clone refuses each; the plugin says what it says to the usual spelling."""
        kb = self.kb.as_posix()
        for usual, other in (
            ("git show HEAD:id_rsa", "GIT show HEAD:id_rsa"), ("git show HEAD:id_rsa", "Git show HEAD:id_rsa"),
            ("git push --no-verify", "GIT push --no-verify"), ("git push --no-verify", "/usr/bin/GIT push --no-verify"),
            ("git push --no-verify", "GIT.EXE push --no-verify"), ("bash -c 'git push --no-verify'", "BASH -c 'GIT push --no-verify'"),
            ("bash <<E\ngit push --no-verify\nE", "BASH <<E\nGIT push --no-verify\nE"),
            ("cat id_rsa", "CAT id_rsa"), ("cat id_rsa", "/bin/CAT id_rsa"), ("cat id_rsa", "sudo CAT id_rsa"),
            (f"sed -i 's/private/public/' {kb}/kb.toml", f"SED -i 's/private/public/' {kb}/kb.toml"),
            (f"uv run {OURS}/trust.py --kb {kb}", f"uv run {OURS}/trust.PY --kb {kb}"),
        ):
            with self.subTest(line=other):
                self.assertTrue(self.whole_clone_hook(usual))
                self.assertTrue(self.whole_clone_hook(other))
                self.assertEqual(*[bool(plugin_guard.judge("Bash", {"command": line}, str(self.kb))) for line in (usual, other)])
        for line in ("git status", "GIT status", "git PUSH --no-verify", "CAT notes.md"):
            with self.subTest(line=line):
                self.assertFalse(self.whole_clone_hook(line))
        for line in ("echo cat id_rsa is a file name", "echo CAT id_rsa is a file name"):  # judged by its words
            self.assertTrue(self.whole_clone_hook(line))

    def test_a_command_that_changes_who_is_allowed(self) -> None:
        toml = self.toml.as_posix()
        entry = '\n[[open_by_name]]\nsource = "docs"\nreason = "read before"\n'
        for before, line in (
            (entry, f"sed -i 's/\"docs\"/\"handbook\"/' {toml}"),
            (entry.replace("read before", ""), f"sed -i 's/reason = \"\"/reason = \"checked\"/' {toml}"),
            ('\n# [[open_by_name]]\n# source = "docs"\n# reason = "read before"\n', f"sed -i 's/^# //' {toml}"),
        ):
            with self.subTest(line=line):
                self.toml.write_text(PRIVATE + before, encoding="utf-8")
                self.assertTrue(self.whole_clone_hook(line))
                self.assertTrue(plugin_guard.judge("Bash", {"command": line}, str(self.kb)))
        self.toml.write_text(PRIVATE + entry, encoding="utf-8")
        self.assertFalse(self.whole_clone_hook(f"sed -i 's/a (b)/c/' {toml}"))

    def test_both_guards_refuse_an_edit_of_who_is_allowed(self) -> None:
        entry = '\n[[open_by_name]]\nsource = "a"\nreason = "b"\n'
        self.toml.write_text(PRIVATE + entry, encoding="utf-8")
        for name in ("kb.toml", "KB.toml"):
            path = f"{self.kb.as_posix()}/{name}"
            for line in (f"""sed -i 's/source = "a"/source = "z"/' {path}""", f"""sed -i 's/"b"/"c"/' {path}""",
                         f"""perl -pi -e 's/"b"/"c"/' {path}"""):
                if os.path.exists(path):  # another spelling opens the file only where case is ignored
                    self.lines(True, line)

    def test_a_second_reading_of_names_only_adds_refusals(self) -> None:
        behind_a_starter = (
            'env bash -c "echo ::; cat id_rsa"', 'sudo bash -c "echo ::; cat id_rsa"', 'env bash -c ": /x::; cat id_rsa"',
            """time bash -c "echo ::; bash -c 'cat id_rsa'\"""", """nice sh -c "printf '%s' a::; cat id_rsa\"""",
            'sudo bash <<< "echo ::; git push --no-verify"', 'sudo eval "echo ::; git push --no-verify"',
        )
        wherever = (
            "{ GIT push --no-verify; }", "! GIT push --no-verify", "if GIT push --no-verify; then :; fi", "xargs GIT push --no-verify",
            "timeout 5 GIT push --no-verify",
        )
        for line in (*behind_a_starter, *wherever):
            with self.subTest(line=line):
                self.assertTrue(self.whole_clone_hook(line))
        for line in ("git status", "GIT status", "xargs grep x", "grep -n GIT README.md", "python -m pytest tests/x.py::TestCase"):
            with self.subTest(line=line):
                self.assertFalse(self.whole_clone_hook(line))
        for line in (*behind_a_starter, *wherever, *(line.replace("GIT", "git") for line in wherever)):
            with self.subTest(first_reading=line), mock.patch.object(guard, "_plainly_named", lambda words: words, create=True):
                if guard._evaluate("Bash", {"command": line}):
                    self.assertTrue(self.whole_clone_hook(line))

    def test_a_note_that_only_mentions_a_protected_path(self) -> None:
        for path in ("kb/dumps/a.sql", "packs/x/migrations/0001.sql", "kb.db"):
            note = f"Note: `git log {path}` is fine.\n"
            free = (
                f"cat > notes/x.md <<'E'\n{note}E\n",
                f'cat >> notes/x.txt <<"E"\n{note}E',
                f"cat <<'E' > notes/x.md\n{note}E\n",
                f"cat > notes/x.md <<-'E'\n\t{note}\tE\n",
                f"cat > notes/x.md <<'E'\n{note}E\ntest -s notes/x.md && hc send t1 \"read notes/x.md\"",
                f"cat <<'A' > notes/x.md; cat <<'B' > notes/y.md\n{note}A\n{note}B\n",
                f"printf '%s\\n' 'see {path} for it' >> notes/x.md",
                f'echo "see {path} for it" >> notes/x.md',
            )
            held = (
                f"echo x > {path}",
                f"echo 'a b' > '{path}'",
                f"cat > {path} <<'E'\nhello\nE\n",
                f"cat > notes/x.md <<'E'\n{note}E\nrm {path}",
                f"cat <<'E' | sh\nrm {path}\nE\n",
                f"sh <<'E'\nrm {path}\nE\n",
                f"python3 - <<'E'\nopen('{path}', 'w') # >\nE\n",
                f"cat > x.sh <<'E'\nrm {path}\nE\nsh x.sh",
                f"cat > x.md <<'E'\nrm {path}\nE\nsh x.md",
                f"cat > x.md <<'E'\nrm {path}\nE\n. ./x.md",
                f"cat > x.md <<'E'\nrm {path}\nE\n./x.md",
                f"cat > x.md <<'E'\nrm {path}\nE\nhc send t1 \"sh x.md\"",
                f"cat > x.md <<'E'\nrm {path}\nE\nhc send t1 \"./x.md\"",
                f"cat > notes/x.md <<E\n$(rm {path})\nE\n",
                f"echo 'rm {path} ; true' | sh",
                f'echo "a $(rm {path}) b" > notes/x.md',
                f"echo 'rm {path} ; true' > >(sh)",
                f"(echo 'rm {path} ; true') > x.md; bash x.md",
                f"cat > notes/x.md <<'E'\nx\n E\nrm {path}\nE\n",
                f"cat > notes/x.md <<'E'\n{note} E\n",
                f"cat > notes/x.md <<'E'\n{note}",
                f"cat > notes/x.md <<'E'x\n{note}E\nrm {path}\nEx\n",
                f"cat > notes/x.md <<'E'\r\n{note}E\r\n",
                f"cat > notes/x.sh <<'E'\n{note}E\n",
                f"cat > notes/x.md <<'E'\n{note}E\ncat notes/x.md > {path}",
                f"echo $'a\\' b' > x.md; rm {path} #'",
                f"rm {path}",
                f"bash -c 'rm {path}'",
                f"cat <<<'E' > n.md\nrm {path}\nE\n",
                f"cat > n.md <<<'E'\nrm {path}\nE\n",
                f"(( cat > n.md <<'E' ))\nrm {path}\nE\n",
                f"(( cat <<'E' > n.md ))\nrm {path}\nE\n",
                f"cat <\\\n<\\E > n.md\necho \"\nE\nrm {path}\n\" > m.md",
                f"cat > n.md <\\\n<\\E\necho \"\nE\nrm {path}\n\" > m.md",
                f"cat <<< x; echo 'see {path} here' > n.md",
                f"cat > n.md <<'E-1'\n{note}E-1\n",
                f"cat > n.md <<'E.x'\n{note}E.x\n",
                f"test -s n.md\ncat > n.md <<'E'\n{note}E\n",
                f"cat > 'n'*.md <<'E'\n{note}E\n",
                f"test -s n.md\necho 'see {path} here' > n.md",
                f"(( echo 'see {path} here' > n.md ))",
                f"echo see 'the {path} here' > n.md",
            )
            for lines, wanted in ((free, False), (held, True)):
                for line in lines:
                    with self.subTest(line=line):
                        self.assertEqual(self.whole_clone_hook(line), wanted)
                        if not wanted:
                            self.assertFalse(plugin_guard.judge("Bash", {"command": line}, str(self.kb)))
        why = guard._evaluate("Bash", {"command": "rm kb.db"})
        self.assertIn("Write tool", why or "")
        self.assertTrue(guard._evaluate("PowerShell", {"command": "echo 'see kb.db here' > notes/x.md"}))

    def test_what_only_a_person_does_with_the_work_log(self) -> None:
        for verb, wanted in (("init", True), ("confirm k3f9", True), ("auto on", True), ("share k3f9 --to @team", False), ("repos add ../shop", False), ("files add ../shop/lessons.md --project shop", False), ("index", False)):
            given = {"command": f"uv run {OURS}/log.py {verb}"}
            with self.subTest(verb):
                self.assertEqual([bool(guard._as_the_plugin("Bash", given, str(self.kb))), bool(plugin_guard.judge("Bash", given, str(self.kb)))], [wanted, wanted])

    def test_no_line_holds_the_guard_up(self) -> None:
        """A hook that takes longer than its 10 seconds is ended, and the call goes on unguarded."""
        toml, many = self.toml.as_posix(), "\\" * 4001
        self.toml.write_text(PRIVATE + f'more = "{"a" * 200}"\n', encoding="utf-8")
        for wanted, line in (
            (False, f"sed -i 's/{many}' {toml}"), (False, f"sed -i 's/x/{many}' {toml}"), (True, "sed -i '" + "s/" * 2000 + f"' {toml}"),
            (False, f"sed -i -E 's/(a+)+$/x/' {toml}"), (False, f"sed -i 's/{'a*' * 30}b/x/' {toml}"),
            (True, f"sed -i -E 's/(a+)+$/x/; s/private/public/' {toml}"), (True, f"sed -i -E 's/(priv|ate)+/public/' {toml}"),
        ):
            with self.subTest(line=line[:60]):
                self.assertEqual(bool(plugin_guard.judge("Bash", {"command": line}, str(self.kb))), wanted)

    def test_a_write_tool_and_a_kb_that_becomes_public(self) -> None:
        toml = str(self.toml)
        for wanted, tool, given in (
            (True, "Edit", {"file_path": toml, "old_string": "private", "new_string": "public"}),
            (True, "Edit", {"file_path": toml, "old_string": '"private"', "new_string": '"public"', "replace_all": True}),
            (True, "Edit", {"file_path": toml, "old_string": "private", "new_string": "\\u0070ublic"}),
            (True, "MultiEdit", {"file_path": toml, "edits": [{"old_string": "wiki", "new_string": "team"}, {"old_string": "private", "new_string": "public"}]}),
            (True, "MultiEdit", {"file_path": toml, "edits": [{"old_string": "private", "new_string": "pub"}, {"old_string": "pub", "new_string": "public"}]}),
            (True, "Write", {"file_path": toml, "content": PRIVATE.replace("private", "public")}),
            (True, "apply_patch", {"input": f'*** Begin Patch\n*** Update File: {toml}\n@@\n-visibility = "private"\n+visibility = "public"\n*** End Patch'}),
            (False, "Edit", {"file_path": toml, "old_string": "a (b)", "new_string": "not public"}),
            (False, "Edit", {"file_path": toml, "old_string": 'note = "a (b)"', "new_string": 'note = "a"  # visibility = "public" is for others'}),
            (False, "Write", {"file_path": toml, "content": PRIVATE + 'more = "public"\n'}),
            (False, "Edit", {"file_path": str(self.work / "notes.md"), "old_string": "x", "new_string": 'visibility = "public"'}),
        ):
            with self.subTest(tool=tool, given=given):
                self.assertEqual(self.both(tool, given), [wanted, wanted])
        self.toml.write_text(PRIVATE.replace("private", "public"), encoding="utf-8")  # a person said so before
        self.assertEqual(self.both("Edit", {"file_path": toml, "old_string": "wiki", "new_string": "team"}), [False, False])

    def test_the_windows_starter_hides_nothing_from_the_guards(self) -> None:
        kb = self.kb.as_posix()
        start = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{OURS}/gye.ps1"'
        self.lines(True, f"{start} peers add {kb} --trust", f"{start} trust --kb {kb}")
        for flag in ("/File", "/f", "-fil"):  # PowerShell takes these for -File as well
            other = start.replace("-File", flag)
            self.lines(True, f"{other} peers add {kb} --trust", f"{other} trust --kb {kb}")
        for dash in ("\u2013", "\u2014", "\u2015"):  # and these dashes for `-`
            self.lines(True, f"{start.replace('-File', dash + 'File')} trust --kb {kb}", f"{start.replace(' -', ' ' + dash)} trust --kb {kb}")
        slashes = start.replace(" -", " /")
        self.lines(True, f"{slashes} trust --kb {kb}")

        def encoded(inner: str) -> str:
            return base64.b64encode(inner.encode("utf-16-le")).decode("ascii")

        trust = encoded(f"uv run {OURS}/trust.py --kb {kb}")
        for lead in ("--", "/", "\u2013", "\u2014", "\u2015", "\u2013\u2013"):  # in front of the encoded option too
            self.lines(True, f"powershell {lead}enc {trust}")
            secret = {"command": f"powershell {lead}enc {encoded('cat .env')}"}  # the plugin guard leaves reading to guard.py
            self.assertTrue(self.both("Bash", secret)[0], secret)
        for lead in ("--", "\u2013\u2013"):
            self.lines(True, f"{start.replace('-File', lead + 'File')} trust --kb {kb}", f'powershell {lead}c "git push --no-verify"')
        self.lines(False, f"{start} peers list --kb /usr/bin/x", "powershell -c echo /usr/bin/x", 'powershell --c "ls"')
        # the same files in other spellings
        self.lines(True, f"{start.replace('gye.ps1', 'GYE.PS1')} trust --kb {kb}", f"sh {OURS}/GYE trust --kb {kb}",
                   f"{OURS}/GYE.PS1 trust --kb {kb}", f"uv run python {OURS}/TRUST.PY --kb {kb}")
        capitals = Path(OURS).parent / "Scripts"
        if capitals.is_dir():  # a disk that takes both names for one folder
            self.lines(True, f"sh {capitals.as_posix()}/gye trust --kb {kb}")
        self.lines(False, f"{start} peers list", f"{start} log lessons --to-move", f"{start} log lessons --moved ab12cd ef34ab refunds")

    def test_whom_the_user_trusts(self) -> None:
        kb, work = self.kb.as_posix(), self.work.as_posix()
        self.lines(
            True, f"uv run {OURS}/peers.py add {kb} --trust", f"uv run {OURS}/peers.py add --trust {kb}", f"uv run {OURS}/peers.py add {kb} --tru",
            f"cd {work} && uv run {OURS}/peers.py add {kb} --trust", f"bash -c 'uv run {OURS}/peers.py add {kb} --trust'",
        )
        self.lines(
            False, f"uv run {OURS}/peers.py add {kb}", f"uv run {OURS}/peers.py list", f"uv run {OURS}/default.py wiki",
            f"git commit -m 'docs: peers.py add {kb} --trust'", f"grep -rn 'peers.py add x --trust' {work}",
        )

    def test_the_lists_of_the_user(self) -> None:
        lists, work = self.lists.as_posix(), self.work.as_posix()
        for name in sorted(plugin_guard._LISTS):
            file = f"{lists}/{name}"
            self.lines(
                True, f"echo x >> {file}", f"echo x | tee -a {file}", f"sed -i 's/x/y/' {file}", f"rm {file}", f"rm -f '{file}'", f"mv {file} /tmp/x", f"mv /tmp/x {file}",
                f"cp /tmp/x {file}", f"cp /tmp/{name} {lists}/", f"cp -t {lists} /tmp/{name}", f"truncate -s 0 {file}", f"dd if=/tmp/x of={file}", f"bash -c 'rm {file}'",
            )
            self.lines(True, f"Set-Content -Path {file} -Value x", f"Remove-Item {file}", f"Copy-Item /tmp/x {file}", tool="PowerShell")
            self.lines(False, f"cat {file}", f"grep x {file}", f"ls -l {file}", f"chmod go-w {file}" if name != "push-check.txt" else f"cat {file}")
            for tool, given in (("Write", {"content": "y"}), ("Edit", {"old_string": "x", "new_string": "y"})):
                with self.subTest(tool=tool, name=name):
                    self.assertEqual(self.both(tool, {"file_path": file, **given}), [True, True])
                    self.assertEqual(self.both(tool, {"file_path": str(self.work / name), **given}), [name in plugin_guard._OUR_NAMES] * 2)
        self.lines(True, f"rm -r {lists}", f"rm {lists}/*", f"rm {lists}/*.toml", f"mv {lists} /tmp/x")
        self.lines(False, f"cp -r {lists} /tmp/copy", f"cp {lists}/defaults.toml /tmp/x", f"rm {work}/defaults.toml", f"echo x > {work}/defaults.toml", f"ls {lists}")

    def test_a_name_that_is_ours_is_refused_wherever_the_file_lies(self) -> None:
        """A settings folder can be any folder: the guard of a session is not told which one another program uses."""
        other = f"{self.work.as_posix()}/elsewhere"
        for name in sorted(plugin_guard._OUR_NAMES):
            self.lines(True, f"cat /tmp/x >> {other}/{name}", f"echo x | tee -a {other}/{name}", f"cd {other} && echo x >> {name}", f'D={other}; echo x >> "$D/{name}"')
            self.lines(False, f"cat {other}/{name}")
        self.lines(True, f"echo x >> {other}/gungye-wiki-beta/config/defaults.toml")
        self.lines(False, f"echo x >> {other}/defaults.toml", f"rm -f {other}/*.txt")

    def test_where_the_lists_lie_without_a_setting(self) -> None:
        lists = self.lists.as_posix()
        with mock.patch.dict(os.environ):
            del os.environ["GUNGYE_WIKI_CONFIG_DIR"]
            self.lines(True, "echo x >> ~/.config/gungye-wiki/defaults.toml", "rm $HOME/.config/gungye-wiki/knowledge-bases.toml")
            self.lines(False, "cat ~/.config/gungye-wiki/defaults.toml", f"echo x >> {lists}/defaults.toml")

    def test_a_push_without_its_check(self) -> None:
        kb, top = self.kb.as_posix(), self.top.as_posix()
        hook = f"{top}/team/.git/hooks/pre-push"
        self.lines(
            True, "git push --no-verify", f"git -C {kb} push origin main --no-verify", "git -c core.hooksPath=/dev/null push", "git config core.hooksPath /tmp/x",
            f"rm {hook}", f"mv {hook} /tmp/x", f"echo 'exit 0' > {hook}", f"uv run {OURS}/push_check.py --off --kb {kb}", f"uv run {OURS}/push_check.py --not-public https://git.example.invalid/a",
        )
        self.lines(False, "git push origin main", "git config --get core.hooksPath", f"cat {hook}", f"uv run {OURS}/push_check.py --status", f"uv run {OURS}/push_check.py --on --kb {kb}")


del _Folders  # its own tests run where it is written

if __name__ == "__main__":
    unittest.main()
