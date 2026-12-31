"""Windows PowerShell installer and launcher contracts."""

from __future__ import annotations

import io
import os
import re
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
    def test_shim_marker_checks_only_a_readable_regular_file(self) -> None:
        text = _INSTALL_PS1.read_text(encoding="utf-8")
        signature = "function Test-ShimMark([string]$Path, [string]$Mark) {"
        self.assertIn(signature, text)
        marker_check = text.split(signature, 1)[1].split("\n}", 1)[0]
        self.assertRegex(marker_check, r"try \{\s+\$item = Get-Item -LiteralPath \$Path -Force -ErrorAction Stop")
        self.assertIn("$item.PSIsContainer -or ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)", marker_check)
        self.assertIn("[System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)", marker_check)
        self.assertIn("New-Object byte[] 4096", marker_check)
        self.assertIn("$stream.Read($buffer, $bytesRead, $buffer.Length - $bytesRead)", marker_check)
        self.assertIn("[System.Text.Encoding]::UTF8.GetString($buffer, 0, $bytesRead)", marker_check)
        self.assertNotIn(".Substring(", marker_check)
        self.assertIn("return $head.Contains($Mark)", marker_check)
        self.assertRegex(marker_check, r"finally \{\s+\$stream\.Dispose\(\)")
        self.assertRegex(marker_check, r"catch \{\s+return \$false")

    def test_activation_failure_restores_the_commands(self) -> None:
        text = _INSTALL_PS1.read_text(encoding="utf-8")
        backup, activation = text.split("$setupRun = Invoke-Native { & $targetCmd setup }", 1)
        self.assertIn(r'$legacy = Join-Path $env:USERPROFILE ".local\bin\anc.cmd"', backup)
        self.assertIn('$legacyBefore = Join-Path $work "anc.before"', backup)
        self.assertIn("$hadCommand = ($null -ne (Get-Item -LiteralPath $command -Force -ErrorAction SilentlyContinue))", backup)
        self.assertIn("$beforeAttrs = $null", backup)
        self.assertIn("$beforeTicks = $null", backup)
        self.assertRegex(
            backup,
            r'if \(Test-ShimMark \$command "gungye-wiki shim, written by scripts/gye\.py setup"\) \{\s+'
            r"\$beforeItem = Get-Item -LiteralPath \$command -Force\s+"
            r"\$beforeAttrs = \$beforeItem.Attributes\s+"
            r"\$beforeTicks = \$beforeItem.LastWriteTimeUtc.Ticks\s+"
            r"Copy-Item -LiteralPath \$command -Destination \$before -Force",
        )
        self.assertRegex(backup, r'if \(Test-ShimMark \$legacy "anchorwiki shim, written by scripts/anc\.py setup"\) \{\s+Copy-Item -LiteralPath \$legacy -Destination \$legacyBefore -Force')
        checks, rollback = activation.split("if ($failure) {", 1)
        self.assertRegex(checks, r"if \(\$setupRun\.ExitCode -ne 0\) \{\s+\$failure =")
        self.assertIn("$versionRun.ExitCode -ne 0", checks)
        self.assertRegex(checks, r"\(Invoke-Native \{ & \$command --help \}\)\.ExitCode -ne 0\) \{\s+\$failure =")
        rollback = rollback.split("Stop-Install $failure", 1)[0]
        self.assertRegex(rollback, r"if \(Test-Path -LiteralPath \$before\) \{\s+try \{")
        self.assertIn("$commandItem = Get-Item -LiteralPath $command -Force -ErrorAction Stop", rollback)
        self.assertIn("$commandItem.PSIsContainer", rollback)
        self.assertIn("$commandItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint", rollback)
        self.assertIn("$commandItem.Attributes -ne $beforeAttrs", rollback)
        self.assertIn("$commandItem.LastWriteTimeUtc.Ticks -ne $beforeTicks", rollback)
        for path in ("before", "command"):
            self.assertIn(f"Get-FileHash -LiteralPath ${path} -Algorithm SHA256 -ErrorAction Stop", rollback)
        self.assertIn("$restore = $beforeHash -ne $commandHash", rollback)
        self.assertRegex(rollback, r"catch \{\s+\$restore = \$true")
        self.assertRegex(rollback, r"if \(\$restore\) \{\s+Remove-Item -LiteralPath \$command -Force -ErrorAction SilentlyContinue\s+Copy-Item -LiteralPath \$before -Destination \$command -Force")
        self.assertIn(".Attributes = $beforeAttrs", rollback)
        self.assertRegex(rollback, r"elseif \(-not \$hadCommand\) \{\s+Remove-Item -LiteralPath \$command -Force -ErrorAction SilentlyContinue")
        self.assertRegex(rollback, r"if \(\(Test-Path -LiteralPath \$legacyBefore\) -and -not \(Test-Path -LiteralPath \$legacy\)\) \{\s+Copy-Item -LiteralPath \$legacyBefore -Destination \$legacy -Force")

    def test_install_ps1_avoids_known_powershell_bugs(self) -> None:
        text = _INSTALL_PS1.read_text(encoding="utf-8")
        # PowerShell parses `$ver:` inside double quotes as a drive-qualified variable reference.
        bad_drive_vars = re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*:", text)
        allowed_scopes = {"$env:", "$script:", "$global:", "$local:", "$private:"}
        bad = [token for token in bad_drive_vars if token.lower() not in allowed_scopes]
        self.assertEqual(bad, [], f"unbraced variable followed by colon in install.ps1: {bad}")
        self.assertIn("${ver}:", text)
        self.assertIn("UTF8Encoding($false)", text)
        self.assertNotIn("Set-Content -LiteralPath (Join-Path $extracted \".shipped\") -Encoding UTF8", text)
        self.assertIn("[Console]::OutputEncoding", text)
        self.assertIn("$OutputEncoding", text)
        self.assertIn("$PSCommandPath", text)
        self.assertIn("throw \"Gungye Wiki: $Message\"", text)
        self.assertIn("& $gyeCmd --version", text)
        self.assertIn("& $targetCmd setup", text)
        self.assertNotIn("cmd.exe /c", text)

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
            home = Path(tmp) / "home"
            bin_dir = home / ".local" / "bin"
            matching_path = str(bin_dir).upper() + "\\"
            out = io.StringIO()
            with (
                mock.patch.object(gye, "windows_shells", return_value=True),
                mock.patch.object(Path, "home", return_value=home),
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
                mock.patch.object(gye, "on_path", return_value=None),
                mock.patch.dict(os.environ, {"PATH": r"C:\Windows\System32"}),
                redirect_stdout(out_missing),
            ):
                code = gye._setup([])
            self.assertEqual(code, 0)
            self.assertIn("to PATH to use it", out_missing.getvalue())
            self.assertIn("$env:Path =", out_missing.getvalue())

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
        self.assertNotEqual(bad_ver.returncode, 0)
        self.assertIn("not a version", bad_ver.stderr)


if __name__ == "__main__":
    unittest.main()
