"""Where the packages lie that read code (`gye map`, `gye ddl`, `gye update`), read Markdown and write rows, and how a script is started with them.

A clone has them in its own `.venv`. A wheel can use the packages installed in the same Python environment.
For a program that somebody only uses (a plugin, a copy, a folder that
cannot be written) they lie in the cache folder: nothing is written into the folder of the program, and they are
fetched once, when a person said yes (`gye install parsers --yes`), never in the middle of another command.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.program import kind_of, starter
from gungye_wiki.adapters.system.home_place import data_setting, usual_data_folder
from gungye_wiki.adapters.system.on_path import python_of

EXTRAS = ("map", "ddl")
PLAIN = ("markdown_it", "peewee", "pydantic", "imagesize", "yaml")  # what reads Markdown and YAML, writes rows into SQLite, checks them and sizes pictures
_FOR_MAP = (
    "tree_sitter", "tree_sitter_c_sharp", "tree_sitter_html",
    "tree_sitter_java", "tree_sitter_php", "tree_sitter_typescript",
)
_FOR_DDL = ("sqlglot",)
_FOR_CODE = _FOR_MAP + _FOR_DDL
_NEEDED_BY_COMMAND: dict[str, tuple[str, ...]] = {
    "map": PLAIN + _FOR_MAP,
    "ddl": PLAIN + _FOR_DDL,
    "update": PLAIN + _FOR_CODE,
    "the map": PLAIN + _FOR_CODE,
}
_PARSER_COMMANDS = frozenset(_NEEDED_BY_COMMAND)
_LOOK_SECONDS = 10
_SYSTEM_TRUST = (("--tls-ca-store", "system"), ("--system-certs",), ("--native-tls",))  # what uv calls it, the newest name first
SIZE = "5.0 MB from pypi.org, pinned in uv.lock"


def compiled_files() -> Path:
    """Where Python keeps what it compiled, instead of a `__pycache__` in the folder of the program."""
    return default_cache_dir() / "pycache"


def packages_key(lock_bytes: bytes) -> str:
    """Stable hash of the dependency packages and their hashes in `uv.lock`, ignoring Gungye Wiki's own version."""
    try:
        import tomllib

        data = tomllib.loads(lock_bytes.decode("utf-8"))
    except (ModuleNotFoundError, UnicodeDecodeError, ValueError):
        return hashlib.sha256(lock_bytes).hexdigest()[:12]
    packages = data.get("package")
    if isinstance(packages, list):
        normalized = []
        for pkg in packages:
            if isinstance(pkg, dict) and pkg.get("source") == {"virtual": "."}:
                normalized.append({k: v for k, v in pkg.items() if k != "version"})
            else:
                normalized.append(pkg)
        payload = json.dumps({**data, "package": normalized}, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:12]
    return hashlib.sha256(lock_bytes).hexdigest()[:12]


def environment(root: Path) -> Path | None:
    """The folder of the packages; None for a clone, which has its own. Another set of packages is another folder."""
    if kind_of(root) == "clone" and os.access(root, os.W_OK):
        return None
    lock = packages_key((root / "uv.lock").read_bytes())
    return default_cache_dir() / f"parsers-{lock}"  # with the Python they were fetched for


def _venv_has(venv: Path, names: tuple[str, ...]) -> bool:
    return any(
        all((site / name).is_dir() or (site / f"{name}.py").is_file() for name in names)
        for site in (*venv.glob("lib/python*/site-packages"), venv / "Lib" / "site-packages")
    )


def _sibling_venv(root: Path, names: tuple[str, ...] = PLAIN) -> Path | None:
    """A standalone installation's `.venv` with the exact same `uv.lock` and required packages, or None."""
    lock_file = root / "uv.lock"
    if not lock_file.is_file():
        return None
    raw_home = data_setting()
    if raw_home:
        home = Path(raw_home)
        if not home.is_absolute():
            return None
    else:
        home = usual_data_folder()
    versions = home / "program" / "versions"
    if not versions.is_dir() or versions.is_symlink():
        return None
    want = packages_key(lock_file.read_bytes())
    for candidate in sorted(versions.iterdir(), reverse=True):
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        other_lock = candidate / "uv.lock"
        venv = candidate / ".venv"
        if other_lock.is_symlink() or not other_lock.is_file() or venv.is_symlink() or not venv.is_dir():
            continue
        try:
            if packages_key(other_lock.read_bytes()) != want:
                continue
        except OSError:
            continue
        if python_of(venv).is_file() and _venv_has(venv, names):
            return venv
    return None


def _venv_command(venv: Path, script: str) -> tuple[list[str], dict[str, str]]:
    return [str(python_of(venv)), "-I", "-X", f"pycache_prefix={compiled_files()}", script], {**os.environ}


def is_installed_wheel(root: Path) -> bool:
    """True only when `root` itself holds an unpacked PEP 427 `gungye_wiki-*.dist-info` wheel directory."""
    try:
        resolved = root.resolve()
        if not resolved.is_dir() or (resolved / ".git").exists():
            return False
        return any(
            entry.is_dir() and not entry.is_symlink()
            and (entry / "WHEEL").is_file() and (entry / "METADATA").is_file()
            for entry in resolved.glob("gungye_wiki-*.dist-info")
        )
    except OSError:
        return False


def _has_here(names: tuple[str, ...]) -> bool:
    return all(importlib.util.find_spec(name) is not None for name in names)


def missing(root: Path, command: str) -> str:
    """What to say when a command needs the packages and they were not fetched yet; "" when it can start."""
    place = environment(root)
    if place is None or (place / "complete").is_file():
        return ""
    needed = _NEEDED_BY_COMMAND.get(command, PLAIN)
    if is_installed_wheel(root) and _has_here(needed):
        return ""
    if _sibling_venv(root, needed) is not None:
        return ""
    if command in _PARSER_COMMANDS:
        return f"{command} needs the parser packages ({SIZE}). Run: {starter(root)} install parsers --yes"
    return f"{command} needs the runtime packages (peewee, pydantic, pyyaml). Run: {starter(root)} install parsers --yes"


def _uv(root: Path, uv: str, verb: str) -> tuple[list[str], dict[str, str]]:
    command, env = [uv, verb, "--project", str(root)], {**os.environ}
    if place := environment(root):
        command += ["--frozen", "--no-config", "--python", sys.executable]
        env["UV_PROJECT_ENVIRONMENT"] = str(place)
    return [*command, *(part for name in EXTRAS for part in ("--extra", name))], env


def start(root: Path, uv: str, script: str) -> tuple[list[str], dict[str, str]]:
    """The command that starts a script with the packages, and its environment."""
    needed = _NEEDED_BY_COMMAND.get(Path(script).stem, PLAIN + _FOR_CODE)
    if place := environment(root):  # they are there: uv is not needed, which matters where it cannot run
        if _ready(root, place):
            return _venv_command(place, script)
        if is_installed_wheel(root) and _has_here(needed):
            return [
                sys.executable, *(["-I"] if sys.flags.isolated else []), *(["-X", "utf8"] if sys.flags.utf8_mode else []),
                "-X", f"pycache_prefix={compiled_files()}", script,
            ], {**os.environ}
        if sibling := _sibling_venv(root, needed):
            return _venv_command(sibling, script)
        return _venv_command(place, script)
    command, env = _uv(root, uv, "run")
    return [*command, script], env


def start_plain(root: Path, uv: str, script: str) -> tuple[list[str], dict[str, str]] | None:
    """The same for a script that needs only `PLAIN`; None when this Python has it or nobody can give it."""
    if _has_here(PLAIN):
        return None
    if place := environment(root):
        if _ready(root, place):
            return _venv_command(place, script)
        if sibling := _sibling_venv(root, PLAIN):
            return _venv_command(sibling, script)
        return None
    return ([uv, "run", "--project", str(root), script], {**os.environ}) if uv else None


def fetch(root: Path, uv: str, system_certificates: bool = False) -> tuple[list[str], dict[str, str]]:
    """`system_certificates`: uv trusts what this computer trusts, and not only the list that it brings."""
    command, env = _uv(root, uv, "sync")
    if "--frozen" not in command:  # what uv.lock names, with its hashes, whatever index this computer is set to
        command.append("--frozen")
    if system_certificates:
        known = _said([uv, "help", "sync"]).stdout
        command += next((words for words in _SYSTEM_TRUST if words[0] in known), _SYSTEM_TRUST[-1])
    return command, env


def _said(command: list[str], folder: str | None = None, limit: float | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=limit)


def _are_there(root: Path, names: tuple[str, ...]) -> bool:
    if is_installed_wheel(root) and _has_here(names):
        return True
    if place := environment(root):
        return (place / "complete").is_file()
    home = root / os.environ.get("UV_PROJECT_ENVIRONMENT", ".venv")
    return any(all((site / name).is_dir() or (site / f"{name}.py").is_file() for name in names)
               for site in (*home.glob("lib/python*/site-packages"), home / "Lib" / "site-packages"))


def certificate_advice(root: Path, uv: str, for_code: bool = True) -> str:
    """What to run where a security program of the network reads HTTPS and answers with a certificate that uv does not know. "" when
    the packages are there, or do not come for another reason: uv has said that one itself."""
    if not uv or _are_there(root, PLAIN + (_FOR_CODE if for_code else ())):
        return ""
    with tempfile.TemporaryDirectory() as folder:  # nothing is installed: uv only asks for one small package
        question = [uv, "pip", "install", "--dry-run", "--no-cache", "--no-config", "--python", sys.executable, "--target", folder, "imagesize"]
        try:
            asked = _said(question, folder, _LOOK_SECONDS)
        except subprocess.TimeoutExpired:  # a network that does not answer: nobody waits longer for an advice
            return ""
    if asked.returncode == 0 or "certificate" not in asked.stderr:
        return ""
    return ("uv does not know the certificate of this network, as where a company reads HTTPS. Run this once, and uv trusts what this computer "
            f"trusts: {starter(root)} install parsers --yes --system-certificates")


def fetched(root: Path) -> None:
    if place := environment(root):
        _note_lock(root, place)


def _note_lock(root: Path, place: Path) -> None:
    """`complete` holds the `uv.lock` whose packages lie there: `scripts/gye` compares the two files, for a shell cannot work out
    `packages_key`. Two versions of the program with the same packages share the folder, and the one that started last stands in it."""
    lock, mark = (root / "uv.lock").read_bytes(), place / "complete"
    if mark.is_file() and mark.read_bytes() == lock:
        return
    new = place / f".complete.{os.getpid()}"  # in one step: a start at this moment reads a whole file
    new.write_bytes(lock)
    new.replace(mark)


def _ready(root: Path, place: Path) -> bool:
    if not (place / "complete").is_file():
        return False
    try:
        _note_lock(root, place)
    except OSError:
        pass  # a cache that cannot be written: the next start only takes the longer way again
    return True
