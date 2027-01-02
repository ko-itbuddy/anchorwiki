"""The pinned language servers of lsp-servers.toml, and which of them this machine has."""

from __future__ import annotations

import os
import string
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.system.home_place import data_setting, usual_data_folder
from gungye_wiki.adapters.system.kind import binary_target
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.domain.signs import is_hex, is_number, is_word
from gungye_wiki.ports.lsp import ServerFailed

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "lsp-servers.toml"
LOCKS = Path(__file__).resolve().parent / "locks"
_LUAU_DEFINITIONS = Path(__file__).resolve().parent / "stubs" / "luau" / "roblox.d.luau"
_KINDS = ("npm", "file", "zip", "tar")
_KEYS = {
    "title", "languages", "version", "license", "source", "kind", "sha256", "size", "command",
    "needs", "java", "php", "php_extensions", "packages", "lock", "on_path", "version_flag", "version_from", "targets",
}
_ASSET_KEYS = {"source", "kind", "sha256", "size"}
_TARGET_KEYS = _ASSET_KEYS | {"command", "on_path"}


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
    java: int = 0  # the oldest Java it runs on
    php: str = ""  # the oldest PHP it runs on
    php_extensions: tuple[str, ...] = ()  # that PHP must have loaded
    packages: tuple[str, ...] = ()
    lock: str = ""
    on_path: tuple[str, ...] = ()
    version_flag: str = ""
    version_from: tuple[str, ...] = ()
    target: str = ""  # empty for the original single-archive entries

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
    """Where Gungye Wiki puts what it installs."""
    return Path(data_setting(env) or usual_data_folder())


def _asset(entry: Mapping[str, Any], label: str) -> None:
    if entry["kind"] not in _KINDS or not is_hex(entry["sha256"], 64):
        raise ValueError(f"{label}: needs a valid kind and sha256")
    if not entry["source"].startswith("https://"):
        raise ValueError(f"{label}: needs an https source")


def _target_assets(entry: dict[str, Any], target: str, label: str) -> dict[str, Any]:
    targets = entry.pop("targets")
    if not isinstance(targets, dict) or not targets or _ASSET_KEYS.intersection(entry):
        raise ValueError(f"{label}: expected targets or a single archive")
    for name, asset in targets.items():
        if (not isinstance(asset, dict) or set(asset) - _TARGET_KEYS or not _ASSET_KEYS <= asset.keys()
                or asset["kind"] == "npm" or type(asset["size"]) is not int or asset["size"] <= 0
                or not asset.get("command", entry.get("command"))):
            raise ValueError(f"{label}: invalid archive for {name}")
        _asset(asset, f"{label}.{name}")
    return {**targets.get(target, {"source": "", "kind": "", "sha256": "", "size": 0, "command": ()}),
            "target": target}


def load_catalog(path: Path = CATALOG, *, target: str | None = None) -> dict[str, Pinned]:
    data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8")).get("servers", {})
    found = {}
    for name, entry in data.items():
        if unknown := sorted(set(entry) - _KEYS):
            raise ValueError(f"{path.name}: unknown keys in {name}: {unknown}")
        label = f"{path.name}: {name}"
        if "targets" in entry:
            entry.update(_target_assets(entry, target or binary_target(), label))
        elif _ASSET_KEYS <= entry.keys():
            _asset(entry, label)
        lists: dict[str, Any] = {k: tuple(v) if isinstance(v, list) else v for k, v in entry.items()}
        server = Pinned(name=name, **lists)
        if not name[:1].isalpha() or not is_word(name, "-") or name != name.lower():
            raise ValueError(f"{label}: bad name")
        if not is_word(server.version, "_.-"):
            raise ValueError(f"{label}: needs an exact version")
        found[name] = server
    return found


def pinned_versions() -> dict[str, str]:
    return {name: server.version for name, server in load_catalog().items()}


def missing_programs(server: Pinned) -> list[str]:
    return [program for program in server.needs if on_path(program) is None]


def _is_version(text: str) -> bool:
    """`21.0`, `5.9.3`, `1.2rc1`"""
    first, _, rest = text.partition(".")
    return is_number(first) and is_number(rest[:1]) and is_word(rest, "_.")


def version_in(said: str) -> str:
    """The first version that a program names: `20.11.1` of `v20.11.1`."""
    words = "".join(c if is_word(c, "_.") else " " for c in said).split()
    return next((w for word in words if _is_version(w := word.lstrip("_." + string.ascii_letters))), "")


def _version_on_path(server: Pinned) -> str:
    if server.version_from:
        command = list(server.version_from)
    elif server.version_flag:
        command = [server.on_path[0], server.version_flag]
    else:
        # A package manager keeps the version in the real path of the program.
        real = os.path.realpath(on_path(server.on_path[0]) or "")
        return next((part for part in real.replace("\\", "/").split("/")[1:-1] if _is_version(part)), "")
    program = on_path(command[0])
    if program is None:
        return ""
    try:
        done = subprocess.run([program, *command[1:]], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return version_in(done.stdout)


def find(server: Pinned, installed: Path | None) -> Ready:
    """The installed copy, else the program on PATH; ServerFailed says what is missing."""
    if installed is not None and (lacking := missing_programs(server)):
        raise ServerFailed(f"needs {', '.join(lacking)} on PATH")
    if installed is not None:
        parts = [part.replace("{home}", str(installed)).replace("{python}", sys.executable)
                 .replace("{luau-definitions}", str(_LUAU_DEFINITIONS)) for part in server.command]
        if (program := on_path(parts[0])) is None:
            raise ServerFailed(f"{parts[0]} is not there or cannot be started")
        parts[0] = program
        return Ready(server, tuple(parts), server.version, str(installed))
    if server.on_path and (program := on_path(server.on_path[0])):
        args = tuple(part.replace("{luau-definitions}", str(_LUAU_DEFINITIONS)) for part in server.on_path[1:])
        return Ready(server, (program, *args), _version_on_path(server), program)
    if server.target and not server.source:
        raise ServerFailed(f"no pinned {server.name} archive for {server.target}")
    raise ServerFailed(f"not installed; run `gye install {server.name} --yes`")
