"""Windows PowerShell installer and launcher contracts."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401
from gungye_wiki.adapters import installation  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from scripts import gye  # noqa: E402

_PS = on_path("pwsh") or on_path("powershell.exe") or on_path("powershell")
_INSTALL_PS1 = ROOT / "install.ps1"


class InstallPs1ContractTest(unittest.TestCase):
    def test_installers_embed_the_same_python(self) -> None:
        ps = _INSTALL_PS1.read_text(encoding="utf-8").split("$source = @'\n", 1)[1].split("\n'@", 1)[0]
        sh = (ROOT / "install.sh").read_text(encoding="utf-8").split("<<'GUNGYE_INSTALLER'\n", 1)[1].split("\nGUNGYE_INSTALLER", 1)[0]
        self.assertEqual(ps, sh)
        compile(ps, "install.ps1 embedded Python", "exec")

    @unittest.skipUnless(os.name == "nt" and _PS and on_path("uv") and on_path("git"), "requires Windows, PowerShell, git and uv")
    def test_windows_activation_preserves_existing_data_and_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve() / "disposable home"
            shims = home / ".local" / "bin"
            shims.mkdir(parents=True)
            command, legacy = shims / "gye.cmd", shims / "anc.cmd"
            target = home / "program data" / "program" / "versions" / "1.0.0"
            scripts = target / "scripts"
            scripts.mkdir(parents=True)
            data = target / "keep.txt"
            data.write_text("mine", encoding="utf-8")
            batch = scripts / "gye.cmd"
            batch.write_text(
                '@echo off\ncopy /y "%~dp0replacement.cmd" "%USERPROFILE%\\.local\\bin\\gye.cmd" >nul\n'
                'del "%USERPROFILE%\\.local\\bin\\anc.cmd"\nexit /b %GYE_TEST_SETUP_EXIT%\n', encoding="ascii",
            )
            # Give the installed shim the same ownership marker as gye setup.
            replacement = scripts / "replacement.cmd"
            replacement.write_text(
                f'@rem gungye-wiki shim, written by scripts/gye.py setup --project "{target}"\n'
                '@if "%1"=="--help" exit /b %GYE_TEST_HELP_EXIT%\n@echo Gungye Wiki 1.0.0 test\n', encoding="utf-8",
            )
            support = ("scripts/gye.py", "scripts/self.py", "gungye_wiki/__init__.py", "pyproject.toml", "uv.lock")
            for name in support:
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            shipped = ("scripts/gye.cmd", "scripts/replacement.cmd", *support)
            index = target / ".shipped"
            canonical = ("\n".join(sorted(shipped)) + "\n").encode("utf-8")
            legacy_index = ("\r\n".join(shipped) + "\r\n").encode("utf-8-sig")
            installer = home / "install.ps1"
            source = _INSTALL_PS1.read_text(encoding="utf-8")
            account_lookup = "return Path(profile.value)"
            self.assertIn(account_lookup, source)
            installer.write_text(source.replace(account_lookup, f"return Path({str(home)!r})"), encoding="utf-8")
            env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "GUNGYE_WIKI_HOME": str(home / "program data"),
                   "GUNGYE_WIKI_SKIP_PLUGINS": "1"}
            args = [_PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(installer), "-Version", "1.0.0"]
            old = b"@rem gungye-wiki shim, written by scripts/gye.py setup\r\n"
            old_legacy = b"@rem anchorwiki shim, written by scripts/anc.py setup\r\n"
            for setup_code, help_code, exit_code in ((23, 0, 1), (0, 24, 1), (0, 0, 0)):
                with self.subTest(setup=setup_code, help=help_code):
                    expected_index = canonical if setup_code else legacy_index
                    index.write_bytes(expected_index)
                    command.write_bytes(old)
                    legacy.write_bytes(old_legacy)
                    done = subprocess.run(args, env={**env, "GYE_TEST_SETUP_EXIT": str(setup_code),
                                                    "GYE_TEST_HELP_EXIT": str(help_code)},
                                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
                    self.assertEqual(done.returncode, exit_code, done.stderr)
                    self.assertEqual(index.read_bytes(), expected_index)
                    self.assertEqual(data.read_text(encoding="utf-8"), "mine")
                    self.assertFalse((home / ".gungye-wiki-install.lock").exists())
                    if exit_code:
                        self.assertEqual(command.read_bytes(), old)
                        self.assertEqual(legacy.read_bytes(), old_legacy)
                    else:
                        self.assertEqual(command.read_bytes(), replacement.read_bytes())
                        self.assertFalse(legacy.exists())

    def test_not_shipped_handles_utf8_bom_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("hi\n", encoding="utf-8")
            (root / "extra.txt").write_text("own\n", encoding="utf-8")
            (root / installation.SHIPPED).write_bytes(b"\xef\xbb\xbfREADME.md\n")
            self.assertEqual(installation.not_shipped(root), ["extra.txt"])

    def test_windows_shim_uses_archive_bootstrap(self) -> None:
        shim = gye._shim_text(True)
        for launcher in (shim, (ROOT / "scripts" / "gye.cmd").read_text(encoding="utf-8")):
            self.assertIn('set "PYTHONUTF8=1"', launcher)
            self.assertIn("python find --no-project --no-config --no-python-downloads", launcher)
            self.assertIn("python install 3.13", launcher)
            self.assertNotIn("python find --system", launcher)
            self.assertNotIn("%~1", launcher)
            self.assertEqual(launcher.count("%*"), 1)
            self.assertIn("exit /b %errorlevel%", launcher)

    def test_windows_shim_passes_user_arguments_as_a_list(self) -> None:
        args = ["doctor", 'a space "quote" & caret^ percent%']
        uv = r"C:\tools\uv.exe"
        with (
            mock.patch.object(gye.parser_packages, "environment", return_value=None),
            mock.patch.object(gye, "on_path", return_value=uv) as lookup,
            mock.patch.object(gye.subprocess, "run", return_value=mock.Mock(returncode=7)) as run,
            mock.patch.dict(os.environ, {"UV_PROJECT_ENVIRONMENT": "relative"}),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(gye._windows_shim_start(args), 7)
        lookup.assert_called_once_with("uv.exe")
        command, = run.call_args.args
        self.assertEqual(command, [uv, "run", "--project", str(ROOT), str(ROOT / "scripts" / "gye.py"), *args])
        self.assertFalse(run.call_args.kwargs.get("shell", False))

    def test_windows_shim_starts_a_complete_cache_without_uv(self) -> None:
        cache = Path("C:/cache/parsers")
        args = ["ask", "one & two"]
        with (
            mock.patch.object(gye.parser_packages, "environment", return_value=cache),
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch.object(gye, "on_path") as lookup,
            mock.patch.object(gye.subprocess, "run", return_value=mock.Mock(returncode=0)) as run,
            mock.patch.dict(os.environ, {"UV_PROJECT_ENVIRONMENT": ""}),
        ):
            self.assertEqual(gye._windows_shim_start(args), 0)
        lookup.assert_not_called()
        run.assert_called_once_with(
            [str(cache / "Scripts" / "python.exe"), "-I", "-X", "utf8", str(ROOT / "scripts" / "gye.py"), *args],
            check=False,
        )

    def test_setup_windows_path_check_is_case_and_slash_insensitive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            home.mkdir()
            bin_dir = home / ".local" / "bin"
            matching_path = str(bin_dir).upper() + "\\"
            out = io.StringIO()
            with (
                mock.patch.object(gye, "windows_shells", return_value=True),
                mock.patch.object(Path, "home", return_value=home),
                mock.patch.object(gye, "_account_home", return_value=home),
                mock.patch.object(gye, "on_path", return_value=None),
                mock.patch.dict(os.environ, {"PATH": matching_path}),
                redirect_stdout(out),
            ):
                code = gye._setup([])
            self.assertEqual(code, 0)
            self.assertNotIn("to PATH to use it", out.getvalue())

            out_missing = io.StringIO()
            with (
                mock.patch.object(gye, "windows_shells", return_value=True),
                mock.patch.object(Path, "home", return_value=home),
                mock.patch.object(gye, "_account_home", return_value=home),
                mock.patch.object(gye, "on_path", return_value=None),
                mock.patch.dict(os.environ, {"PATH": r"C:\Windows\System32"}),
                redirect_stdout(out_missing),
            ):
                code = gye._setup([])
            self.assertEqual(code, 0)
            self.assertIn("to PATH to use it", out_missing.getvalue())
            self.assertIn("$env:Path =", out_missing.getvalue())

    def test_direct_setup_refuses_a_linked_bin_directory(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            home, external = root / "home", root / "external"
            (home / ".local").mkdir(parents=True)
            external.mkdir()
            try:
                (home / ".local" / "bin").symlink_to(external, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"directory symlinks are unavailable: {error}")
            with (
                mock.patch.object(Path, "home", return_value=home),
                mock.patch.object(gye, "_account_home", return_value=home),
                redirect_stderr(io.StringIO()) as error,
            ):
                self.assertEqual(gye._setup([]), 1)
                self.assertIn("linked shim path", error.getvalue())
            self.assertEqual(list(external.iterdir()), [])

    @unittest.skipUnless(_PS, "no PowerShell here")
    def test_install_ps1_parses_and_rejects_bad_version_in_powershell(self) -> None:
        assert _PS is not None
        parse_cmd = (
            "$tokens = $null; $errors = $null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{str(_INSTALL_PS1).replace(chr(39), chr(39) * 2)}', [ref]$tokens, [ref]$errors); "
            "if ($errors -and $errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        parsed = subprocess.run(
            [_PS, "-NoProfile", "-Command", parse_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(parsed.returncode, 0, parsed.stderr or parsed.stdout)

        bad_ver = subprocess.run(
            [_PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_INSTALL_PS1), "-Version", "not-a-version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(bad_ver.returncode, 1, bad_ver.stderr)
        self.assertIn("not a version", bad_ver.stderr)

        piped = subprocess.run(
            [_PS, "-NoProfile", "-Command", "$env:GUNGYE_WIKI_VERSION = 'not-a-version'; "
             "try { Invoke-Expression ([Console]::In.ReadToEnd()); exit 2 } catch { exit 1 }"],
            input=_INSTALL_PS1.read_text(encoding="utf-8"), capture_output=True,
            encoding="utf-8", errors="replace", check=False,
        )
        self.assertEqual(piped.returncode, 1, piped.stderr)
        self.assertIn("not a version", piped.stderr)


if __name__ == "__main__":
    unittest.main()
