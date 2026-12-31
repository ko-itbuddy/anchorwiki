"""Which Python Gungye Wiki needs. Every command asks here before it loads anything of gungye_wiki.

This file runs on older ones too, so it imports nothing of ours at the start and uses nothing newer than Python 3.9.
"""

from __future__ import annotations

import sys
from importlib.util import find_spec
from pathlib import Path

_NEEDS = "Gungye Wiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/)."


def python_too_old(version: tuple[int, ...]) -> str:
    """What to say to an older Python, "" for one that will do."""
    return "" if version >= (3, 11) else f"{_NEEDS} Found: Python {'.'.join(map(str, version[:3]))}."


def packages_missing() -> str:
    """What to say to a Python that lacks the packages of `uv.lock`, "" for one that has them."""
    if find_spec("peewee") and find_spec("pydantic"):
        return ""
    from gungye_wiki.adapters.system.on_path import on_path  # not at the top, where an older Python would load it
    from gungye_wiki.adapters.parser_packages import certificate_advice, missing
    from gungye_wiki.adapters.program import kind_of, starter

    # In a plugin the skills turn `uv run scripts/NAME.py` into `gye NAME`, so it is told the one command that fetches them.
    root = Path(__file__).resolve().parents[1]
    if fetch := missing(root, Path(sys.argv[0]).stem):
        return f"{fetch} (this downloads them once: ask the user first)"
    if advice := certificate_advice(root, on_path("uv") or "", for_code=False):
        return f"the packages of Gungye Wiki are missing. {advice}"
    if kind_of(root) == "plugin":
        return f"the packages of Gungye Wiki are missing in this Python. Fetch them once with: {starter(root)} install parsers --yes"
    return ("the packages of Gungye Wiki are missing in this Python. Start the command with uv, which brings them: "
            f"uv run scripts/{Path(sys.argv[0]).name}; or fetch them once with: gye install parsers --yes")


def stop_if_too_old(command: str = "", packages: bool = False) -> None:
    """`packages`: the command needs those of `uv.lock`; without them it ends with 3 and says where they come from."""
    if old := python_too_old(sys.version_info[:3]):
        print(f"FAIL {command} {old}" if command else old, file=sys.stderr)
        raise SystemExit(1)
    if not packages:
        return
    argv = sys.argv[1:]
    head = argv[:argv.index("--")] if "--" in argv else argv
    if ("-h" in head or "--help" in head) and not (find_spec("peewee") and find_spec("pydantic")):
        doc = getattr(sys.modules.get("__main__"), "__doc__", None) or ""
        print(doc.strip() or f"usage: {command or Path(sys.argv[0]).stem} [options]")
        raise SystemExit(0)
    if missing := packages_missing():
        print(f"FAIL {missing}", file=sys.stderr)
        raise SystemExit(3)
