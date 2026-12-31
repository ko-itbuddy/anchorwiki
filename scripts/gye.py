"""CLI: gye <verb> ... — one short command for everything in scripts/.

  gye install NAME|all [--yes]   language servers (shows the download first)
  gye install parsers [--yes]    the packages that read documents, and code for `gye map`, `gye ddl` and `gye update`
  gye uninstall NAME|all
  gye list                       what is installed
  gye doctor [--json]            whether the versions on this computer fit together, and the language servers
  gye doctor NAME|all            only the language servers
  gye update --kb DIR            brings a KB up to date with its sources, all steps in one
  gye trust --kb DIR             asks you what a KB may read on this machine
  gye ask "question"             asks the KB of this folder, else your default; --kb FOLDER|NAME another
  gye default [NAME | --none]    your KBs, and which one answers when none is named
  gye clone ADDRESS              a team wiki into ~/gungye-wiki, and onto your list
  gye claude|codex|agy [WIKI]    opens that AI tool in ~/gungye-wiki or in the wiki; more options go to the tool
  gye --version                  which Gungye Wiki this is
  gye SCRIPT ...                 runs scripts/SCRIPT.py: gye map, gye check, gye answer ...
  gye setup [--remove]           puts the command `gye` into ~/.local/bin, or takes it out
  gye self [update | auto on|off | uninstall]   the program itself, when install.sh installed it

`uv run scripts/gye.py ...` does the same without the setup, and so does, from any folder and also without uv,
`sh <folder of the program>/scripts/gye ...` (Windows: scripts/gye.cmd). scripts/install.py, which checks
the harness itself, keeps its long form: `uv run scripts/install.py`.
"""

from __future__ import annotations

import argparse
import ntpath
import os
import subprocess
import sys
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# Before the first import of our own: nothing is written into the folder of the program, not even `__pycache__`.
sys.pycache_prefix = os.path.join(os.environ.get("GUNGYE_WIKI_CACHE_DIR") or Path.home() / ".cache" / "gungye-wiki", "pycache")

from scripts._python import python_too_old, stop_if_too_old  # noqa: E402

if __name__ == "__main__" and sys.argv[1:] and sys.argv[1] not in ("-h", "--help", "--version", "doctor"):
    stop_if_too_old()  # before an import that such a Python cannot do; `doctor` tells it by itself

from gungye_wiki.adapters import installation, parser_packages  # noqa: E402
from gungye_wiki.adapters.system.kind import windows_shells  # noqa: E402
from gungye_wiki.adapters.system.on_path import FULL_FOLDERS, entries, on_path  # noqa: E402
from gungye_wiki.adapters.program import SHIM_IS_SAFE  # noqa: E402
from gungye_wiki.adapters.program import SHIM_MARK as _MARK  # noqa: E402
from gungye_wiki.adapters.program import is_legacy_shim, kind_of, legacy_shim, program_line, shim_target  # noqa: E402

_LSP_VERBS = ("install", "uninstall", "list", "doctor")
_AI_TOOLS = ("claude", "codex", "agy")
_WITH_PARSERS = ("map", "ddl")  # these scripts cannot start without them; update.py asks for them itself
_USER_BINS = (
    'case $0 in (/*/*) _d=${0%/*}; case $_d in (*:*) ;; (*) case :$PATH: in (*:"$_d":*) ;; (*) PATH=$PATH:$_d ;; esac ;; esac ;; esac\n'
    'case ${HOME-} in (*:*) ;; (/*) for _d in "$HOME/.local/bin" "$HOME/.cargo/bin"; do '
    'if [ -d "$_d" ]; then case :$PATH: in (*:"$_d":*) ;; (*) PATH=$PATH:$_d ;; esac; fi; done ;; esac\n'
)


def _is_full_doctor(rest: list[str]) -> bool:
    takes_value = ("--kb",)
    skip = False
    for word in rest:
        if skip:
            skip = False
        elif word in takes_value:
            skip = True
        elif not word.startswith("-"):
            return False
    return True



def _scripts() -> list[str]:
    return sorted(p.stem for p in (ROOT / "scripts").glob("[a-z]*.py") if p.stem not in ("gye", "install"))


_PREPARING = "Gungye Wiki: preparing its environment, this once. On a slow network this takes a few minutes."


def _shim_text(windows: bool) -> str:
    """`gungye_wiki.adapters.program.shim_target` reads the folder out of it again. `--version` answers without building an
    environment, and a command that has to build one says so first."""
    script, first = ROOT / "scripts" / "gye.py", f"{_MARK}; {SHIM_IS_SAFE}"
    try:
        place = parser_packages.environment(ROOT)
    except OSError:
        place = None
    if windows:
        # As in scripts/gye.cmd: uv is looked up from the folder of this file and never from the open one.
        lines = [
            f"@rem {first}", "@setlocal", '@set "PYTHONUTF8=1"', '@set "NoDefaultCurrentDirectoryInExePath=1"',
        ]
        if place is not None:
            full = '@if "%UV_PROJECT_ENVIRONMENT:~{}%"=="{}" set "kag_full=1"'
            lines.extend([
                f'@if not defined UV_PROJECT_ENVIRONMENT if defined GUNGYE_WIKI_CACHE_DIR (set "UV_PROJECT_ENVIRONMENT=%GUNGYE_WIKI_CACHE_DIR%\\{place.name}") '
                f'else (set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\\.cache\\gungye-wiki\\{place.name}")',
                # A relative folder would be one below the open folder, which may be a stranger's.
                '@set "kag_full="', full.format("1,2", ":\\"), full.format("1,2", ":/"), full.format("0,2", "\\\\"),
                f'@if defined kag_full if exist "%UV_PROJECT_ENVIRONMENT%\\complete" if exist "%UV_PROJECT_ENVIRONMENT%\\Scripts\\python.exe" '
                f'(@"%UV_PROJECT_ENVIRONMENT%\\Scripts\\python.exe" -I -X utf8 "{script}" %* & exit /b)',
            ])
        else:
            win_py = rf"{ROOT}\.venv\Scripts\python.exe"
            lines.append(
                f'@if not defined UV_PROJECT_ENVIRONMENT if exist "{win_py}" '
                f'(@"{win_py}" -I -X utf8 "{script}" %* & exit /b)'
            )
        lines.extend([
            f'@if "%~1"=="--version" (@call "{ROOT}\\scripts\\gye.cmd" --version & exit /b)',
            '@set "uv="', '@pushd "%~dp0"',
            '@for %%P in (uv.exe) do @set "uv=%%~$PATH:P"', "@popd",
            "@if not defined uv (echo gye needs uv on PATH: https://docs.astral.sh/uv/ 1>&2 & exit /b 1)",
            '@set "kag_env=%UV_PROJECT_ENVIRONMENT%"', f'@if not defined kag_env set "kag_env={ROOT}\\.venv"',
            f'@if not exist "%kag_env%\\Scripts\\python.exe" echo {_PREPARING} 1>&2',
            f'@"%uv%" run --project "{ROOT}" "{script}" %*', "",
        ])
        return "\r\n".join(lines)
    quoted = [str(p).replace("'", "'\\''") for p in (ROOT, script)]
    posix_py = str(ROOT / ".venv" / "bin" / "python").replace("'", "'\\''")
    if place is not None:
        venv = (
            f'export UV_PROJECT_ENVIRONMENT="${{UV_PROJECT_ENVIRONMENT:-${{GUNGYE_WIKI_CACHE_DIR:-$HOME/.cache/gungye-wiki}}/{place.name}}}"\n'
            # A relative folder would be one below the open folder, which may be a stranger's.
            f'case $UV_PROJECT_ENVIRONMENT in (/*) if [ -f "$UV_PROJECT_ENVIRONMENT/complete" ] && [ -x "$UV_PROJECT_ENVIRONMENT/bin/python" ]; then\n'
            f'  exec "$UV_PROJECT_ENVIRONMENT/bin/python" -I -X "pycache_prefix=${{GUNGYE_WIKI_CACHE_DIR:-$HOME/.cache/gungye-wiki}}/pycache" \'{quoted[1]}\' "$@"\n'
            f'fi ;; esac\n'
        )
    else:
        venv = (
            f'if [ -z "${{UV_PROJECT_ENVIRONMENT-}}" ] && [ -x \'{posix_py}\' ]; then\n'
            f'  exec \'{posix_py}\' -I -X "pycache_prefix=${{GUNGYE_WIKI_CACHE_DIR:-$HOME/.cache/gungye-wiki}}/pycache" \'{quoted[1]}\' "$@"\n'
            f'fi\n'
        )
    plain = str(ROOT / "scripts" / "gye").replace("'", "'\\''")
    before = (
        f'if [ "${{1-}}" = --version ]; then exec sh \'{plain}\' --version; fi\n'
        f'_env=${{UV_PROJECT_ENVIRONMENT-}}; [ "$_env" ] || _env=\'{quoted[0]}/.venv\'\n'
        f'[ -x "$_env/bin/python" ] || echo \'{_PREPARING}\' >&2\n'
    )
    return f"#!/bin/sh\n# {first}\n{FULL_FOLDERS}{_USER_BINS}{venv}{before}exec uv run --project '{quoted[0]}' '{quoted[1]}' \"$@\"\n"


def _shim() -> tuple[Path, str]:
    windows = windows_shells()
    return Path.home() / ".local" / "bin" / ("gye.cmd" if windows else "gye"), _shim_text(windows)


def _is_ours(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and _MARK in path.read_text(encoding="utf-8")[:300]
    except (OSError, UnicodeDecodeError):
        return False


def retire_legacy_setup() -> int:
    retired = legacy_shim(windows=windows_shells())
    if is_legacy_shim(retired):
        try:
            retired.unlink(missing_ok=True)
            print(f"removed legacy anc shim {retired} (anc is retired; use gye)")
        except OSError as exc:
            print(f"FAIL could not remove legacy shim {retired}: {exc}", file=sys.stderr)
            return 1
    config = Path.home() / ".config"
    if (config / "anchorwiki").is_dir() and not (config / "gungye-wiki").exists():
        print("note: legacy settings remain in ~/.config/anchorwiki; copy knowledge-bases.toml and trusted-folders.txt to ~/.config/gungye-wiki")
    return 0


def _setup(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="gye setup")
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
    other = on_path("gye")
    if other and Path(other) != path and not _is_ours(Path(other)):
        print(f"FAIL another program is already called gye: {other}", file=sys.stderr)
        return 1
    before = shim_target(path) if there else None
    path.parent.mkdir(parents=True, exist_ok=True)
    # In one step: an `gye` that starts at this moment reads the old file or the new one, never a part.
    new = path.with_name(f".{path.name}.{os.getpid()}")
    new.write_text(content, encoding="utf-8", newline="")
    new.chmod(0o755)
    new.replace(path)
    print(f"ok wrote {path}")
    if code := retire_legacy_setup():
        return code
    if before and before != str(ROOT):
        print(f"until now it started {before}")
    path_entries = entries(os.environ.get("PATH", ""), windows=windows_shells())
    if windows_shells():
        target_norm = ntpath.normcase(ntpath.normpath(str(path.parent)))
        on_user_path = any(
            entry and ntpath.normcase(ntpath.normpath(entry)) == target_norm
            for entry in path_entries
        )
    else:
        on_user_path = str(path.parent) in path_entries
    if not on_user_path:
        print(f"add {path.parent} to PATH to use it")
        if windows_shells():
            print(f'PowerShell: $env:Path = "{path.parent};$env:Path"')
    return 0


def _install_parsers(yes: bool, system_certificates: bool = False) -> int:
    uv = on_path("uv")
    if not uv:
        print("FAIL parsers: uv fetches them; install it first: https://docs.astral.sh/uv/", file=sys.stderr)
        return 1
    print(f"parsers: {parser_packages.SIZE}, sha256 each")
    print(f"  into {parser_packages.environment(ROOT) or ROOT / '.venv'}", flush=True)
    if not yes:
        print("nothing was downloaded; add --yes to install", file=sys.stderr)
        return 3
    command, env = parser_packages.fetch(ROOT, uv, system_certificates)
    if code := subprocess.run(command, env=env, check=False).returncode:
        print(f"FAIL parsers: uv ended with {code}", file=sys.stderr)
        if not system_certificates:
            _tell_of_certificates(uv)
        return 1
    parser_packages.fetched(ROOT)
    print("ok installed the parsers")
    return 0


def _tell_of_certificates(uv: str | None, for_code: bool = True) -> None:
    if advice := parser_packages.certificate_advice(ROOT, uv or "", for_code):
        print(advice, file=sys.stderr)


def _python() -> list[str]:
    """This Python, started the same way as it was started for us."""
    return [
        sys.executable, *(["-I"] if sys.flags.isolated else []), *(["-X", "utf8"] if sys.flags.utf8_mode else []),
        "-X", f"pycache_prefix={sys.pycache_prefix}",
    ]


def _is_this_python(command: list[str], env: dict[str, str] | None) -> bool:
    """Whether a start by `command` would come to the Python that runs here, with the same packages and in the same mode."""
    return env is None or bool(sys.flags.isolated) and Path(command[0]) == Path(sys.executable)


def _run_here(script: str, rest: list[str], errors: dict[TextIO, str]) -> int:
    """The script as if it had been started alone: it is `__main__`, `sys.argv` is its own from the first import on (there it tells
    missing packages and its help), and the streams treat what they cannot write (`errors`) as Python has set them."""
    import runpy

    argv, sys.argv = sys.argv, [script, *rest]
    for stream, was in errors.items():
        stream.reconfigure(errors=was)  # type: ignore[attr-defined]
    try:
        runpy.run_path(script, run_name="__main__")  # not run_module: argparse of Python 3.14 would name the program "python -m"
        return 0
    except SystemExit as exc:
        if exc.code is None or isinstance(exc.code, int):
            return exc.code or 0
        print(exc.code, file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001  # Python's own report, without the lines of this file
        trace = exc.__traceback__
        while trace and trace.tb_frame.f_code.co_filename != script:
            trace = trace.tb_next
        trace = trace or exc.__traceback__
        sys.excepthook(type(exc), exc.with_traceback(trace), trace)
        return 1
    finally:
        sys.argv = argv


def main(argv: list[str] | None = None) -> int:
    errors: dict[TextIO, str] = {}
    for stream in (sys.stdout, sys.stderr):  # a pipe on Windows has the code page of the system, which lacks some characters
        if hasattr(stream, "reconfigure"):
            if (stream.encoding or "").lower().replace("-", "") == "utf8":
                errors[stream] = stream.errors or "strict"
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        print("scripts: " + ", ".join(_scripts()))
        return 0
    if args[0] == "--version":
        print(program_line(ROOT))
        return 0
    verb, rest = args[0], args[1:]
    versions = verb == "doctor" and _is_full_doctor(rest)  # it tells an older Python by itself
    if (old := python_too_old(sys.version_info[:3])) and not versions:
        print(old, file=sys.stderr)
        return 1
    if verb == "setup":
        return _setup(rest)
    if versions:
        if not python_too_old(sys.version_info[:3]) and (
            found := parser_packages.start_plain(ROOT, on_path("uv") or "", str(ROOT / "scripts" / "doctor.py"))
        ):
            (doc_cmd, doc_env), doc_uv = found, on_path("uv")
            if (code := subprocess.run([*doc_cmd, *rest], env=doc_env, check=False).returncode) and doc_cmd[0] == doc_uv:
                _tell_of_certificates(doc_uv, False)
            return code
        from scripts.doctor import main as doctor

        return doctor(rest)
    if verb == "install" and [word for word in rest if not word.startswith("-")] == ["parsers"]:
        from gungye_wiki.domain.cli_contract import option_present

        return _install_parsers(option_present(rest, "--yes"), option_present(rest, "--system-certificates"))
    if verb in _AI_TOOLS:
        from scripts.open_ai import main as open_ai

        return open_ai(args)
    if verb in _LSP_VERBS:
        from scripts.lsp import main as lsp

        return lsp(args)
    if verb not in _scripts():
        print(f"gye: unknown command {verb!r}; try `gye --help`", file=sys.stderr)
        return 2
    script = str(ROOT / "scripts" / f"{verb}.py")
    command, env, uv = [*_python(), script], None, None
    if verb in _WITH_PARSERS and not {"-h", "--help"} & set(rest):
        if why := parser_packages.missing(ROOT, verb):
            print(why, file=sys.stderr)
            return 3
        if (uv := on_path("uv")) or parser_packages.environment(ROOT):
            command, env = parser_packages.start(ROOT, uv or "", script)
    elif found := parser_packages.start_plain(ROOT, on_path("uv") or "", script):
        (command, env), uv = found, on_path("uv")
    if _is_this_python(command, env):
        return _run_here(script, rest, errors)
    if (code := subprocess.run([*command, *rest], env=env, check=False).returncode) and command[0] == uv:
        _tell_of_certificates(uv, verb in _WITH_PARSERS)
    return code


def _start(argv: list[str]) -> int:
    """`main`, and what an installation by install.sh adds: no update while a command runs, and one after it when due."""
    skip_update = argv[:1] in ([], ["--version"], ["setup"], ["self"], ["-h"], ["--help"])
    home = installation.home_of(ROOT)
    if home is not None:
        if skip_update:
            return main(argv)
        with installation.command_runs(home):
            code = main(argv)
        if told := installation.take_news(home):
            print(told, file=sys.stderr)
        if installation.update_is_due(home):
            subprocess.Popen(
                [*_python(), str(ROOT / "scripts" / "self.py"), "update", "--automatic"], cwd=home, start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        return code
    code = main(argv)
    if skip_update or kind_of(ROOT) != "plugin":
        return code
    installed = installation.installed_home()
    if installed is None:
        return code
    if told := installation.take_news(installed):
        print(told, file=sys.stderr)
    if installation.update_is_due(installed) and (target := installation.latest_version_dir(installed)):
        subprocess.Popen(
            [*_python(), str(target / "scripts" / "self.py"), "update", "--automatic"], cwd=installed, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    return code


if __name__ == "__main__":
    raise SystemExit(_start(sys.argv[1:]))
