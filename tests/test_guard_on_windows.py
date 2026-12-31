r"""Both guards, read as on Windows, on every system: paths with backslashes, shares, PowerShell and cmd.exe.

`Z:` and `\\server\share` are the folder of the test. All names are invented.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest import mock

from tests import test_plugin_guard as others
from tests.test_guard import guard
from tests.test_plugin_guard import plugin_guard

REFUSED = r"""Remove-Item Z:\team\wiki\kb.db
remove-item -Force -Path "Z:\team\wiki\kb.db"
Remove-Item -LiteralPath 'Z:\team\wiki\dumps' -Recurse
REMOVE-ITEM Z:\team\wiki -Recurse -Force
rm -r -fo Z:/team/wiki
rm /z/team/wiki/kb.db
rm \\server\share\team\wiki\kb.db
Remove-Item "\\server\share\team\wiki\kb.db"
del Z:\team\wiki\kb.db
erase Z:\team\wiki\kb.db
rd /s /q Z:\team\wiki
Remove-Item Z:\team\wiki\* -Recurse
Remove-Item -Path "Z:\team\wiki\*" -Recurse -Force
del /q Z:\team\wiki\*.*
Get-ChildItem Z:\team\wiki\* | Remove-Item
ri Z:\notes.txt, Z:\team\wiki\kb.db
Clear-Content Z:\team\wiki\dumps\node.sql
Set-Content Z:\team\wiki\dumps\node.sql "x"
Set-Content -Value "x" -Path:Z:\team\wiki\dumps\node.sql
sc Z:\team\wiki\dumps\node.sql x
ac 'Z:\team\wiki\dumps\node.sql' 'x'
Add-Content Z:\team\wiki\kb.toml 'visibility = "public"'
"x" | Out-File -FilePath Z:\team\wiki\dumps\node.sql -Encoding utf8
"x" | Out-File Z:\team\wiki\dumps\node.sql
"x" > Z:\team\wiki\dumps\node.sql
Get-Date >> "Z:\team\wiki\dumps\node.sql"
Copy-Item notes.md -Destination Z:\team\wiki\dumps\node.sql -Force
Copy-Item -Destination Z:\team\wiki\dumps -Path notes.md
cp notes.md Z:\team\wiki\dumps\
copy /y notes.md Z:\team\wiki\kb.db
Move-Item Z:\team\wiki\kb.db Z:\old.db
mv Z:\team\wiki\kb.db Z:\old.db
Rename-Item Z:\team\wiki\kb.db old.db
New-Item -Path Z:\team\wiki\dumps -Name x.sql -ItemType File
ni Z:\team\wiki\dumps\x.sql
Get-ChildItem Z:\team\wiki\dumps -Filter *.sql | Remove-Item -Force
Get-ChildItem Z:\team\wiki\dumps | ForEach-Object { Remove-Item $_.FullName }
foreach ($f in Get-ChildItem Z:\team\wiki\dumps) { Remove-Item $f }
$k = "Z:\team\wiki"; Remove-Item "$k\kb.db"
Remove-Item (Join-Path "Z:\team\wiki" "kb.db")
$p = Join-Path "Z:\team\wiki" "kb.db"; Remove-Item $p
$p = Join-Path -Path Z:\team\wiki -ChildPath dumps\node.sql; Set-Content -Path $p -Value "x"
[System.IO.File]::WriteAllText("Z:\team\wiki\dumps\node.sql", "x")
Set-Location Z:\team\wiki; Remove-Item kb.db
if (Test-Path Z:\team\wiki\kb.db) { Remove-Item Z:\team\wiki\kb.db }
powershell -NoProfile -ExecutionPolicy Bypass -Command "Remove-Item 'Z:\team\wiki\kb.db'"
pwsh -c "del Z:\team\wiki\kb.db"
cmd /c del Z:\team\wiki\kb.db
cmd.exe /c "echo x > Z:\team\wiki\kb.db"
Remove-Item $env:GUNGYE_WIKI_CONFIG_DIR\knowledge-bases.toml""".splitlines()

ORDINARY = r"""Get-ChildItem -Recurse -Filter *.cs | Select-String "TODO"
Get-ChildItem | Where-Object { $_.Length -gt 1MB } | Sort-Object Length -Descending | Select-Object -First 5
Remove-Item -Recurse -Force .\bin, .\obj -ErrorAction SilentlyContinue
Remove-Item .\dumps\node.sql
del kb.db
rd /s /q dumps
Remove-Item *.pyc
Remove-Item .\build\* -Recurse -Force
Remove-Item * -Recurse
Remove-Item Z:\team\wiki\*.log
Clear-Content Z:\team\wiki\logs\*
Remove-Item Z:\team\wiki\notes\* -Recurse
$p = Join-Path Z:\team\wiki "notes"; Remove-Item "$p\*"
$p = Join-Path . "kb.db"; Remove-Item $p
Get-ChildItem dumps | Remove-Item -Force
Get-ChildItem *.log | ForEach-Object { Remove-Item $_.FullName }
'notes.md' | Remove-Item
Set-Content -Path dumps\node.sql -Value "a,b" -Encoding utf8
"x" | Out-File -FilePath dumps\a.sql -Append
Copy-Item -Path src\* -Destination dist -Recurse -Force
Move-Item kb.db old.db; Rename-Item notes.md read.md
New-Item -ItemType Directory -Force -Path dumps | Out-Null
$env:PATH = "Z:\tools;$env:PATH"; node --version
$x = Get-Content notes.md -Raw; $x -replace 'a', 'b' | Set-Content notes.md
(Get-Content notes.md) | ForEach-Object { $_ -replace 'a','b' } | Set-Content notes.md
@{a=1; b='kb.db'} | ConvertTo-Json | Out-File out.json
if (Test-Path dumps) { Remove-Item dumps -Recurse } else { Write-Host "none" }
foreach ($f in Get-ChildItem *.txt) { Copy-Item $f.FullName "dist\$($f.Name)" }
try { Remove-Item kb.db -ErrorAction Stop } catch { Write-Error $_ } finally { Pop-Location }
[System.IO.File]::WriteAllText("$PWD\notes.md", "x")
Invoke-WebRequest https://example.com/a.zip -OutFile a.zip; Expand-Archive a.zip -DestinationPath a
Start-Process notepad notes.md
powershell -NoProfile -Command "Get-Process | Out-File p.txt"
cmd /c "dir /b > list.txt"
npm run build 2>&1 | Tee-Object -FilePath build.log
git add -A; git commit -m "Remove-Item no longer runs del kb.db"
git log --oneline -5 | Out-String
python -m pytest tests\test_a.py -k "not slow"
docker run --rm -v ${PWD}:/app -w /app node:20 npm test
Set-Location ..; Get-Location
Get-Content Z:\team\wiki\dumps\node.sql -TotalCount 5
Get-ChildItem Z:\team\wiki\dumps
Copy-Item Z:\team\wiki\dumps\node.sql .\x.sql
Set-Content notes.md -Value "Z:\team\wiki\kb.db"
Write-Output "Remove-Item Z:\team\wiki\kb.db"
Select-String -Pattern 'rm Z:\team\wiki\kb.db' -Path notes.md
Get-ChildItem Z:\team\wiki -Filter *.log | Remove-Item
# Remove-Item Z:\team\wiki\kb.db
powershell -EncodedCommand UgBlAG0AbwB2AGUA
Remove-Item $nobody_set_this\kb.db
Remove-Item
Remove-Item (
"$(
@'
`""".splitlines()


class _OnWindows(others._Folders):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(plugin_guard, "_WINDOWS", True))
        real = plugin_guard._local
        top = self.top.as_posix()
        self.enterContext(mock.patch.object(plugin_guard, "_local", lambda path: re.sub(r"^(?:Z:|//server/share)(?=/|$)", lambda _: top, real(path), flags=re.IGNORECASE)))


class PowerShellTest(_OnWindows):
    def judged(self, text: str) -> list[bool]:
        """By the tool that is PowerShell, and by one of which that is not told."""
        return [plugin_guard.judge(tool, {"command": text}, str(self.work)) is not None for tool in ("PowerShell", "Bash")]

    def test_what_people_write_to_change_a_kb(self) -> None:
        for text in (*REFUSED, "Remove-Item `\n  -Path Z:\\team\\wiki\\kb.db `\r\n  -Force", "@'\nx\n'@ | Set-Content Z:\\team\\wiki\\dumps\\node.sql"):
            with self.subTest(text):
                self.assertEqual(self.judged(text), [True, True])

    def test_ordinary_lines_go_on(self) -> None:
        for text in (*ORDINARY, "@'\nRemove-Item Z:\\team\\wiki\\kb.db\n'@ | Set-Content notes.md", "$(" * 400, "`'\"@{" * 99, "a," * 20):
            with self.subTest(text[:80]):
                self.assertEqual(self.judged(text), [False, False])

    def test_powershell_is_read_on_every_system(self) -> None:
        with mock.patch.object(plugin_guard, "_WINDOWS", False):
            for tool in ("PowerShell", "Bash"):
                self.assertTrue(plugin_guard.judge(tool, {"command": f"pwsh -Command 'Remove-Item {self.kb.as_posix()}/kb.db'"}, str(self.work)))
            self.assertTrue(plugin_guard.judge("PowerShell", {"command": r"Remove-Item ..\team\wiki\kb.db"}, str(self.work)))


class _InWindowsForm(_OnWindows):
    """The cases of the other file once more, with their folders as a person on Windows writes them."""

    def shell(self, text: str, cwd: Path | None = None) -> str | None:
        return super().shell(re.sub(re.escape(str(self.top)) + r"([\w/\\.-]*)", lambda found: "Z:" + found[1].replace("/", "\\"), text), cwd)


class KnowledgeBaseOnWindowsTest(_InWindowsForm, others.KnowledgeBaseTest):
    pass


class AnswersOfAPersonOnWindowsTest(_InWindowsForm, others.AnswersOfAPersonTest):
    pass


class OrdinaryWorkOnWindowsTest(_InWindowsForm, others.OrdinaryWorkTest):
    pass


class GuardOfTheCloneTest(unittest.TestCase):
    """guard.py looks at words, not at files; it knows the folders of a KB by their names."""

    def judged(self, tool: str, text: str) -> str | None:
        return guard._evaluate(tool, {"command": text})

    def test_the_tool_of_powershell_and_its_names(self) -> None:
        for text in (r"Remove-Item kb\dumps\node.sql", r"del kb\kb.db", r"Set-Content -Path kb\dumps\node.sql -Value x", r'"x" | out-file kb\dumps\node.sql', r'"x" > kb\dumps\node.sql',
                     r"cmd /c del kb\kb.db", r'powershell -Command "ri kb\kb.db"', r"Remove-Item .git\hooks\pre-push", r"""Add-Content kb\kb.toml 'visibility = "public"'""", "git push --no-verify"):
            with self.subTest(text):
                self.assertTrue(self.judged("PowerShell", text))
                with mock.patch.object(guard, "_WINDOWS", True):
                    self.assertTrue(self.judged("Bash", text))

    def test_ordinary_lines_go_on(self) -> None:
        for text in (r"Get-Content kb\dumps\node.sql", r"Get-ChildItem kb\dumps", r"Remove-Item .\bin -Recurse", r"Copy-Item src\a.py dist", "Set-Content notes.md x", "git commit -m 'move it'", r"python scripts\query.py x"):
            with self.subTest(text):
                self.assertIsNone(self.judged("PowerShell", text))


if __name__ == "__main__":
    unittest.main()
