"""`gye doctor`: two versions side by side, KBs of a newer and an older one, and that it leaves nothing behind."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki import __version__  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.program import shim_target, starter, version_in  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import run_git  # noqa: E402
from gungye_wiki.domain.model import Rows, UntrustedRepositoryError  # noqa: E402
from gungye_wiki.domain.versions_fit import NOTE, TO_PUBLISHED, WRONG, Finding, Shim, is_older, judge_guard, judge_kb, judge_manifests, judge_shim  # noqa: E402
from gungye_wiki.ports.rows import Why  # noqa: E402
from scripts import add_source, gye, check, default, doctor, extract, fetch, init, lsp, push_check, query  # noqa: E402
from scripts._python import python_too_old  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.test_which_kb import _Settings, run  # noqa: E402

OLD, NEW = "0.2.0", "0.3.0"


def program(folder: Path, version: str) -> Path:
    """A copy of this program that calls itself another version, everywhere."""
    for name in ("gungye_wiki", "scripts", "packs", ".claude-plugin", ".antigravity-plugin", "hooks", "agent-src/hooks"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "gemini-extension.json", "kag.yaml", "lsp-servers.toml"):
        shutil.copy(ROOT / name, folder / name)
    for name in ("gungye_wiki/__init__.py", "pyproject.toml", *doctor._MANIFESTS):
        file = folder / name
        text = file.read_text(encoding="utf-8")
        assert __version__ in text, name
        file.write_text(text.replace(__version__, version), encoding="utf-8")
    return folder.resolve()


class JudgmentTest(unittest.TestCase):
    def test_companion_version_keeps_build_metadata(self) -> None:
        self.assertEqual(doctor._version_in("example v1.2.3-rc.1+build"), "1.2.3-rc.1+build")
        self.assertEqual(doctor._version_in("1.2.3+20261231"), "1.2.3+20261231")
        self.assertEqual(doctor._version_in("1.2.3+001"), "1.2.3+001")
        self.assertEqual(doctor._version_in("1.2.3-0+001"), "1.2.3-0+001")
        self.assertEqual(doctor._version_in("1.2.3-rc01+001"), "1.2.3-rc01+001")
        self.assertEqual(doctor._version_in("1.2.3-01a+001"), "1.2.3-01a+001")
        self.assertEqual(doctor._version_in("(v1.2.3+build),"), "1.2.3+build")
        self.assertEqual(doctor._version_in("vfoo-1.2.3"), "1.2.3")
        self.assertEqual(doctor._version_in("tool 01.2.3-1.2.3 4.5.6"), "4.5.6")
        self.assertEqual(doctor._version_in("my-tool-v1.2.3-rc.1+build"), "1.2.3-rc.1+build")
        self.assertEqual(doctor._version_in("1.2.3+a-2.3.4"), "1.2.3+a-2.3.4")

    def test_companion_version_checks_long_token_at_most_once(self) -> None:
        prefix = "a-" * 20_000
        with mock.patch.object(doctor, "_version", wraps=doctor._version) as version:
            self.assertEqual(doctor._version_in(prefix), "")
            self.assertEqual(version.call_count, 0)
            self.assertEqual(doctor._version_in(prefix + "v1.2.3-rc.1+build"), "1.2.3-rc.1+build")
            version.assert_called_once_with("v1.2.3-rc.1+build")

    def test_companion_version_rejects_invalid_suffixes(self) -> None:
        for version in (
            "1.2.3+", "1.2.3-", "1.2.3+a+b", "1.2.3-rc..1", "1.2.3+a.", "1.2.3-rc_1", "1.2.3+é",
            "01.2.3-rc.1+build", "1.02.3", "1.2.03", "1.2.3-01+build", "١.٢.٣-rc.1+build", "v١.٢.٣",
            "1.2.3+a+2.3.4", "1.2.3-01.2.3", "01.2.3-1.2.3", "1.2.3+v2.3.4+build",
            "ollama version is ١.٢.٣-1.2.3", "١.٢.٣+a+2.3.4", "1.2.3.4-2.3.4", "vv1.2.3-2.3.4",
            "v١.٢.٣-1.2.3", "1.2.3+a+-2.3.4", "-1.2.3", "1-1.2.3",
        ):
            with self.subTest(version=version):
                self.assertEqual(doctor._version_in(version), "")

    def test_which_version_is_older(self) -> None:
        for one, other, older in ((OLD, NEW, True), (NEW, OLD, False), ("0.3.0.dev0", NEW, True), (NEW, "0.3.0.dev0", False), ("0.9.0", "0.10.0", True),
                                  (OLD, OLD, False), ("what", NEW, False)):
            self.assertEqual(is_older(one, other), older, (one, other))

    def test_the_command_in_the_terminal(self) -> None:
        def judged(shim: Shim | None, version: str = NEW) -> Finding:
            return judge_shim(shim, version, "/new", "GYE", "UPDATE")

        for shim, state, do in (
            (None, NOTE, "GYE setup"), (Shim("/bin/gye"), NOTE, "nothing"), (Shim("/bin/gye", "/gone"), WRONG, "GYE setup"),
            (Shim("/bin/gye", "/old", OLD), WRONG, "GYE setup"), (Shim("/bin/gye", "/newer", "0.4.0"), WRONG, "UPDATE"),
            (Shim("/bin/gye", "/new", NEW), "ok", ""), (Shim("/bin/gye", "/twin", NEW), "ok", ""),
            (Shim("/bin/gye", "/new", NEW, safe=False), WRONG, "GYE setup"),
        ):
            found = judged(shim)
            self.assertEqual((found.state, do in found.do, bool(found.do)), (state, True, state != "ok"), found)
        self.assertEqual(judged(Shim("/bin/gye", "/old", OLD)).said, "gye in the terminal is 0.2.0 (/old), this program is 0.3.0")

    def test_the_plugin_files(self) -> None:
        self.assertEqual(judge_manifests({"a": NEW, "b": NEW}, NEW, "clone", "/x").state, "ok")
        found = judge_manifests({"a": NEW, "b": OLD, "c": ""}, NEW, "plugin", "/x")
        self.assertEqual((found.state, found.said), (WRONG, "the program is 0.3.0, but b says 0.2.0, c says nothing"))
        self.assertIn("install it again", found.do)

    def test_a_kb_and_the_steps_of_its_pack(self) -> None:
        pack = [("0001", "a"), ("0002", "b")]
        for codec, applied, state, said, do in (
            ("sqldump-4", {"0001": "a", "0002": "b"}, "ok", "fits", ""),
            ("sqldump-9", {"0001": "a", "0002": "b"}, WRONG, "newer Gungye Wiki.*sqldump-9", "UPDATE"),
            ("sqldump-4", {"0001": "a", "0002": "b", "0003": "c"}, WRONG, "newer Gungye Wiki.*0003", "UPDATE"),
            ("sqldump-4", {"0001": "a", "0002": "other"}, WRONG, "0002 differs", "take the pack"),
            ("sqldump-4", {"0001": "a"}, WRONG, "lacks step 0002", "GYE migrate --kb shop"),
            ("sqldump-3", {}, WRONG, "older format.*scripts/migrate.py --format", "GYE migrate --kb shop --format"),
            ("sqldump-2", {}, WRONG, "older format.*scripts/migrate.py --format", "GYE migrate --kb shop --format"),
            ("sqldump", {}, WRONG, "older format.*0\\.5\\.0 first", "GYE migrate --kb shop --ids --apply"),
        ):
            with self.subTest(codec=codec, applied=applied):
                found = judge_kb("shop", "shop", codec, applied, pack, "GYE", "UPDATE")
                self.assertEqual(found.state, state)
                self.assertRegex(found.said, said)
                self.assertTrue(found.do.startswith(do), found.do)

    def test_the_guard(self) -> None:
        self.assertEqual(judge_guard(False, "/x", (), "").state, NOTE)
        self.assertEqual(judge_guard(True, "/x", (), "").state, "ok")
        self.assertEqual(judge_guard(True, "/x", (), "it broke").state, WRONG)
        self.assertIn("Codex", judge_guard(True, "/x", ("Codex",), "").said)
        self.assertIn("every folder", judge_guard(True, "/x", (), "", True).said)
        for missing, broken in ((("Antigravity",), ""), ((), "it broke")):
            found = judge_guard(True, "/x", missing, broken, True)
            self.assertEqual((found.state, "install it again" in found.do), (WRONG, True))
        ok_global = judge_guard(False, "/x", (), "", False, global_plugins=("Antigravity",))
        self.assertEqual(ok_global.state, "ok")
        self.assertIn("Antigravity", ok_global.said)
        self.assertIn("every folder", ok_global.said)
        bad_global = judge_guard(False, "/x", (), "it broke", False, global_plugins=("Antigravity",))
        self.assertEqual((bad_global.state, "install it again" in bad_global.do), (WRONG, True))


class BranchTest(unittest.TestCase):
    def test_the_branch_of_a_version_is_deleted_when_it_is_published(self) -> None:
        for tag, state in (("", "note"), ("v0.8.0", "wrong")):
            with mock.patch.object(doctor, "kind_of", return_value="clone"), mock.patch.object(doctor, "_git_says", side_effect=["release/0.8.0", tag]):
                found = list(doctor.Doctor().branch())
            self.assertEqual([one.state for one in found], [state])
            self.assertIn("git checkout main", found[0].do)

    def test_the_way_to_main_works_in_a_clone_of_one_branch(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)

            def git(at: Path, *words: str) -> str:
                done = subprocess.run(["git", *words], cwd=at, capture_output=True, encoding="utf-8")
                self.assertEqual(done.returncode, 0, f"{words}: {done.stderr}")
                return done.stdout.strip()

            for one in (server := top / "server", top / "writer"):
                one.mkdir()
            git(server, "init", "-q", "--bare", "-b", "main")
            git(top / "writer", "init", "-q", "-b", "main")
            for name in ("main", "release/0.8.0"):
                git(top / "writer", "-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-q", "--allow-empty", "-m", name)
                git(top / "writer", "push", "-q", str(server), f"HEAD:refs/heads/{name}")
            git(top, "clone", "-q", "--depth", "1", "--branch", "release/0.8.0", server.as_uri(), "clone")
            git(server, "branch", "-q", "-D", "release/0.8.0")
            for command in TO_PUBLISHED:
                git(top / "clone", *shlex.split(command)[1:])
            self.assertEqual(git(top / "clone", "rev-parse", "HEAD"), git(server, "rev-parse", "main"))
        for guide in ("docs/guide/update.md", "docs/guide/en/update.md"):
            self.assertIn("\n".join(TO_PUBLISHED), (ROOT / guide).read_text(encoding="utf-8"), guide)

    def test_a_clone_whose_settings_wait_for_the_user_ends_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for words in (("init", "-q", "-b", "release/0.8.0"), ("config", "core.sshCommand", "ssh -i x")):
                subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)
            with mock.patch.object(doctor, "ROOT", Path(folder)):
                with self.assertRaises(UntrustedRepositoryError):
                    run_git(folder, ["symbolic-ref", "--quiet", "--short", "HEAD"])
                self.assertEqual(doctor._git_says("symbolic-ref", "--quiet", "--short", "HEAD"), "")

    def test_nothing_is_said_of_other_branches(self) -> None:
        for kind, branch in (("clone", "main"), ("clone", ""), ("plugin", "release/0.8.0")):
            with mock.patch.object(doctor, "kind_of", return_value=kind), mock.patch.object(doctor, "_git_says", return_value=branch):
                self.assertEqual(list(doctor.Doctor().branch()), [])


class ReadingTest(_Settings):
    def test_what_setup_writes_is_read_back(self) -> None:
        odd = self.top / "it's a folder"
        (odd / "scripts").mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts" / "gye.cmd", odd / "scripts" / "gye.cmd")
        for windows in (False, True):
            with self.subTest(windows=windows), mock.patch.object(gye, "ROOT", odd):
                file = self.top / f"gye-{windows}"
                file.write_text(gye._shim_text(windows), encoding="utf-8", newline="")
                self.assertEqual(shim_target(file), str(odd))
        stranger = self.top / "other"
        stranger.write_text("#!/bin/sh\nexec uv run --project /x\n", encoding="utf-8")
        self.assertIsNone(shim_target(stranger))
        self.assertIsNone(shim_target(self.top / "nothing"))

    def test_the_version_of_another_folder_is_read_and_not_run(self) -> None:
        self.assertEqual(version_in(ROOT), __version__)
        folder = self.top / "x"
        for name in ("gungye_wiki", "scripts"):
            (folder / name).mkdir(parents=True)
        (folder / "scripts" / "gye.py").write_text("", encoding="utf-8")
        for text, version in ((f'__version__ = "{OLD}"\n', OLD), ('raise SystemExit("ran")\n', ""), ('__version__ = "0.2.0 \x1b[2J"\n', "")):
            (folder / "gungye_wiki" / "__init__.py").write_text(text, encoding="utf-8")
            self.assertEqual(version_in(folder), version)
        self.assertEqual(version_in(self.top / "gone"), "")

    def test_an_old_python_is_told_what_is_needed(self) -> None:
        self.assertEqual(python_too_old((3, 11, 0)), "")
        self.assertRegex(python_too_old((3, 9, 6)), r"needs Python 3\.11 or newer, or uv .*Found: Python 3\.9\.6\.")
        system = Path("/usr/bin/python3")
        asked = subprocess.run([str(system), "-c", "import sys; print(sys.version_info[:2] < (3, 11))"], capture_output=True, text=True) if system.exists() else None
        if not asked or asked.stdout.strip() != "True":
            self.skipTest("no older Python here")
        done = subprocess.run([str(system), "-B", str(ROOT / "scripts" / "gye.py"), "doctor", "--json"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((done.returncode, json.loads(done.stdout)["ok"]), (1, False))
        self.assertNotIn("Traceback", done.stderr)


class CompanionTest(unittest.TestCase):
    def test_missing_and_incompatible_are_notes(self) -> None:
        with (mock.patch.object(doctor, "on_path", {"skillshare": "/bin/skillshare"}.get),
              mock.patch.object(doctor, "_companion_version", return_value="")):
            report = {one.about: one for one in doctor._companions()}
        self.assertEqual(set(report), {"skillshare", "ollama", "jao"})
        for name, finding in report.items():
            self.assertEqual(finding.state, NOTE, name)
            self.assertIn("skipped", finding.said)

    def test_ollama_rejects_version_inside_malformed_token(self) -> None:
        done = subprocess.CompletedProcess(["/bin/ollama", "--version"], 0, "ollama version is ١.٢.٣-1.2.3\n", "")
        with (mock.patch.object(doctor, "on_path", {"ollama": "/bin/ollama"}.get),
              mock.patch.object(doctor.subprocess, "run", return_value=done)):
            report = {one.about: one for one in doctor._companions()}
        self.assertEqual(report["ollama"].state, NOTE)
        self.assertIn("unrecognized version interface", report["ollama"].said)

    def test_enabled_jao_owns_model_selection(self) -> None:
        plugins = [{"id": "jao-orchestrator@example", "enabled": True, "version": "1.2.3"}]
        with mock.patch.object(doctor, "_listed", return_value=plugins):
            result = doctor._jao_status("/bin/claude")
        self.assertEqual(result.state, "ok")
        self.assertIn("version 1.2.3", result.said)
        self.assertIn("Gungye Wiki defers", result.said)

    def test_jao_rejects_invalid_plugin_versions(self) -> None:
        for version in ("1.2.3-01+build", "01.2.3+build", "١.٢.٣-rc.1+build"):
            plugins = [{"id": "jao-orchestrator@example", "enabled": True, "version": version}]
            with self.subTest(version=version), mock.patch.object(doctor, "_listed", return_value=plugins):
                result = doctor._jao_status("/bin/claude")
                self.assertEqual(result.state, NOTE)
                self.assertIn("unrecognized plugin version", result.said)

    def test_jao_accepts_valid_plugin_versions(self) -> None:
        for version in ("1.2.3-0+001", "1.2.3-rc01+001"):
            plugins = [{"id": "jao-orchestrator@example", "enabled": True, "version": version}]
            with self.subTest(version=version), mock.patch.object(doctor, "_listed", return_value=plugins):
                result = doctor._jao_status("/bin/claude")
                self.assertEqual(result.state, "ok")
                self.assertIn("compatible plugin-list interface", result.said)


class QueryJSONTest(_Settings):
    def test_filtered_pages_include_field_values(self) -> None:
        shop = self.kb("a/kb")
        ctx = load_kb_context(str(shop), sources="skip")
        rows = Rows.empty()
        for key in ("one", "two"):
            rows.upsert("node", {"id": f"decision.{key}", "type": "decision", "label": key, "summary": "Example",
                                 "attrs_json": '{"state":"open"}', "origin": "agent", "confidence": "heuristic"})
        with ctx.codec.change(str(ctx.dump_dir)) as unit:
            unit.become(rows, of=unit.mark())
            self.assertFalse(unit.keep(Why()))
        base = ["--kb", str(shop), "--json", "--type", "decision", "--limit", "1", "--offline"]
        code, out, err = run(query, *base)
        self.assertEqual(code, 0, err)
        page = json.loads(out)
        self.assertEqual(page["filter"][0]["matched"], 2)
        self.assertEqual(len(page["facts"]), 1)
        self.assertEqual(page["facts"][0]["fields"]["state"], "open")
        cursor = page["filter"][0]["next"]
        self.assertEqual(cursor, page["facts"][0]["id"])
        code, out, err = run(query, *base, "--after", cursor)
        self.assertEqual(code, 0, err)
        second = json.loads(out)
        self.assertEqual(second["filter"][0]["matched"], 2)
        self.assertEqual(len(second["facts"]), 1)
        self.assertNotEqual(second["facts"][0]["id"], cursor)
        self.assertFalse(second["filter"][0].get("next"))


class DoctorTest(_Settings):
    def setUp(self) -> None:
        super().setUp()
        self.found = {"uv": sys.executable}  # `python --version` ends with 0 as well
        self.enterContext(mock.patch.object(doctor, "on_path", self.found.get))
        self.enterContext(mock.patch.object(doctor.Doctor, "servers", lambda _: iter(())))
        self.enterContext(mock.patch.object(doctor, "_git_says", return_value=""))  # these tests may run on any branch

    def asked(self) -> tuple[int, dict[str, dict[str, str]]]:
        code, out, err = run(gye, "doctor", "--json")
        said = json.loads(out)
        self.assertEqual((said["ok"], said["wrong"] == 0), (code == 0, code == 0), err)
        return code, {one["about"]: one for one in said["findings"]}

    def test_a_pack_inside_the_kb_folder_is_found(self) -> None:
        kb = self.kb("a/kb", "shop")
        pack = kb / "pack"
        shutil.copytree(ROOT / "packs" / "code-repo", pack)
        toml = kb / "kb.toml"
        text = toml.read_text(encoding="utf-8")
        toml.write_text(re.sub(r'pack = \[[^\]]+\]', 'pack = ["pack"]', text), encoding="utf-8")
        found = doctor.Doctor()._fit(kb, "shop", "shop")
        self.assertEqual(found.state, "ok", found)
        self.assertIn("fits this program", found.said)

    def test_all_fits(self) -> None:
        self.enterContext(mock.patch.object(doctor, "output_code_page", lambda: 0))  # that of this computer tells nothing here
        self.kb("a/kb", "shop")
        code, found = self.asked()
        self.assertEqual((code, found["kb shop"]["state"]), (0, "ok"), found)
        notes = {name for name, one in found.items() if one["state"] == NOTE}
        self.assertEqual(notes, {"gye", "guard", "text shop", "jao", "ollama", "skillshare"})
        code, out, _ = run(gye, "doctor")
        self.assertEqual(code, 0)
        self.assertTrue(out.endswith("ok doctor everything fits\n"), out)

    def test_no_lsp_and_fast_skip_servers(self) -> None:
        self.enterContext(mock.patch.object(doctor, "output_code_page", lambda: 0))
        with mock.patch.object(doctor.Doctor, "servers", side_effect=AssertionError("servers should not run")):
            for flag in ("--no-lsp", "--fast"):
                with self.subTest(flag=flag):
                    code, out, err = run(gye, "doctor", flag, "--json")
                    self.assertEqual(code, 0, out + err)
                    findings = {one["about"]: one for one in json.loads(out)["findings"]}
                    self.assertEqual(findings["language servers"]["state"], NOTE)
                    self.assertIn("--no-lsp", findings["language servers"]["said"])

    def test_global_plugin_guard_recognized_outside_root(self) -> None:
        self.enterContext(mock.patch.object(doctor, "output_code_page", lambda: 0))
        plugin_dir = self.top / "home" / ".gemini" / "config" / "plugins" / "gungye-wiki"
        (plugin_dir / "gungye_wiki").mkdir(parents=True)
        (plugin_dir / "scripts").mkdir(parents=True)
        (plugin_dir / "gungye_wiki" / "__init__.py").write_text(f'__version__ = "{__version__}"\n', encoding="utf-8")
        (plugin_dir / "scripts" / "gye.py").write_text("", encoding="utf-8")
        (plugin_dir / "hooks.json").write_text('{"hook": "agent-src/hooks/guard.py"}\n', encoding="utf-8")
        shutil.copytree(ROOT / "agent-src" / "hooks", plugin_dir / "agent-src" / "hooks", ignore=shutil.ignore_patterns("__pycache__"))

        code, out, err = run(gye, "doctor", "--no-lsp", "--json")
        self.assertEqual(code, 0, out + err)
        findings = {one["about"]: one for one in json.loads(out)["findings"]}
        self.assertEqual(findings["guard"]["state"], "ok", findings["guard"])
        self.assertIn("Antigravity", findings["guard"]["said"])

        (plugin_dir / "agent-src" / "hooks" / "guard.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
        code, out, err = run(gye, "doctor", "--no-lsp", "--json")
        self.assertEqual(code, 1, out + err)
        findings = {one["about"]: one for one in json.loads(out)["findings"]}
        self.assertEqual(findings["guard"]["state"], WRONG, findings["guard"])

    def test_every_listed_kb_and_the_one_of_this_folder(self) -> None:
        newer, older, moved = self.kb("a/kb", "newer"), self.kb("b/kb", "older"), self.kb("c/kb", "moved")
        for kb, form in ((newer, "sqldump-9"), (older, "sqldump-2")):
            text = (kb / "kb.toml").read_text(encoding="utf-8")
            (kb / "kb.toml").write_text(re.sub(r'codec = "[^"]+"', f'codec = "{form}"', text), encoding="utf-8")
        for name in ("row_time", "note", "deleted_row"):  # they belong to the newest form only
            (older / "dumps" / f"{name}.sql").unlink(missing_ok=True)
        os.rename(moved, self.top / "c" / "elsewhere")
        here = self.kb("work/kb", "here", listed=False)
        self.go(here.parent)
        code, found = self.asked()
        self.assertEqual(code, 1)
        self.assertEqual({name: one["state"] for name, one in found.items() if name.startswith("kb ")},
                         {"kb newer": WRONG, "kb older": WRONG, "kb moved": WRONG, "kb kb": "ok"}, found)
        self.assertIn("newer Gungye Wiki", found["kb newer"]["said"])
        self.assertIn("migrate --kb older --format", found["kb older"]["do"])
        self.assertIn("peers add", found["kb moved"]["do"])
        code, _, err = run(gye, "doctor")
        self.assertEqual((code, err), (1, "FAIL doctor 3 of these do not fit: kb moved, kb newer, kb older\n"))

    def test_a_code_repository_that_no_tool_has_read_fails_and_the_command_is_named(self) -> None:
        kb, code = self.kb("a/kb", "shop"), self.top / "code"
        code.mkdir()
        (code / "app.py").write_text("def give_back():\n    return 1\n", encoding="utf-8")
        for words in (("init", "-q", "-b", "main"), ("add", "-A"),
                      ("-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "s")):
            subprocess.run(("git", *words), cwd=code, check=True)
        self.ok(add_source, "app", str(code), "--kind", "code", "--kb", str(kb))
        toml = kb / "kb.toml"
        toml.write_text('refresh = "this computer"\n' + toml.read_text(encoding="utf-8"), encoding="utf-8")
        status, found = self.asked()
        self.assertEqual({about: one["state"] for about, one in found.items() if about.endswith(" shop") and one["state"] not in ("ok", NOTE)},
                         {"read shop": WRONG}, found)
        self.assertEqual(status, 1)
        self.assertIn("app", found["read shop"]["said"])
        self.assertIn("extract --source app --kb shop", found["read shop"]["do"])
        for command in (fetch, extract):
            self.ok(command, "--kb", str(kb))
        self.assertNotIn(WRONG, [f.state for f in doctor._content(kb, "shop", "shop", "gye")])

    def test_a_kb_with_sources_and_no_word_on_where_it_is_refreshed_is_told(self) -> None:
        kb, documents = self.kb("a/kb", "shop"), self.top / "documents"
        documents.mkdir()
        self.ok(add_source, "notes", str(documents), "--kind", "doc", "--kb", str(kb))
        said = self.asked()[1]["refresh shop"]
        self.assertEqual(said["state"], NOTE, said)
        self.assertIn("sync schedule --kb shop", said["do"])
        self.assertEqual({about: state for about, (state, _) in self.told(kb).items()}, {"refresh shop": NOTE})
        toml = kb / "kb.toml"
        toml.write_text('refresh = "this computer, cron"\n' + toml.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertNotIn("refresh shop", self.asked()[1])

    def told(self, kb: Path) -> dict[str, tuple[str, str]]:
        """What doctor says of this one wiki beside what fits, and beside the texts: a copy of an example lies here without its originals."""
        return {f.about: (f.state, f.do) for f in doctor.Doctor().kb(kb, "shop", "shop") if f.state != "ok" and f.about != "text shop"}

    def not_on(self, team: bool = False, remote: bool = False) -> tuple[str, str]:
        """What doctor says of the push check of a wiki in a repository that was made later, so it has none yet."""
        kb = self.kb("a/kb", "shop")
        subprocess.run(("git", "init", "-q", str(kb.parent)), check=True)
        if remote:
            subprocess.run(("git", "-C", str(kb.parent), "remote", "add", "origin", "https://git.example.org/team/shop.git"), check=True)
        if team:
            toml = kb / "kb.toml"
            toml.write_text("team = true\n" + toml.read_text(encoding="utf-8"), encoding="utf-8")
        found = self.told(kb)
        self.assertEqual(list(found), ["push shop"], found)
        self.assertIn("push_check.py --on --kb", found["push shop"][1])
        return found["push shop"]

    def test_one_person_without_a_remote_gets_a_note_and_nothing_once_the_check_is_on(self) -> None:
        self.assertEqual(self.not_on()[0], NOTE)
        self.ok(push_check, "--on", "--kb", str(self.top / "a" / "kb"))
        self.assertEqual(self.told(self.top / "a" / "kb"), {})

    def test_custom_push_hook_gets_manual_instructions_without_edits(self) -> None:
        kb = self.kb("a/kb", "shop")
        subprocess.run(("git", "init", "-q", str(kb.parent)), check=True)
        hook = kb.parent / ".git" / "hooks" / "pre-push"
        original = b"#!/bin/sh\n# my own checks\n"
        hook.write_bytes(original)

        warning = push_check.missing_push_check(kb)
        state, action = self.told(kb)["push shop"]
        self.assertEqual(state, WRONG)
        for message in (warning, action):
            self.assertIn("add this one line", message)
            self.assertIn(push_check.LINE, message.splitlines())
            self.assertIn("push_check.py --on --kb", message)
            self.assertIn("to install the companion file", message)
        helper = hook.parent.parent / "gungye-wiki-pre-push"
        self.assertFalse(helper.exists())
        self.assertEqual(hook.read_bytes(), original)

        linked = b"#!/bin/sh\n" + push_check.LINE.encode("utf-8") + b"\n# my own checks\n"
        hook.write_bytes(linked)
        warning = push_check.missing_push_check(kb)
        state, action = self.told(kb)["push shop"]
        self.assertEqual(state, WRONG)
        self.assertIn("local companion file is missing", warning)
        status = self.ok(push_check, "--status", "--kb", str(kb))
        self.assertIn("local companion file is missing", status)
        for message in (warning, action, status):
            self.assertIn("push_check.py --on --kb", message)
            self.assertNotIn("add this one line", message)
        self.assertFalse(helper.exists())
        self.assertEqual(hook.read_bytes(), linked)

        self.ok(push_check, "--on", "--kb", str(kb))
        self.assertTrue(helper.is_file())
        self.assertEqual(hook.read_bytes(), linked)
        self.assertEqual(self.told(kb), {})

    def test_one_person_with_a_remote_gets_a_fault(self) -> None:
        self.assertEqual(self.not_on(remote=True)[0], WRONG)

    def test_a_team_without_a_remote_gets_a_fault(self) -> None:
        self.assertEqual(self.not_on(team=True)[0], WRONG)

    def test_a_team_with_a_remote_gets_a_fault(self) -> None:
        self.assertEqual(self.not_on(team=True, remote=True)[0], WRONG)

    def test_what_a_person_switched_off_is_a_note_for_them_and_a_fault_for_a_team(self) -> None:
        said = "note push check: you switched it off; run uv run scripts/push_check.py --on --kb x"
        with mock.patch.object(push_check, "missing_push_check", return_value=said):
            self.assertEqual(self.not_on(remote=True)[0], NOTE)
            toml = self.top / "a" / "kb" / "kb.toml"
            toml.write_text("team = true\n" + toml.read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual(self.told(toml.parent)["push shop"][0], WRONG)

    def test_a_remote_that_cannot_be_looked_for_counts_as_one(self) -> None:
        with mock.patch.object(push_check.GitPushHook, "has_remote", side_effect=OSError("no answer"), create=True):
            self.assertEqual(self.not_on()[0], WRONG)

    def test_one_person_or_a_team_and_where_it_is_refreshed_are_written_when_asked_for(self) -> None:
        kb = self.top / "a" / "kb"
        self.ok(init, "--pack", "packs/code-repo", "--kb", str(kb))
        said = (kb / "kb.toml").read_text(encoding="utf-8")
        self.assertNotIn("team", said)
        self.assertNotIn("refresh", said)
        self.ok(init, "--pack", "packs/code-repo", "--kb", str(kb), "--force", "--team", "--refresh", '서버 "one", cron')
        self.ok(init, "--pack", "packs/code-repo", "--kb", str(kb), "--force")  # starting over keeps both
        cfg = LocalFS(ROOT).read_kb_config(str(kb))
        self.assertEqual((cfg.team, cfg.refresh), (True, '서버 "one", cron'))

    def test_a_line_on_the_team_or_the_refresh_that_cannot_be_meant_is_named(self) -> None:
        kb = self.kb("a/kb", "shop")
        toml = kb / "kb.toml"
        before = toml.read_text(encoding="utf-8")
        for line, word in (('team = "yes"\n', "team is true or false"), ("refresh = 5\n", "refresh is one line"),
                           ('refresh = """a\nb"""\n', "refresh is one line"), ('missed = "yes"\n', """missed is "on" or "off", not 'yes'"""),
                           ('fallback_ok = 1\n', r'\[fallback_ok\] takes lines like <source> = "<why>"'),
                           ('personal_data = 1\n', r"\[personal_data\] is a table")):
            with self.subTest(line=line):
                toml.write_text(line + before, encoding="utf-8")
                found = self.told(kb)
                self.assertEqual(found["kb shop"][0], WRONG)
                with self.assertRaisesRegex(ValueError, word):
                    LocalFS(ROOT).read_kb_config(str(kb))
        for pack in ("[]", "1", '" "', '["a", ""]'):
            with self.subTest(pack=pack):
                toml.write_text(re.sub(r"(?m)^pack = .*$", f"pack = {pack}", before), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "pack is one folder, or a list of folders like pack = "):
                    LocalFS(ROOT).read_kb_config(str(kb))

    def test_a_key_that_nobody_reads_is_named_with_its_place_and_is_no_error(self) -> None:
        kb = self.kb("a/kb", "shop")
        toml = kb / "kb.toml"  # as init writes it, it ends below [kb]
        toml.write_text('timezone = "Asia/Seoul"\nteem = true\n' + toml.read_text(encoding="utf-8") + 'team = true\n'
                        '[personal_data]\nrefresh = "x"\n[fallback_ok]\nrefresh = "cron"\n[newer]\nmissed = "on"\n', encoding="utf-8")
        said = (
            "timezone stands above the first table; it is read below [kb]",
            "teem stands above the first table, and this version reads no such setting",
            "team stands below [kb]; it is read above the first table",
            "refresh stands below [personal_data]; it is read above the first table",
            "refresh stands below [fallback_ok]; it is read above the first table",
            "[newer] is a table that this version does not read",
            "missed stands below [newer]; it is read above the first table")
        cfg = LocalFS(ROOT).read_kb_config(str(kb))
        self.assertEqual((sorted(cfg.unread), cfg.team), (sorted(said), False))
        found = [f for f in doctor.Doctor().kb(kb, "shop", "shop") if f.state != "ok" and f.about != "text shop"]
        self.assertEqual([(f.about, f.state, f.said) for f in found], [("settings shop", NOTE, "; ".join(cfg.unread))])

    def test_check_names_a_key_that_nobody_reads_and_does_not_fail_for_it(self) -> None:
        kb = self.kb("a/kb", "shop")
        toml = kb / "kb.toml"
        code, out, err = run(check, "--kb", str(kb))
        toml.write_text(toml.read_text(encoding="utf-8") + "team = true\n\n[personal]\npatterns = []\n", encoding="utf-8")
        again = run(check, "--kb", str(kb))
        self.assertEqual(again[0], code, out + err)
        self.assertIn(f"WARN {toml}: team stands below [kb]; it is read above the first table\n", again[1], again[2])
        self.assertIn(
            f"WARN {toml}: [personal] is a table that this version does not read; did you mean [personal_data]?\n",
            again[1],
            again[2],
        )

    def test_dumps_of_a_newer_version(self) -> None:
        shop = self.kb("a/kb", "shop")
        (shop / "dumps" / "tomorrow.sql").write_text("", encoding="utf-8")
        code, found = self.asked()
        self.assertEqual(code, 1)
        self.assertIn("shop was written by a newer Gungye Wiki", found["kb shop"]["said"])
        self.assertEqual(found["kb shop"]["do"], doctor.how_to_update(doctor.kind_of(ROOT), str(ROOT)))

    def test_a_default_that_is_gone_and_a_list_that_cannot_be_read(self) -> None:
        shop = self.kb("a/kb", "shop")
        self.ok(default, "shop")
        os.rename(shop, self.top / "a" / "elsewhere")
        code, found = self.asked()
        self.assertEqual((code, found["default"]["state"], found["kb shop"]["state"]), (1, WRONG, WRONG))
        (self.top / "settings" / "knowledge-bases.toml").write_text("[", encoding="utf-8")
        code, found = self.asked()
        self.assertEqual((code, found["your list"]["state"]), (1, WRONG))

    def test_a_windows_console_that_does_not_read_utf8(self) -> None:
        for page, told in ((949, True), (65001, False), (0, False)):  # 0: there is no console
            with self.subTest(page), mock.patch.object(doctor, "output_code_page", lambda page=page: page):
                code, found = self.asked()
                self.assertEqual((code, "console" in found), (0, told))
                if told:
                    self.assertEqual(found["console"]["state"], NOTE)
                    self.assertIn("949", found["console"]["said"])
                    self.assertIn("[Console]::OutputEncoding = [Text.Encoding]::UTF8", found["console"]["do"])

    def test_only_windows_is_asked_for_its_code_page(self) -> None:
        windll = mock.Mock()
        windll.kernel32.GetConsoleOutputCP.return_value = 949
        with mock.patch.object(ctypes, "windll", windll, create=True):
            for system, page in (("darwin", 0), ("linux", 0), ("win32", 949)):
                with self.subTest(system), mock.patch.object(sys, "platform", system):
                    self.assertEqual(doctor.output_code_page(), page)
        self.assertEqual(windll.kernel32.GetConsoleOutputCP.call_count, 1)

    def test_uv_that_is_missing(self) -> None:
        del self.found["uv"]
        code, found = self.asked()
        self.assertEqual((code, found["uv"]["state"]), (0, NOTE))
        self.assertNotIn("uv run", found["gye"]["do"])
        shim = self.top / "gye"
        shim.write_text(f"#!/bin/sh\n# {gye._MARK}\nexec uv run --project '{ROOT}' 'x' \"$@\"\n", encoding="utf-8")
        self.found["gye"] = str(shim)
        code, found = self.asked()
        self.assertEqual((code, found["uv"]["state"]), (1, WRONG), "the command gye starts uv")

    def test_the_guard_is_tried_in_the_folder_of_the_program(self) -> None:
        self.go(ROOT / "tests")
        self.assertEqual(self.asked()[1]["guard"]["state"], "ok")
        with mock.patch.dict(doctor._HOOKS, {"Codex": "no/such/file.json"}):
            self.assertIn("not set up for Codex", self.asked()[1]["guard"]["said"])
        with mock.patch.object(doctor, "_GUARD", "scripts/no_guard.py"):
            code, found = self.asked()
        self.assertEqual((code, found["guard"]["state"]), (1, WRONG))

    def test_the_guard_of_the_plugin_is_tried_from_any_folder(self) -> None:
        self.go(self.top)
        with mock.patch.object(doctor, "kind_of", return_value="plugin"):
            found = self.asked()[1]["guard"]
            self.assertEqual((found["state"], "of the plugin works" in found["said"]), ("ok", True))
            with mock.patch.dict(doctor._PLUGIN_HOOKS, {"Antigravity": "no/such/file.json"}):
                self.assertIn("no guard for Antigravity", self.asked()[1]["guard"]["said"])

    def test_it_leaves_nothing_behind_and_asks_nobody(self) -> None:
        shop = self.kb("a/kb", "shop")
        shutil.rmtree(shop / ".state", ignore_errors=True)

        def all_files() -> dict[str, tuple[int, int]]:
            return {str(p): (p.stat().st_mtime_ns, p.stat().st_size) for p in self.top.rglob("*")}

        before = all_files()
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network")), mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError("network")):
            self.assertEqual(self.asked()[0], 0)
        self.assertEqual(all_files(), before)

    def test_with_a_name_it_is_the_check_of_language_servers_as_before(self) -> None:
        with mock.patch.object(lsp, "_doctor", return_value=0) as asked:
            self.assertEqual(run(gye, "doctor", "java")[0], 0)
            self.assertEqual([server.name for server in asked.call_args[0][0]], ["java"])

    def test_gye_doctor_uses_the_package_environment_when_available(self) -> None:
        fake = (["/fake/venv/python", "-I", str(ROOT / "scripts" / "doctor.py")], {"A": "1"})
        done: subprocess.CompletedProcess[str] = subprocess.CompletedProcess(fake[0], 0)
        with (
            mock.patch.object(gye.parser_packages, "start_plain", return_value=fake),
            mock.patch.object(gye.subprocess, "run", return_value=done) as started,
        ):
            self.assertEqual(gye.main(["doctor", "--json"]), 0)
        self.assertEqual(started.call_args[0][0], [*fake[0], "--json"])
        self.assertEqual(started.call_args[1]["env"], fake[1])

    def test_packages_missing_in_plugin_mode_does_not_suggest_uv_run(self) -> None:
        from gungye_wiki.adapters import parser_packages
        from gungye_wiki.adapters import program
        from scripts import _python

        with (
            mock.patch.object(_python, "find_spec", return_value=None),
            mock.patch.object(parser_packages, "missing", return_value=""),
            mock.patch.object(parser_packages, "certificate_advice", return_value=""),
            mock.patch.object(program, "kind_of", return_value="plugin"),
            mock.patch.object(program, "starter", return_value="gye"),
        ):
            said = _python.packages_missing()
        self.assertNotIn("uv run scripts/", said)
        self.assertIn("gye install parsers --yes", said)

    def test_guard_probe_works_without_examples_folder(self) -> None:
        with mock.patch.object(doctor, "ROOT", self.top / "no-examples"):
            target = self.top / "no-examples"
            shutil.copytree(ROOT / "agent-src" / "hooks", target / "agent-src" / "hooks")
            shutil.copytree(ROOT / "gungye_wiki", target / "gungye_wiki", ignore=shutil.ignore_patterns("__pycache__"))
            self.assertEqual(doctor.Doctor()._tried(True), "")

    def test_content_resolves_pack_relative_to_kb_folder(self) -> None:
        kb = self.kb("proj/kb", "proj")
        pack = kb.parent / "packs" / "custom"
        shutil.copytree(ROOT / "packs" / "code-repo", pack)
        toml = kb / "kb.toml"
        toml.write_text(re.sub(r'pack = \[[^\]]+\]', 'pack = ["packs/custom"]', toml.read_text(encoding="utf-8")), encoding="utf-8")
        found = list(doctor._content(kb, "proj", "proj", "gye"))
        self.assertEqual(found, [], found)

    def test_doctor_kb_option_checks_only_named_kb_and_routes_via_gye(self) -> None:
        shop = self.kb("a/kb", "shop")
        self.kb("b/kb", "other")
        fake = (["/fake/venv/python", "-I", str(ROOT / "scripts" / "doctor.py")], {"A": "1"})
        done: subprocess.CompletedProcess[str] = subprocess.CompletedProcess(fake[0], 0)
        with (
            mock.patch.object(gye.parser_packages, "start_plain", return_value=fake),
            mock.patch.object(gye.subprocess, "run", return_value=done) as started,
        ):
            self.assertEqual(gye.main(["doctor", "--kb", "shop", "--json"]), 0)
        self.assertEqual(started.call_args[0][0], [*fake[0], "--kb", "shop", "--json"])
        code, out, err = run(gye, "doctor", "--kb", str(shop), "--json")
        self.assertEqual(code, 0, err)
        abouts = {f["about"] for f in json.loads(out)["findings"]}
        self.assertIn("kb shop", abouts)
        self.assertNotIn("kb other", abouts)

    def test_posix_shim_sets_venv_outside_clone_and_adds_user_bin_fallback(self) -> None:
        non_clone = self.top / "ver" / "0.8.3"
        non_clone.mkdir(parents=True)
        (non_clone / "uv.lock").write_text("lock", encoding="utf-8")
        with mock.patch.object(gye, "ROOT", non_clone), mock.patch.object(gye.parser_packages, "kind_of", return_value="copy"):
            posix = gye._shim_text(False)
        self.assertIn("$HOME/.local/bin", posix)
        self.assertIn("UV_PROJECT_ENVIRONMENT=", posix)
        clone = self.top / "clone"
        (clone / ".git").mkdir(parents=True)
        (clone / "uv.lock").write_text("lock", encoding="utf-8")
        with mock.patch.object(gye, "ROOT", clone), mock.patch.object(gye.parser_packages, "kind_of", return_value="clone"):
            self.assertNotIn("UV_PROJECT_ENVIRONMENT=", gye._shim_text(False))

    def test_plugins_finding_reports_drifted_versions_and_self_prints_folder(self) -> None:
        from scripts import self as self_script

        fake_plugins = [("Claude Code", Path("/tmp/fake-claude"), "0.8.1")]
        with mock.patch.object(doctor, "installed_plugins", return_value=fake_plugins):
            found = list(doctor.Doctor().plugins())
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].state, NOTE)
        self.assertIn("Claude Code is 0.8.1", found[0].said)
        code, out, _ = run(self_script)
        self.assertEqual(code, 0)
        self.assertIn(f"folder: {ROOT.resolve()}", out)
        # Control characters in plugin paths are sanitized to one line, and symlinked version files are ignored.
        bad_plugins = [("Claude Code", Path("/tmp/bad\nline"), "0.8.1")]
        with mock.patch.object(doctor, "installed_plugins", return_value=bad_plugins):
            found = list(doctor.Doctor().plugins())
        self.assertNotIn("\n", found[0].said)
        link_root = self.top / "symlinked-plugin"
        (link_root / "gungye_wiki").mkdir(parents=True)
        (link_root / "scripts").mkdir(parents=True)
        (link_root / "scripts" / "gye.py").write_text("", encoding="utf-8")
        outside = self.top / "outside.py"
        outside.write_text('__version__ = "9.9.9"\n', encoding="utf-8")
        (link_root / "gungye_wiki" / "__init__.py").symlink_to(outside)
        self.assertEqual(version_in(link_root), "")


class ServersTest(_Settings):
    def test_one_that_is_not_installed_is_no_fault_and_one_that_fails_is(self) -> None:
        names = list(lsp.load_catalog())[:2]
        rows = [{"name": names[0], "installed": "1"}, {"name": names[1], "installed": ""}]
        for ok, state in ((True, "ok"), (False, WRONG)):
            with mock.patch.object(lsp, "_servers", return_value=rows), mock.patch.object(lsp, "_examine", return_value=(ok, f"{'ok' if ok else 'FAIL'} {names[0]} said")) as asked:
                found = list(doctor.Doctor().servers())
            self.assertEqual([one.state for one in found], [NOTE, state])
            self.assertEqual((asked.call_count, found[1].said), (1, f"{names[0]} said"))


@unittest.skipIf(os.name == "nt", "the command is a shell script here; Windows reads its own form in ReadingTest")
class SideBySideTest(_Settings):
    """Real copies of two versions, each started as its own program."""

    def test_the_new_one_says_that_the_terminal_has_the_old_one_and_the_other_way_round(self) -> None:
        if not (uv := shutil.which("uv")):
            self.skipTest("no uv here")
        old, new = program(self.top / "old", OLD), program(self.top / "new", NEW)
        tools = self.top / "tools"
        tools.mkdir()
        (tools / "uv").symlink_to(uv)
        home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix=".gye-doctor-test-", dir=gye._account_home()))).resolve()
        shims = home / ".local" / "bin"
        env = {**os.environ, "HOME": str(home), "PATH": f"{shims}{os.pathsep}{tools}",
               "GUNGYE_WIKI_HOME": str(self.top / "servers"), "PYTHONDONTWRITEBYTECODE": "1"}

        def start(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run([sys.executable, str(root / "scripts" / "gye.py"), *args], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

        def about(root: Path, what: str) -> tuple[int, dict[str, str]]:
            done = start(root, "doctor", "--json")
            self.assertEqual(done.stderr, "")
            return done.returncode, next(one for one in json.loads(done.stdout)["findings"] if one["about"] == what)

        self.assertEqual(start(old, "setup").returncode, 0)
        self.assertEqual(about(old, "gye")[0], 0)
        shim = shims / "gye"
        now = shim.read_text(encoding="utf-8")
        # A start file without the line that says it is safe.
        shim.write_text(f"#!/bin/sh\n# {gye._MARK}\n{now[now.index('exec uv'):]}", encoding="utf-8")
        code, said = about(old, "gye")
        self.assertEqual((code, "in the open folder" in said["said"], said["do"].endswith(" setup")), (1, True, True), said)
        self.assertEqual(start(old, "setup").returncode, 0)
        self.assertEqual(about(old, "gye")[0], 0)
        code, said = about(new, "gye")
        self.assertEqual((code, said["said"]), (1, f"gye in the terminal is {OLD} ({old}), this program is {NEW}"))
        self.assertTrue(said["do"].endswith(f"{starter(new)} setup"), said["do"])

        self.assertEqual(start(new, "setup").returncode, 0)  # what it said to do
        self.assertEqual(about(new, "gye")[0], 0)
        code, said = about(old, "gye")
        self.assertEqual((code, said["do"]), (1, f"take the newest release and put it in the place of {old}"))

        os.rename(new, self.top / "moved")
        self.assertIn("points to a folder that is gone", about(old, "gye")[1]["said"])

        (old / "gemini-extension.json").write_text(json.dumps({"version": NEW}), encoding="utf-8")
        self.assertIn(f"gemini-extension.json says {NEW}", about(old, "manifests")[1]["said"])


if __name__ == "__main__":
    unittest.main()
