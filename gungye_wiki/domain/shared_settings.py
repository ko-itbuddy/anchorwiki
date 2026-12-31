"""A settings file that other tools write too: whether the part that Gungye Wiki put there still works.

What others add is not looked at, unless it would switch our hooks off or change what they run."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

SHARED = (".claude/settings.json", ".gemini/settings.json")
# Variables that decide which program the guard is, or what it reads, and whatever begins as in _STEERED.
_STEERING = (
    "PATH", "PATHEXT", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SHELL", "COMSPEC", "BASH_ENV", "ENV", "ZDOTDIR",
    "CLAUDE_PROJECT_DIR", "GEMINI_PROJECT_DIR",
)
_STEERED = ("GUNGYE_WIKI_", "ANCHORWIKI_", "KAG_", "PYTHON", "UV_", "XDG_", "LD_", "DYLD_", "GIT_")


def problems(ours: str, theirs: str) -> list[str]:
    """Empty when every entry of ours is in `theirs` as we wrote it and nothing there turns it off."""
    try:
        mine, found = json.loads(ours), json.loads(theirs)
    except (ValueError, RecursionError):
        return ["it is no JSON"]
    if not isinstance(found, dict):
        return ["it is no JSON object"]
    return [*_lacking(mine, found, ""), *_switched_off(found)]


def _lacking(ours: Any, theirs: Any, at: str) -> Iterator[str]:
    if isinstance(ours, dict) and isinstance(theirs, dict):
        for key, value in ours.items():
            name = f"{at}.{key}" if at else key
            if key in theirs:
                yield from _lacking(value, theirs[key], name)
            else:
                yield f"{name} is missing"
    elif isinstance(ours, list) and isinstance(theirs, list):
        if not all(any(_holds(entry, other) for other in theirs) for entry in ours):
            yield f"an entry of ours in {at} is missing or changed"
    elif not _same(ours, theirs):
        yield f"{at} is changed"


def _holds(ours: Any, theirs: Any) -> bool:
    """A group of hooks may run commands of others beside ours; its matcher and each of our commands are exactly ours."""
    if not (isinstance(ours, dict) and isinstance(ours.get("hooks"), list)):
        return _same(ours, theirs)
    if not (isinstance(theirs, dict) and isinstance(theirs.get("hooks"), list) and theirs.keys() == ours.keys()):
        return False
    return all(_same(value, theirs[key]) for key, value in ours.items() if key != "hooks") and all(
        any(_same(command, other) for other in theirs["hooks"]) for command in ours["hooks"])


def _same(ours: Any, theirs: Any) -> bool:
    return type(ours) is type(theirs) and ours == theirs


def _switched_off(found: dict[str, Any]) -> Iterator[str]:
    """Settings of others that leave our entries in place and stop them from doing their work."""
    for key in ("disableAllHooks", "allowManagedHooksOnly"):
        if found.get(key):
            yield f"{key} turns the guard off"
    env = found.get("env")
    for name in env if isinstance(env, dict) else ():
        if str(name).upper() in _STEERING or str(name).upper().startswith(_STEERED):
            yield f"env.{name} changes what the guard runs"
    for block in ("hooks", "hooksConfig", "tools"):
        given = found.get(block)
        if not isinstance(given, dict):
            continue
        if given.get("enableHooks" if block == "tools" else "enabled") is False or block != "tools" and given.get("disabled"):
            yield f"{block} switches hooks off"
