"""Whether the Java or the Node on PATH is new enough for a server, and what to do when it is not."""

from __future__ import annotations

import json
import subprocess

from kagkit.adapters.lsp.catalog import Pinned, missing_programs
from kagkit.adapters.on_path import on_path
from kagkit.domain.signs import is_number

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


def unmet(server: Pinned) -> str:
    """What keeps the server from running on this machine, in one sentence; "" when nothing does."""
    if lacking := missing_programs(server):
        return f"needs {', '.join(lacking)} on PATH"
    for name, program, flag, needed in (
        ("Java", "java", "-version", (server.java,) if server.java else ()),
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
    return ""
