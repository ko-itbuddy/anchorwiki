"""CLI: anc <verb> ... — one short command for everything in scripts/.

  anc install NAME|all [--yes]   language servers (shows the download first)
  anc uninstall NAME|all
  anc list                       what is installed
  anc doctor [--json]            whether the versions on this computer fit together, and the language servers
  anc doctor NAME|all            only the language servers
  anc update --kb DIR            brings a KB up to date with its sources, all steps in one
  anc trust --kb DIR             asks you what a KB may read on this machine
  anc ask "question"             asks the KB of this folder, else your default; --kb FOLDER|NAME another
  anc default [NAME | --none]    your KBs, and which one answers when none is named
  anc --version                  which AnchorWiki this is
  anc SCRIPT ...                 runs scripts/SCRIPT.py: anc map, anc check, anc answer ...
  anc setup [--remove]           puts the command `anc` into ~/.local/bin, or takes it out

`uv run scripts/anc.py ...` does the same without the setup. scripts/install.py, which checks
the harness itself, keeps its long form: `uv run scripts/install.py`.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.program import SHIM_MARK as _MARK  # noqa: E402
from kagkit.adapters.program import program_line  # noqa: E402

_LSP_VERBS = ("install", "uninstall", "list", "doctor")
_EXTRAS = ("map", "ddl")  # scripts that need the parser packages of both; update.py asks for them itself


def _scripts() -> list[str]:
    return sorted(p.stem for p in (ROOT / "scripts").glob("[a-z]*.py") if p.stem not in ("anc", "install"))


def _shim_text(windows: bool) -> str:
    """`kagkit.adapters.program.shim_target` reads the folder out of it again."""
    script = ROOT / "scripts" / "anc.py"
    if windows:
        return f'@rem {_MARK}\r\n@uv run --project "{ROOT}" "{script}" %*\r\n'
    quoted = [str(p).replace("'", "'\\''") for p in (ROOT, script)]
    return f"#!/bin/sh\n# {_MARK}\nexec uv run --project '{quoted[0]}' '{quoted[1]}' \"$@\"\n"


def _shim() -> tuple[Path, str]:
    windows = os.name == "nt"
    return Path.home() / ".local" / "bin" / ("anc.cmd" if windows else "anc"), _shim_text(windows)


def _is_ours(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and _MARK in path.read_text(encoding="utf-8")[:300]
    except (OSError, UnicodeDecodeError):
        return False


def _setup(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="anc setup")
    parser.add_argument("--remove", action="store_true", help="take the command out again")
    args = parser.parse_args(argv)
    path, content = _shim()
    there = path.exists() or path.is_symlink()
    if there and not _is_ours(path):
        print(f"FAIL {path} was not written by this command; left alone", file=sys.stderr)
        return 1
    if args.remove:
        path.unlink(missing_ok=True)
        print(f"ok removed {path}" if there else f"ok {path} was not there")
        return 0
    other = shutil.which("anc")
    if other and Path(other) != path and not _is_ours(Path(other)):
        print(f"FAIL another program is already called anc: {other}", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="")
    path.chmod(0o755)
    print(f"ok wrote {path}")
    if str(path.parent) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"add {path.parent} to PATH to use it")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        print("scripts: " + ", ".join(_scripts()))
        return 0
    if args[0] == "--version":
        print(program_line(ROOT))
        return 0
    verb, rest = args[0], args[1:]
    if verb == "setup":
        return _setup(rest)
    if verb == "doctor" and all(word.startswith("-") for word in rest):
        from scripts.doctor import main as doctor

        return doctor(rest)
    if verb in _LSP_VERBS:
        from scripts.lsp import main as lsp

        return lsp(args)
    if verb not in _scripts():
        print(f"anc: unknown command {verb!r}; try `anc --help`", file=sys.stderr)
        return 2
    script = str(ROOT / "scripts" / f"{verb}.py")
    command = [sys.executable, script]
    if verb in _EXTRAS and (uv := shutil.which("uv")):
        command = [uv, "run", "--project", str(ROOT), *(part for name in _EXTRAS for part in ("--extra", name)), script]
    return subprocess.run([*command, *rest], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
