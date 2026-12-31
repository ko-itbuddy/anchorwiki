"""Whether the Java, the PHP or the Node on PATH is new enough for a server, and what to do when it is not."""

from __future__ import annotations

import json
import subprocess

from gungye_wiki.adapters.lsp.catalog import Pinned, missing_programs
from gungye_wiki.adapters.system.kind import php_is_without_posix
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.domain.signs import is_number

Version = tuple[int, ...]


def _numbers(word: str) -> Version:
    """(22, 22, 3) of `^22.22.3`, (21,) of `21-ea`, () of `*`."""
    found: list[int] = []
    for part in word.strip("\"'v^~>=").replace("-", ".").replace("_", ".").split("."):
        if not is_number(part):
            break
        found.append(int(part))
    return tuple(found)


def lowest(wanted: str) -> Version:
    """The oldest version in a range as npm writes it: (18, 19, 0) of `^18.19.0 || >=20.6.0`."""
    ways = [way.replace(">=", " ").split() for way in wanted.split("||")]
    return min(max((_numbers(word) for word in way if not word.startswith("<")), default=()) for way in ways)


def _node_for(server: Pinned) -> Version:
    """What every package of the lock file can live with."""
    packages = json.loads(server.lock_file.read_text(encoding="utf-8"))["packages"].values()
    asked = [p["engines"].get("node", "") for p in packages if isinstance(p.get("engines"), dict)]
    return max(map(lowest, asked), default=())


def _said(program: str, flag: str) -> Version | None:
    """The version that a program names; None when it cannot be started."""
    try:
        done = subprocess.run([program, flag], capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    found = next((n for word in (done.stdout + done.stderr).split() if (n := _numbers(word))), ())
    return found[1:] if found[:1] == (1,) else found  # Java 8 calls itself 1.8


def remedy(server: Pinned) -> str:
    """What a person does about `unmet`; "" when nothing keeps the server from running."""
    if lacking := missing_programs(server):
        return f"install {', '.join(lacking)} and put {'them' if len(lacking) > 1 else 'it'} on PATH"
    return unmet(server).partition(": ")[2]


def _without_extensions(server: Pinned) -> str:
    """Which extensions of PHP are not loaded, and what to do; "" when all are there or PHP does not tell."""
    at = on_path("php") if server.php_extensions else None
    if at is None:
        return ""
    try:
        done = subprocess.run([at, "-m"], capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    loaded = done.stdout.lower().split()
    lacking = [name for name in server.php_extensions if name not in loaded]
    if done.returncode or "[php" not in loaded or not lacking:
        return ""
    needs = f"needs the PHP extension {', '.join(lacking)}, which {at} does not have"
    if php_is_without_posix() and "posix" in lacking:
        return f"{needs}: PHP for Windows comes without posix, so {server.title} runs on macOS, Linux and in WSL, and PHP is read by the parser alone here"
    return f"{needs}: install or enable it and try again"


def unmet(server: Pinned) -> str:
    """What keeps the server from running on this machine, in one sentence; "" when nothing does."""
    if lacking := missing_programs(server):
        return f"needs {', '.join(lacking)} on PATH"
    for name, program, flag, needed in (
        ("Java", "java", "-version", (server.java,) if server.java else ()),
        ("PHP", "php", "--version", _numbers(server.php)),
        ("Node", "node", "--version", _node_for(server) if server.kind == "npm" else ()),
    ):
        at = on_path(program) if needed and program in server.needs else None
        if at is None:
            continue
        found = _said(at, flag)
        if found is None or found and found < needed:
            has = f"is {'.'.join(map(str, found))}" if found else "does not start"
            return (f"needs {name} {'.'.join(map(str, needed))} or newer, but {at} {has}: "
                    f"install a newer {name}, put it first on PATH and try again")
    return _without_extensions(server)
