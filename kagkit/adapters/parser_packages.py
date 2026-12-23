"""Where the parser packages of `anc map`, `anc ddl` and `anc update` lie, and how a script is started with them.

A clone has them in its own `.venv`, as always. For a program that somebody only uses (a plugin, a copy, a folder that
cannot be written) they lie in the cache folder: nothing is written into the folder of the program, and they are
fetched once, when a person said yes (`anc install parsers --yes`), never in the middle of another command.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.program import kind_of
from kagkit.adapters.vcs.trust import quoted

EXTRAS = ("map", "ddl")
SIZE = "1.6 MB from pypi.org, pinned in uv.lock"


def compiled_files() -> Path:
    """Where Python keeps what it compiled, instead of a `__pycache__` in the folder of the program."""
    return default_cache_dir() / "pycache"


def environment(root: Path) -> Path | None:
    """The folder of the packages; None for a clone, which has its own. Another uv.lock is another folder."""
    if kind_of(root) == "clone" and os.access(root, os.W_OK):
        return None
    lock = hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest()[:12]
    return default_cache_dir() / f"parsers-{lock}"  # with the Python they were fetched for


def missing(root: Path, command: str) -> str:
    """What to say when a command needs the packages and they were not fetched yet; "" when it can start."""
    place = environment(root)
    if place is None or (place / "complete").is_file():
        return ""
    starter = f"& {quoted(str(root / 'scripts' / 'anc.cmd'))}" if os.name == "nt" else f"sh {quoted(str(root / 'scripts' / 'anc'))}"
    return f"{command} needs the parser packages ({SIZE}). Run: {starter} install parsers --yes"


def _uv(root: Path, uv: str, verb: str) -> tuple[list[str], dict[str, str]]:
    command, env = [uv, verb, "--project", str(root)], {**os.environ}
    if place := environment(root):
        command += ["--frozen", "--no-config", "--python", sys.executable]
        env["UV_PROJECT_ENVIRONMENT"] = str(place)
    return [*command, *(part for name in EXTRAS for part in ("--extra", name))], env


def start(root: Path, uv: str, script: str) -> tuple[list[str], dict[str, str]]:
    """The command that starts a script with the packages, and its environment."""
    if place := environment(root):  # they are there: uv is not needed, which matters where it cannot run
        python = place / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        return [str(python), "-I", "-X", f"pycache_prefix={compiled_files()}", script], {**os.environ}
    command, env = _uv(root, uv, "run")
    return [*command, script], env


def fetch(root: Path, uv: str) -> tuple[list[str], dict[str, str]]:
    return _uv(root, uv, "sync")


def fetched(root: Path) -> None:
    if place := environment(root):
        (place / "complete").write_text("", encoding="utf-8")
