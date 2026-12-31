"""The guard of the plugin: it protects knowledge bases wherever they lie and stands in nobody's way elsewhere.

All names, files and keys here are invented.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "agent-src" / "hooks")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import plugin_guard  # noqa: E402
import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.projection._hook_command import PLUGIN_GUARD, PLUGIN_HINT, PLUGIN_SESSION, plugin_command, plugin_command_agy, plugin_command_windows  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import PluginProjection  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT  # noqa: E402

GUARD = ROOT / "agent-src" / "hooks" / "guard.py"
OURS = str(ROOT / "scripts")
KEYS = "cred" + "entials"  # the guard of this repository looks for the word


class _Folders(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings"), "HOME": str(self.top / "home"), "USERPROFILE": str(self.top / "home"), "PATH": str(self.top / "bin")}))
        self.kb, self.work = self.top / "team" / "wiki", self.top / "work"
        for folder in (self.kb / "dumps", self.kb / ".state", self.work / "dumps", self.work / "scripts", self.top / "settings", self.top / "home", self.top / "bin"):
            folder.mkdir(parents=True)
        (self.kb / "kb.toml").write_text(f'pack = "packs/code-repo"\ncodec = "{DEFAULT_FORMAT}"\n', encoding="utf-8")
        for file in (self.kb / "dumps/node.sql", self.kb / "kb.db", self.work / "dumps/node.sql", self.work / "kb.db", self.work / "scripts/trust.py", self.work / "notes.md",
                     self.top / "settings/knowledge-bases.toml", self.top / "settings/trusted-folders.txt"):
            file.write_text("x\n", encoding="utf-8")

    def shell(self, text: str, cwd: Path | None = None) -> str | None:
        return plugin_guard.judge("Bash", {"command": text}, str(cwd or self.work))

    def refused(self, *texts: str, cwd: Path | None = None) -> None:
        for text in texts:
            with self.subTest(text):
                self.assertTrue(self.shell(text, cwd))

    def allowed(self, *texts: str, cwd: Path | None = None) -> None:
        for text in texts:
            with self.subTest(text):
                self.assertIsNone(self.shell(text, cwd))


class KnowledgeBaseTest(_Folders):
    def test_no_write_by_hand_wherever_the_kb_lies(self) -> None:
        kb = self.kb
        self.refused(
            f"echo x >> {kb}/dumps/node.sql", f"echo x >{kb}/dumps/new.sql", f"cat a 2>&1 | tee -a '{kb}/dumps/node.sql'", f"rm {kb}/dumps/*.sql", f"rm -rf {kb}/dumps",
            f"rm -rf {kb}", f"cd {kb} && rm kb.db", f"cd {kb.parent}; sed -i 's/a/b/' wiki/dumps/node.sql", f"cp notes.md {kb}/dumps/", f"cp -t {kb}/dumps notes.md",
            f"mv {kb}/dumps/node.sql .", f"K={kb}; rm $K/dumps/node.sql", f"K={kb}\nrm \"${{K}}/kb.db\"", f"for f in {kb}/dumps/*.sql; do rm \"$f\"; done",
            f"bash -c 'rm {kb}/kb.db'", f"echo $(rm {kb}/kb.db)", f"if true; then rm {kb}/kb.db; fi", f"sudo rm -f {kb}/kb.db-wal", f"find {kb}/dumps -name '*.sql' -delete",
            f"dd if=/dev/zero of={kb}/kb.db", f"sqlite3 {kb}/kb.db 'DELETE FROM node'", f"cat > {kb}/dumps/node.sql <<'EOF'\nx\nEOF", f"rm {kb}/dumps/{{node,edge}}.sql",
            f"bash <<EOF\nrm {kb}/kb.db\nEOF", f"echo {{}} > {kb}/.state/jsonstore.json", f"ln -sf /dev/null {kb}/kb.db", "rm ../team/wiki/kb.db", f"rm {kb.parent}/*/kb.db",
        )
        (kb / "dumps/edge").mkdir()
        self.refused(f"echo x >> {kb}/dumps/edge/0a.sql", f"rm -r {kb}/dumps/edge", f"cd {kb}/dumps/edge && rm 0a.sql", f"cp notes.md {kb}/dumps/edge/")
        self.refused("rm 0a.sql", "echo x > 0a.sql", cwd=kb / "dumps/edge")
        self.assertTrue(plugin_guard.judge("Edit", {"file_path": f"{kb}/dumps/edge/0a.sql", "old_string": "a", "new_string": "b"}, str(self.work)))
        self.refused("rm kb.db", "echo x > dumps/node.sql", 'rm "$(pwd)/kb.db"', cwd=kb)

    def test_a_star_takes_the_store_along(self) -> None:
        kb = self.kb
        self.refused(f"rm -rf {kb}/*", f"rm {kb}/kb*", f"rm -r {kb}/d*", f"cd {kb} && rm -rf *", f"rm -rf {kb}/.s*", f"rm -rf {kb.parent}/*", f"truncate -s 0 {kb}/*.db", f"rm {self.top}/settings/*.toml")
        for file in ("run.log", "notes/a.md", "logs/a.log"):
            (kb / file).parent.mkdir(exist_ok=True)
            (kb / file).write_text("x", encoding="utf-8")
        self.allowed(f"rm {kb}/*.log", f"rm -rf {kb}/notes/*", f"cd {kb} && truncate -s 0 logs/*", f"rm {kb}/*.bak",f"cat {kb}/*", f"grep x {kb}/*", f"cp {kb}/* backup", f"mv {kb.parent}/* elsewhere", f"ls {kb}/*")

    def test_a_star_elsewhere_is_an_ordinary_one(self) -> None:
        (self.work / "build").mkdir()
        for name in ("a.pyc", "build/kb.db", "build/a.o"):
            (self.work / name).write_text("x", encoding="utf-8")
        self.allowed("rm *.pyc", "rm -rf build/*", "rm -rf *", "rm -rf dumps/*", "rm nothing/*", "rm -rf /nowhere/*", "rm [", "rm '*'", "sed -i s/a/b/ *.md")

    def test_the_tools_that_write_files(self) -> None:
        file = str(self.kb / "dumps" / "node.sql")
        for tool, given in (
            ("Write", {"file_path": file, "content": "x"}), ("Edit", {"file_path": file, "old_string": "x", "new_string": "y"}), ("write_file", {"Path": file, "Content": "x"}),
            ("replace", {"file_path": file, "new_string": "y"}), ("apply_patch", {"command": f"*** Begin Patch\n*** Update File: {file}\n+x\n*** End Patch"}),
            ("Bash", {"command": f"apply_patch <<'EOF'\n*** Begin Patch\n*** Delete File: {file}\n*** End Patch\nEOF"}), ("shell", {"command": ["bash", "-lc", f"rm {file}"]}),
            ("run_command", {"CommandLine": "rm node.sql", "Cwd": str(self.kb / "dumps")}), ("Write", {"file_path": "../team/wiki/kb.db", "content": ""}),
        ):
            with self.subTest(tool=tool, given=given):
                self.assertTrue(plugin_guard.judge(tool, given, str(self.work)))

    def test_a_link_leads_to_the_kb(self) -> None:
        (self.work / "linked").symlink_to(self.kb, target_is_directory=True)
        self.refused("rm linked/dumps/node.sql", "rm linked/kb.db")

    def test_reading_and_the_commands_of_the_program_go_on(self) -> None:
        kb = self.kb
        self.allowed(
            f"cat {kb}/dumps/node.sql", f"grep x {kb}/dumps/*.sql > out.txt", f"cp -r {kb} backup", f"cp {kb}/dumps/node.sql /tmp/x", f"mv {kb} {kb.parent}/moved", f"wc -l < {kb}/dumps/node.sql",
            f"python {OURS}/record.py node --json '{{}}' --kb {kb}", f"uv run {OURS}/build.py --kb {kb}", f"sqlite3 {kb}/kb.db 'SELECT * FROM node'", f"git -C {kb} add dumps",
            f"cd {kb} && git checkout -- dumps && git commit -m 'rm dumps/node.sql'", f"echo 'timezone = \"Asia/Seoul\"' >> {kb}/kb.toml", f"rm -rf {kb}/snapshots",
        )

    def test_the_lists_of_the_user(self) -> None:
        settings = self.top / "settings"
        self.refused(f"echo x >> {settings}/trusted-folders.txt", "rm $GUNGYE_WIKI_CONFIG_DIR/knowledge-bases.toml", f"cp x {settings}/lesson-places.json", f"rm {settings}/lesson-places-apart.json", f"rm -rf {settings}")
        self.assertTrue(plugin_guard.judge("Write", {"file_path": str(settings / "defaults.toml"), "content": ""}, str(self.work)))
        self.refused("echo x > trusted-folders.txt")  # that name is ours wherever it lies
        self.allowed(f"cat {settings}/knowledge-bases.toml", "echo x > defaults.toml")
        # A new list of the program must be named in the guard too. Which hosts were contacted is no answer of a person.
        named = {name for file in (Path(__file__).parents[1] / "gungye_wiki/adapters").rglob("*.py") for name in re.findall(r'settings_dir\(\) / "([^"]+)"', file.read_text(encoding="utf-8"))}
        self.assertIn("search-folders.txt", named)
        for name in sorted(named - {"contacted-hosts.txt"}):
            self.refused(f"echo x >> {settings}/{name}")
        with mock.patch.dict(os.environ):
            del os.environ["GUNGYE_WIKI_CONFIG_DIR"]
            self.refused("echo x > ~/.config/gungye-wiki/knowledge-bases.toml")


class AnswersOfAPersonTest(_Folders):
    def test_only_a_person_gives_them(self) -> None:
        (self.top / "bin" / "gye").write_text("#!/bin/sh\n# gungye-wiki shim, written by scripts/gye.py setup\n", encoding="utf-8")
        self.refused(
            f"uv run {OURS}/trust.py --kb x", f"uv run --no-project --python '>=3.11' {OURS}/gye.py trust --kb x", f"python3 -I {OURS}/trust.py", "gye trust --kb x", "yes | gye trust --kb x",
            f"cd {ROOT} && uv run scripts/trust.py --kb x", f"cd {ROOT} && python -m scripts.trust", f"{OURS}/gye.py trust", "gye review add --row r --by-person", "yes | gye import_items f.json --apply --with-reviews --kb x", f"python {OURS}/review.py add --by-p",
            "gye peers add ../x --trust", "gye peers name --visibility public --kb x", "gye init --pack p --visibility=public", "gye split --apply f.md --to ../p --visibility=public",
            "A='--visibility public'; gye split --apply f.md --to ../p $A", "gye init --pack p ${A}", "gye peers name $(cat words)", "gye push_check --off --kb x",
            "gye push_check --not-public https://git.example.com/a/b", "env A=1 gye trust", "timeout 5 gye trust", "sh -c 'gye trust --kb x'", f"sh {OURS}/gye trust --kb x", f"{OURS}/gye trust",
        )
        self.allowed("gye trust --help", "gye peers add ../x", "gye review add --row r", "gye peers name --visibility private", "gye push_check --status", "gye default shop", "gye ask 'gye trust'")

    def test_another_program_of_that_name_is_none_of_ours(self) -> None:
        (self.top / "bin" / "gye").write_text("#!/bin/sh\necho another program\n", encoding="utf-8")
        self.allowed("gye trust", "python scripts/trust.py", "uv run scripts/trust.py --all", "./scripts/trust.py", "python -m scripts.trust", "node trust.py")

    def test_who_may_read_a_kb(self) -> None:
        kb, says = self.kb / "kb.toml", 'visibility = "public"'
        for tool, given in (("Edit", {"file_path": str(kb), "old_string": "x", "new_string": says}), ("Write", {"file_path": str(kb), "content": f"[kb]\n{says}\n"}),
                            ("apply_patch", {"command": f"*** Update File: {kb}\n+{says}"})):
            with self.subTest(tool):
                self.assertTrue(plugin_guard.judge(tool, given, str(self.work)))
        self.refused(f"echo '{says}' >> {kb}", f"sed -i 's/pack/{says}/' {kb}")
        self.assertIsNone(plugin_guard.judge("Edit", {"file_path": str(kb), "old_string": says, "new_string": 'visibility = "private"'}, str(self.work)))
        self.assertIsNone(plugin_guard.judge("Write", {"file_path": str(self.work / "notes.md"), "content": says}, str(self.work)))
        kb.write_text(f'pack = "p"\n[kb]\n{says}\n', encoding="utf-8")  # a person has said it
        self.assertIsNone(plugin_guard.judge("Write", {"file_path": str(kb), "content": f'pack = "p"\n[kb]\nname = "a"\n{says}\n'}, str(self.work)))

    def test_a_push_without_its_check_only_where_the_check_is(self) -> None:
        texts = ("git push --no-verify", "git push origin main --no-verify", "git -c core.hooksPath=/dev/null push", "git config core.hooksPath /tmp/x")
        (self.work / ".git" / "hooks").mkdir(parents=True)
        hook = self.work / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\necho of the project\n", encoding="utf-8")
        self.allowed(*texts, f"rm {hook}")
        hook.write_text("#!/bin/sh\n# Gungye Wiki push check 1\n", encoding="utf-8")
        self.refused(*texts, f"rm {hook}", "chmod -x a; rm .git/hooks/pre-push", f"cd /; git -C {self.work} push --no-verify")
        self.allowed("git push", "git commit --no-verify -m x", "git config --get core.hooksPath", "git commit -m 'git push --no-verify'")


class WindowsPathTest(_Folders):
    """Read as on Windows, on every system."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(plugin_guard, "_WINDOWS", True))

    def test_a_path_with_backslashes_is_the_same_file(self) -> None:
        self.refused(r"rm ..\team\wiki\kb.db", r"rm ..\\team\\wiki\\kb.db", r"rm ..\team\wiki\dumps\*.sql", r"bash -c 'rm ..\team\wiki\dumps\node.sql'", r"K=..\team; rm $K\wiki\kb.db")
        self.allowed(r"rm dumps\node.sql", r"cat ..\team\wiki\kb.db", r"rg '\.db' ..\team\wiki", r"find . -name \*.sql")

    def test_folders_whose_names_end_or_begin_with_a_sign(self) -> None:
        for name in ("team-", "team@", "team+", "@team", "+team"):
            shutil.copytree(self.kb, self.top / name / "wiki")
            self.refused(rf"rm ..\{name}\wiki\kb.db")
        self.assertEqual(next(plugin_guard._commands_of_windows(r"rm \\server\share\x")).words[1], r"\\server\share\x")

    def test_what_bash_makes_of_a_backslash_counts_too(self) -> None:
        self.refused(r"rm ../team/wiki/kb\.db", r"rm ../team/wi\ki/kb.db")

    def test_the_drive_in_the_bash_of_git(self) -> None:
        for word, meant in (("/d/wiki", "d:/wiki"), ("/D", "D:/"), ("/dev/null", "/dev/null"), ("d/wiki", "d/wiki"), ("/mnt/d/wiki", "d:/wiki"), (r"\\server\share\a", "//server/share/a"),
                            (r"\\?\D:\wiki", "D:/wiki"), (r"\\?\UNC\server\share", "//server/share"), (r"FileSystem::D:\wiki", "D:/wiki")):
            self.assertEqual(plugin_guard._local(word), meant)


class WorkLogTest(_Folders):
    def setUp(self) -> None:
        super().setUp()
        self.mine = self.top / "home" / "gungye-wiki" / "work"
        for folder in (self.mine / "log", self.work / "log", self.kb / "log"):
            folder.mkdir(parents=True)
            (folder / "2026-12-14.md").write_text("# 2026-12-14\n", encoding="utf-8")
        (self.mine / "kb.toml").write_text(f'pack = "packs/work-log"\ncodec = "{DEFAULT_FORMAT}"\n', encoding="utf-8")
        (self.top / "bin" / "gye").write_text("#!/bin/sh\n# gungye-wiki shim, written by scripts/gye.py setup\n", encoding="utf-8")

    def test_only_a_person_makes_and_confirms_it(self) -> None:
        self.refused(
            "gye log init", "gye log init --kb x --name y", "gye log confirm k3f9", "gye log auto on", "gye self auto on", "gye auto_commit on --repo r --folder f", f"script -q /dev/null uv run {OURS}/auto_commit.py --folder f on --repo r", "gye fetch --auto-pull on", "gye update --repair-auto on", f"uv run {OURS}/update.py --kb k --repair-auto off", "env A=1 gye update --repair-auto=on", f"uv run {OURS}/fetch.py --kb k --auto-pul=on", f"sh {OURS}/gye self auto on", f"uv run {OURS}/log.py confirm k3f9 t5m1", f"sh {OURS}/gye log init",
            f"cd {ROOT} && uv run scripts/log.py init", "yes | gye log init", "bash -c 'gye log confirm k3f9'", "script -q /dev/null gye log confirm k3f9",
            "script -qc 'gye log confirm k3f9' /dev/null", "expect -c 'spawn gye log init; expect y'", "expect <<EOF\nspawn gye log init\nEOF", "unbuffer gye log init",
            "V=confirm; gye log $V k3f9", "V=confirm; script -q /dev/null gye log $V k3f9", "gye log $(echo confirm) k3f9", "V=on; gye log auto $V", "V=on; gye self auto $V",
        )

    def test_the_start_script_is_known_by_its_path_too(self) -> None:
        shim = (self.top / "bin" / "gye").as_posix()
        self.refused(f"{shim} self auto on", f"{shim} log init", f"{shim} update --repair-auto on")
        self.allowed(f"{shim} update --repair-auto list")

    def test_a_clone_and_a_lesson_are_asked_about_by_the_program_itself(self) -> None:
        self.allowed("gye log files add ~/code/shop/lessons.md --project shop", "gye log files remove shop-lessons", "gye log repos add ~/code/shop", "gye log repos add ../shop --name shop", "gye log share l2x6 --to @team", f"uv run {OURS}/log.py share l2x6 --to ../team/wiki")

    def test_writing_a_line_and_asking_stay_free(self) -> None:
        self.allowed(
            "gye log add done '[shop] made gye log confirm work'", "gye log add todo '[shop] run: gye log init' --day 2026-12-14", "gye log index", "gye log auto off", "gye log auto", "gye self auto off", "gye self", "gye self update",
            "gye log confirm --help", "gye log add done \"$SAID\"", "gye log repos list", "gye log repos remove shop", "gye log lessons --files src/a.py", "gye log lessons 'log share'", "gye log ask --type waiting --open", "gye log report --week last --check /tmp/week.md", "gye ask 'what does gye log confirm do?'", "echo gye log init", "grep -n 'gye log confirm' notes.md", "git commit -m 'gye log init asks first'",
            "script -q out.txt ls", "git log confirm", f"uv run {OURS}/build.py --kb @work", "cat <<'EOF' > notes.md\nanc log init\nEOF",
        )

    def test_a_day_is_not_changed_by_hand(self) -> None:
        log = self.mine / "log"
        self.refused(
            f"echo '- [shop] x' >> {log}/2026-12-14.md", f"echo x > {log}/2026-12-15.md", f"echo x >> {log}/$(date +%F).md", f"D=$(date '+%Y-%m-%d'); echo x >> \"{log}/$D.md\"",
            f"sed -i '' 's/agent/person/' {log}/2026-12-14.md", f"rm {log}/2026-12-14.md", f"rm {log}/*.md", f"rm -r {log}", f"mv {log} /tmp/x", f"cp notes.md {log}/2026-12-14.md",
            "echo x | tee -a ~/gungye-wiki/work/log/2026-12-14.md", f"cd {log} && echo x >> 2026-12-14.md",
        )
        day = str(log / "2026-12-14.md")
        for tool, given in (("Write", {"file_path": day, "content": "x"}), ("Edit", {"file_path": day, "old_string": "a", "new_string": "b"}),
                            ("apply_patch", {"command": f"*** Begin Patch\n*** Update File: {day}\n+x\n*** End Patch"})):
            with self.subTest(tool):
                self.assertIn("gye log add", plugin_guard.judge(tool, given, str(self.work)) or "")

    def test_the_same_as_windows_writes_it(self) -> None:
        day = r"~\gungye-wiki\work\log"
        with mock.patch.object(plugin_guard, "_WINDOWS", True):
            for tool in ("PowerShell", "Bash"):
                for line in ("gye log init", "'y' | gye log init", "& gye log confirm k3f9", "gye log auto on", rf"Add-Content {day}\2026-12-14.md x", rf"'x' >> {day}\2026-12-15.md",
                             rf"Remove-Item {day}\*.md", rf"Remove-Item -Recurse {day}", rf"cd {day}; 'x' >> 2026-12-14.md",
                             rf'Add-Content "{day}\$(Get-Date -Format yyyy-MM-dd).md" x', rf'$d = Get-Date -Format "yyyy-MM-dd"; Add-Content "{day}\$d.md" x'):
                    with self.subTest(tool, line=line):
                        self.assertTrue(plugin_guard.judge(tool, {"command": line}, str(self.work)))
                for line in ("gye log add done '[shop] x'", "gye log index", "gye log share l2x6 --to @team", r"gye log repos add ..\shop", rf"Get-Content {day}\2026-12-14.md", rf"'x' > {day}\readme.md", '$d = Get-Date -Format "yyyy-MM-dd"; echo x >> "$d.md"'):
                    with self.subTest(tool, line=line):
                        self.assertIsNone(plugin_guard.judge(tool, {"command": line}, str(self.work)))

    def test_reading_it_and_other_folders_called_log_stay_free(self) -> None:
        log = self.mine / "log"
        self.allowed(
            f"cat {log}/2026-12-14.md", f"cp {log}/2026-12-14.md notes.md", f"grep -r shop {log}", f"echo x > {log}/readme.md", "echo x >> log/2026-12-14.md", "rm -r log",
            f"echo x >> {self.kb}/log/2026-12-14.md",
        )
        for day in (self.work / "log" / "2026-12-14.md", self.kb / "log" / "2026-12-14.md"):
            self.assertIsNone(plugin_guard.judge("Write", {"file_path": str(day), "content": "x"}, str(self.work)))

    def test_the_guard_of_a_clone_says_the_same(self) -> None:
        day = str(self.mine / "log" / "2026-12-14.md")
        for tool, given, code in (
            ("Bash", {"command": f"uv run {OURS}/log.py confirm k3f9"}, 2), ("Bash", {"command": f"echo x >> {day}"}, 2), ("Write", {"file_path": day, "content": "x"}, 2),
            ("Bash", {"command": f"uv run {OURS}/log.py add done '[shop] gye log confirm'"}, 0), ("Bash", {"command": f"cat {day}"}, 0),
            ("Write", {"file_path": str(self.work / "log" / "2026-12-14.md"), "content": "x"}, 0),
        ):
            with self.subTest(given=given):
                asked = json.dumps({"tool_name": tool, "tool_input": given, "cwd": str(self.work)})
                done = subprocess.run([sys.executable, "-I", str(GUARD), "--agent", "claude"], input=asked, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)


class OrdinaryWorkTest(_Folders):
    """What people do in folders that are not ours, and words that only look like something."""

    def test_folders_of_the_same_name(self) -> None:
        self.allowed("rm -rf dumps", "echo x > dumps/node.sql", "rm kb.db", "sed -i s/a/b/ dumps/node.sql", "mysqldump a > dumps/a.sql")
        (self.work / "kb.toml").write_text('title = "a file of another program"\n', encoding="utf-8")
        self.allowed("rm -rf dumps", "rm kb.db")
        for tool in ("Write", "Edit"):
            self.assertIsNone(plugin_guard.judge(tool, {"file_path": str(self.work / "dumps/node.sql"), "content": "x", "new_string": "x"}, str(self.work)))

    def test_words_in_a_text_are_no_files(self) -> None:
        """The forms in which the guard of the clone refused ordinary messages and searches."""
        (self.work / ".env").write_text("A=b\n", encoding="utf-8")
        kb = self.kb
        self.allowed(
            f"git commit -m 'never rm {kb}/dumps/node.sql'", f"echo 'cp a {kb}/kb.db' > notes.md", f"cat > notes.md <<'EOF'\nrm {kb}/kb.db\ncat .env\nanc trust --kb x\nEOF",
            "git commit -m 'read no .env and no server.key'", f"grep -rn '{KEYS}' src | head", "grep -n 'one.key' src/a.py", f"hc send lead 'the {KEYS} check > dumps/ is done'",
            "sed -n '/secret/,$p' notes.md", "rg '\\.pem' docs", "awk '/id_rsa/ {print}' notes.md", "echo \"see .env\" | cat", "jq '.key' data.json", "python - <<'EOF'\nr.key = open('dumps/x')\nEOF",
            "gh pr create --body 'do not cat .env > dumps/x'", "ls -la .env", "cat .env.example", "# cat .env", "grep x --exclude .env -r .", "rg x -g '!.env*'", "test -f .env && echo there",
        )

    def test_what_cannot_be_told_is_allowed(self) -> None:
        self.allowed("rm $NOBODY_SET_THIS/dumps/node.sql", "rm 'a", 'echo "$(', "((", "", "cat <<EOF", "\\", "a" * 50_000, "$(" * 400, "'`\"" * 99, "x=$(cat", "for f in", "cd", "mv", "cp -t", "dd", "uv run", "uv", "git", "git -C", "sh -c", "find", "sed -i")
        for raw in ("", "[]", "{}", "null", "not json", '{"tool_name": 5}', '{"tool_name": "Bash", "tool_input": []}', '{"tool_name": "Bash", "tool_input": {"command": {}}}', '{"toolCall": 1}'):
            with self.subTest(raw):
                self.assertIsNone(plugin_guard.decide(raw, str(self.work)))
        with mock.patch.object(plugin_guard, "judge", side_effect=RecursionError):
            self.assertIsNone(plugin_guard.decide('{"tool_name": "Bash", "tool_input": {}}', "/"))


class KeyFilesTest(_Folders):
    def setUp(self) -> None:
        super().setUp()
        for name in (".env", ".env.local", ".env.example", "server.key", "id_ed25519", "id_ed25519.pub", f"{KEYS}.json", f"{KEYS}.py", KEYS):
            (self.work / name).write_text("invented\n", encoding="utf-8")

    def test_the_file_that_is_really_opened(self) -> None:
        self.refused("cat .env", "head -n 3 .env.local", "grep A .env", "grep -e A .env", "cat < .env", "cd .. && cat work/server.key", "sed -n 1p .env", "source .env", "F=.env; cat $F", "cat ./.env",
                     "cp .env /tmp/x", f"cat {KEYS}.json", "cat id_ed25519", "bash -c 'cat .env'", "cat notes.md .env")
        self.allowed("cat .env.example", "cat id_ed25519.pub", f"cat {KEYS}.py", "cat nothing.pem", "echo x >> .env", "grep .env notes.md")
        for tool, given in (("Read", {"file_path": ".env"}), ("read_file", {"Path": str(self.work / "server.key")}), ("Grep", {"path": ".env", "pattern": "A"}), ("read_many_files", {"paths": ["notes.md", ".env"]})):
            with self.subTest(tool):
                self.assertTrue(plugin_guard.judge(tool, given, str(self.work)))
        self.assertIsNone(plugin_guard.judge("Grep", {"path": ".", "pattern": "server.key"}, str(self.work)))
        self.assertIsNone(plugin_guard.judge("Write", {"file_path": ".env", "content": "A=1"}, str(self.work)))

    def test_one_switch_turns_all_of_it_off_and_nothing_else(self) -> None:
        with mock.patch.object(plugin_guard, "REFUSE_KEY_FILES", False):
            self.allowed("cat .env", "source .env", "cp .env x")
            self.assertIsNone(plugin_guard.judge("Read", {"file_path": ".env"}, str(self.work)))
            self.refused(f"rm {self.kb}/kb.db")


class HookFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        rendered = PluginProjection().render({})
        self.shared, self.agy = (json.loads(rendered[name]) for name in ("hooks/hooks.json", "hooks.json"))

    def test_the_file_has_the_command_of_each_program(self) -> None:
        hooks = {event: group[0]["hooks"][0] for event, group in self.shared["hooks"].items()}
        self.assertEqual(hooks["PreToolUse"]["command"], plugin_command(PLUGIN_GUARD, "claude"))
        self.assertEqual(hooks["PreToolUse"]["commandWindows"], plugin_command_windows(PLUGIN_GUARD))
        self.assertEqual(hooks["UserPromptSubmit"]["command"], plugin_command(PLUGIN_HINT, "claude"))
        self.assertEqual(hooks["BeforeTool"]["command"], plugin_command(PLUGIN_GUARD, "gemini"))
        self.assertEqual(hooks["BeforeAgent"]["command"], plugin_command(PLUGIN_HINT, "gemini"))
        # Claude Code and Codex count seconds, Gemini CLI milliseconds.
        self.assertEqual([hooks[event]["timeout"] for event in ("PreToolUse", "UserPromptSubmit", "BeforeTool", "BeforeAgent")], [10, 10, 10000, 10000])
        session = self.shared["hooks"]["SessionStart"][0]["hooks"]
        self.assertEqual(len(session), 2)
        self.assertEqual((session[0]["command"], session[0]["commandWindows"], session[0]["timeout"]), (plugin_command(PLUGIN_SESSION, "claude"), plugin_command_windows(PLUGIN_SESSION), 10))
        self.assertEqual((session[1]["command"], session[1]["commandWindows"], session[1]["timeout"]), (plugin_command(PLUGIN_SESSION, "gemini"), "exit /b 0", 10000))

    def test_nothing_that_one_of_the_shells_would_read_in_another_way(self) -> None:
        for hook in (PLUGIN_GUARD, PLUGIN_HINT, PLUGIN_SESSION):
            self.assertFalse(set("'\"$%`#<>&;\\") & set(plugin_command_agy(hook)), "sh and cmd.exe read it")
        inside = plugin_command_windows(PLUGIN_GUARD).partition(' -Command "')[2].removesuffix('"')
        self.assertFalse(set('"$`#') & set(inside), "it stands between double quotes")
        powershell = plugin_command(PLUGIN_GUARD, "claude").partition("#> | Out-Null; ")[2]
        self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", powershell, "single quotes do not open what Claude Code makes of it")


@unittest.skipIf(os.name == "nt", "the command of a hook is tried with sh here")
class HintTest(_Folders):
    def hint(self, agent: str, folder: Path, prompt: str = "지도 채워 줘") -> str:
        command = plugin_command(PLUGIN_HINT, agent).replace("${extensionPath}", str(ROOT))
        python = self.top / "python"
        if not python.exists():
            python.mkdir()
            (python / "python3").symlink_to(sys.executable)
        env = {"HOME": os.environ["HOME"], "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": f"{python}:/usr/bin:/bin"}
        done = subprocess.run(["sh", "-c", command], input=json.dumps({"cwd": str(folder), "prompt": prompt}), env=env, cwd=self.work, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_it_names_the_skill_of_the_plugin_in_any_folder(self) -> None:
        for agent, event in (("claude", "UserPromptSubmit"), ("gemini", "BeforeAgent")):
            said = json.loads(self.hint(agent, self.work))["hookSpecificOutput"]
            self.assertEqual(said["hookEventName"], event)
            self.assertIn("`map` skill of the plugin gungye-wiki", said["additionalContext"])
            self.assertEqual(self.hint(agent, self.work, "점심 뭐 먹지"), "")

    def test_in_a_clone_the_hook_of_the_clone_speaks(self) -> None:
        self.assertEqual(self.hint("claude", ROOT / "docs"), "")


@unittest.skipIf(os.name == "nt", "the command of a hook is tried with sh here")
class HookTest(_Folders):
    def ask(self, agent: str, given: dict, root: Path = ROOT, path: str = "", shell: str = "sh") -> subprocess.CompletedProcess[str]:
        """As the program does it: Codex starts what Claude Code starts, Gemini CLI writes the folder into the command, Antigravity goes into it."""
        command = plugin_command_agy() if agent == "agy" else plugin_command(PLUGIN_GUARD, "gemini" if agent == "gemini" else "claude").replace("${extensionPath}", str(root))
        env = {"HOME": os.environ["HOME"], "GUNGYE_WIKI_CONFIG_DIR": os.environ["GUNGYE_WIKI_CONFIG_DIR"], "CLAUDE_PLUGIN_ROOT": str(root), "PATH": path or self.with_python()}
        return subprocess.run([shell, "-c", command], input=json.dumps({"cwd": str(self.work), **given}), env=env, cwd=root if agent == "agy" else self.work, capture_output=True, text=True)

    def with_python(self) -> str:
        """A PATH without uv, so that nothing is asked of its cache."""
        folder = self.top / "python"
        if not folder.exists():
            folder.mkdir()
            (folder / "python3").symlink_to(sys.executable)
        return f"{folder}:/usr/bin:/bin"

    def deny(self) -> dict:
        return {"tool_name": "Bash", "tool_input": {"command": f"rm {self.kb}/kb.db"}}

    def test_each_program_gets_its_own_form(self) -> None:
        for agent in ("claude", "codex"):
            done = self.ask(agent, self.deny())
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertEqual(json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(self.ask(agent, {"tool_name": "Bash", "tool_input": {"command": "ls"}}).stdout, "")
        for agent in ("gemini", "agy"):
            asked = self.deny() if agent == "gemini" else {"toolCall": {"name": "run_command", "args": {"CommandLine": f"rm {self.kb}/kb.db"}}}
            done = self.ask(agent, asked)
            self.assertEqual((done.returncode, json.loads(done.stdout)["decision"]), (0, "deny"))
            self.assertEqual(json.loads(self.ask(agent, {"tool_name": "read_file", "tool_input": {}}).stdout), {"decision": "allow"})

    def test_the_plugin_allows_unknown_tools(self) -> None:
        for agent in ("claude", "codex", "gemini", "agy"):
            with self.subTest(agent=agent):
                given: dict[str, object] = {"tool_name": "FutureHarmlessTool", "tool_input": {}}
                if agent == "agy":
                    given = {"toolCall": {"name": "FutureHarmlessTool", "args": {}}}
                done = self.ask(agent, given)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout) if done.stdout else {}, {"decision": "allow"} if agent in ("gemini", "agy") else {})

    def test_it_guards_where_the_program_writes_the_folder_in_and_sets_no_variable(self) -> None:
        command = plugin_command(PLUGIN_GUARD, "claude").replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT))
        env = {"HOME": os.environ["HOME"], "GUNGYE_WIKI_CONFIG_DIR": os.environ["GUNGYE_WIKI_CONFIG_DIR"], "PATH": self.with_python()}
        done = subprocess.run(["sh", "-c", command], input=json.dumps({"cwd": str(self.work), **self.deny()}), env=env, cwd=self.work, capture_output=True, text=True)
        self.assertEqual(json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", done.stderr)

    def test_a_guard_that_cannot_start_blocks_nothing(self) -> None:
        broken = self.top / "broken"
        broken.mkdir()
        for name in ("uv", "python3"):
            (broken / name).write_text("#!/bin/sh\necho no cache >&2\nexit 2\n", encoding="utf-8")
            (broken / name).chmod(0o755)
        half = self.top / "half" / "agent-src" / "hooks"
        half.mkdir(parents=True)
        shutil.copy(GUARD, half / "guard.py")  # its rules are missing
        for shell in filter(shutil.which, ("sh", "bash", "zsh", "dash")):
            for agent in ("claude", "codex", "gemini", "agy"):
                gone = self.top / ("home" if agent == "agy" else "gone")
                for root, path in ((ROOT, f"{broken}:/usr/bin:/bin"), (gone, ""), (half.parents[1], "")):
                    with self.subTest(shell=shell, agent=agent, root=root):
                        done = self.ask(agent, self.deny(), root, path, shutil.which(shell, path="/usr/bin:/bin") or shell)
                        # Antigravity lets the call go on after any other ending, and it reads no decision then.
                        self.assertEqual((done.returncode if agent != "agy" else 0, done.stdout), (0, ""))

    def test_uv_that_cannot_run_gives_way_to_python(self) -> None:
        folder = self.top / "sandbox"
        folder.mkdir()
        (folder / "uv").write_text("#!/bin/sh\necho 'failed to open the cache' >&2\nexit 2\n", encoding="utf-8")
        (folder / "uv").chmod(0o755)
        done = self.ask("claude", self.deny(), path=f"{folder}:{self.with_python()}")
        self.assertIn('"deny"', done.stdout)

    def test_nothing_is_written_beside_it(self) -> None:
        copy = self.top / "plugin" / "agent-src" / "hooks"
        shutil.copytree(GUARD.parent, copy, ignore=shutil.ignore_patterns("__pycache__"))
        there = sorted((self.top / "plugin").rglob("*"))
        self.assertIn('"deny"', self.ask("claude", self.deny(), copy.parents[1]).stdout)
        self.assertEqual(sorted((self.top / "plugin").rglob("*")), there)

    def test_the_folder_of_the_plugin_may_have_a_space_and_a_dollar(self) -> None:
        copy = self.top / "a plug$in" / "agent-src" / "hooks"
        shutil.copytree(GUARD.parent, copy, ignore=shutil.ignore_patterns("__pycache__"))
        self.assertIn('"deny"', self.ask("claude", self.deny(), copy.parents[1]).stdout)

    def test_with_an_older_python(self) -> None:
        old = Path("/usr/bin/python3")
        if not old.exists():
            self.skipTest("no python3 of the system")
        done = subprocess.run([str(old), "-I", str(GUARD), "--plugin", "--agent", "claude"], input=json.dumps(self.deny()), capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn('"deny"', done.stdout)


if __name__ == "__main__":
    unittest.main()
