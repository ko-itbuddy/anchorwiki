"""Where the packages lie that read code (`anc map`, `anc ddl`, `anc update`), read Markdown and write rows, and how a script is started with them.

A clone has them in its own `.venv`, as always. For a program that somebody only uses (a plugin, a copy, a folder that
cannot be written) they lie in the cache folder: nothing is written into the folder of the program, and they are
fetched once, when a person said yes (`anc install parsers --yes`), never in the middle of another command.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from pathlib import Path

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.program import kind_of, starter

EXTRAS = ("map", "ddl")
PLAIN = ("markdown_it", "peewee", "pydantic", "imagesize", "yaml")  # what reads Markdown and YAML, writes rows into SQLite, checks them and sizes pictures
SIZE = "5.0 MB from pypi.org, pinned in uv.lock"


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
    return f"{command} needs the parser packages ({SIZE}). Run: {starter(root)} install parsers --yes"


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


def start_plain(root: Path, uv: str, script: str) -> tuple[list[str], dict[str, str]] | None:
    """The same for a script that needs only `PLAIN`; None when this Python has it or nobody can give it."""
    if all(importlib.util.find_spec(name) for name in PLAIN):
        return None
    if place := environment(root):
        return start(root, uv, script) if (place / "complete").is_file() else None
    return ([uv, "run", "--project", str(root), script], {**os.environ}) if uv else None


def fetch(root: Path, uv: str) -> tuple[list[str], dict[str, str]]:
    return _uv(root, uv, "sync")


def fetched(root: Path) -> None:
    if place := environment(root):
        (place / "complete").write_text("", encoding="utf-8")
