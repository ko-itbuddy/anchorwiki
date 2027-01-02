# Windows and file names

- Ask whether a folder can be read by opening it with `os.scandir`, not with `os.access`, which says yes to a closed folder on Windows. <!-- lesson:c643c8 -->
- Compare upper and lower case of file names on the names as they are written, before `resolve()`. <!-- lesson:bf678f -->
- Outside `gungye_wiki/adapters/system/` and the four standalone hooks, never check `os.name`, `sys.platform` or `platform.system()` directly; use the system adapter or `Path`/`PureWindowsPath` and run `tests/test_one_place_for_systems.py`. <!-- lesson:e89489 -->
- A Windows command line that is printed for a person or an AI has to run in PowerShell, cmd and Git Bash: write `powershell -NoProfile -ExecutionPolicy Bypass -File "C:/path/script.ps1"` and run the printed line in all three. <!-- lesson:5af60a -->
