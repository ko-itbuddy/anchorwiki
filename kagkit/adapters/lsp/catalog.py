"""The pinned language servers of lsp-servers.toml, and which of them this machine has."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kagkit.adapters.on_path import on_path
from kagkit.domain.signs import is_hex
from kagkit.ports.lsp import ServerFailed

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "lsp-servers.toml"
LOCKS = Path(__file__).resolve().parent / "locks"
_KINDS = ("npm", "file", "zip", "tar")
_KEYS = {
    "title", "languages", "version", "license", "source", "kind", "sha256", "size", "command",
    "needs", "packages", "lock", "on_path", "version_flag", "version_from",
}
_NAME = re.compile(r"[a-z][a-z0-9-]*")


@dataclass(frozen=True)
class Pinned:
    name: str
    title: str
    languages: tuple[str, ...]
    version: str
    license: str
    source: str
    kind: str
    sha256: str
    size: int
    command: tuple[str, ...]
    needs: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    lock: str = ""
    on_path: tuple[str, ...] = ()
    version_flag: str = ""
    version_from: tuple[str, ...] = ()

    @property
    def lock_file(self) -> Path:
        return LOCKS / f"{self.lock or self.name}.json"


@dataclass(frozen=True)
class Ready:
    """How to start one server on this machine."""

    server: Pinned
    command: tuple[str, ...]  # `{data}` is still to be filled in
    version: str  # what is really there; "" when it cannot tell
    home: str  # install folder, or the program found on PATH


def share_dir(env: Mapping[str, str] = os.environ) -> Path:
    """Where AnchorWiki puts what it installs."""
    return Path(env.get("ANCHORWIKI_HOME") or Path.home() / ".local" / "share" / "anchorwiki")


def load_catalog(path: Path = CATALOG) -> dict[str, Pinned]:
    data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8")).get("servers", {})
    found = {}
    for name, entry in data.items():
        if unknown := sorted(set(entry) - _KEYS):
            raise ValueError(f"{path.name}: unknown keys in {name}: {unknown}")
        lists = {k: tuple(v) if isinstance(v, list) else v for k, v in entry.items()}
        server = Pinned(name=name, **lists)
        if not _NAME.fullmatch(name) or server.kind not in _KINDS:
            raise ValueError(f"{path.name}: bad name or kind of {name}")
        if not is_hex(server.sha256, 64) or not re.fullmatch(r"[\w.-]+", server.version):
            raise ValueError(f"{path.name}: {name} needs a sha256 and an exact version")
        if not server.source.startswith("https://"):
            raise ValueError(f"{path.name}: {name} needs an https source")
        found[name] = server
    return found


def pinned_versions() -> dict[str, str]:
    return {name: server.version for name, server in load_catalog().items()}


def missing_programs(server: Pinned) -> list[str]:
    return [program for program in server.needs if on_path(program) is None]


def _version_on_path(server: Pinned) -> str:
    if server.version_from:
        command = list(server.version_from)
    elif server.version_flag:
        command = [server.on_path[0], server.version_flag]
    else:
        # A package manager keeps the version in the real path of the program.
        real = os.path.realpath(on_path(server.on_path[0]) or "")
        found = re.search(r"[/\\](\d+\.\d+[\w.]*)[/\\]", real)
        return found.group(1) if found else ""
    program = on_path(command[0])
    if program is None:
        return ""
    try:
        done = subprocess.run([program, *command[1:]], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    found = re.search(r"\d+\.\d+[\w.]*", done.stdout)
    return found.group(0) if found else ""


def find(server: Pinned, installed: Path | None) -> Ready:
    """The installed copy, else the program on PATH; ServerFailed says what is missing."""
    if installed is not None and (lacking := missing_programs(server)):
        raise ServerFailed(f"needs {', '.join(lacking)} on PATH")
    if installed is not None:
        parts = [part.replace("{home}", str(installed)).replace("{python}", sys.executable) for part in server.command]
        if (program := on_path(parts[0])) is None:
            raise ServerFailed(f"{parts[0]} is not there or cannot be started")
        parts[0] = program
        return Ready(server, tuple(parts), server.version, str(installed))
    if server.on_path and (program := on_path(server.on_path[0])):
        return Ready(server, (program, *server.on_path[1:]), _version_on_path(server), program)
    raise ServerFailed(f"not installed; run `anc install {server.name} --yes`")
