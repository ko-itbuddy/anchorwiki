"""The programs that work beside Gungye Wiki: which are here, and what is connected. Each is found by its command on
PATH and asked by the command it publishes; no file of theirs is read. A program that is not here has no line."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.reader.config import load_models_config
from gungye_wiki.adapters.system.home_place import user_home
from gungye_wiki.adapters.vcs.trust import shown
from gungye_wiki.domain.versions_fit import FITS, NOTE, Finding

# Neither may look for an update or send anything while it is asked.
_QUIET = {"SKILLSHARE_AUTO_UPDATE_CHECK": "0", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}
_HOME_OF_SKILLS = "ko-itbuddy/gungye-wiki"
_JAO = "jao-orchestrator"


def companions(root: Path, find: Callable[[str], str | None]) -> Iterator[Finding]:
    """`root`: the folder of this program. `find`: the full path of a command, None when PATH has none."""
    if skillshare := find("skillshare"):
        yield _skillshare(skillshare, root)
    if claude := find("claude"):  # JAO is a plugin of Claude Code and has no command of its own
        yield from _jao(claude)
    if find("ollama"):
        yield _ollama(root)


def _listed(command: list[str]) -> list[dict[str, Any]] | None:
    """The list that a program prints as JSON; None when it gives none."""
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
            env={**os.environ, **_QUIET}, cwd=user_home(), stdin=subprocess.DEVNULL,  # not the open folder, which may be a stranger's
        )
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return None
    return [one for one in found if isinstance(one, dict)] if isinstance(found, list) else None


def _skillshare(program: str, root: Path) -> Finding:
    skills = _listed([program, "list", "-g", "--json", "--no-tui"])
    if skills is None:
        return Finding("skillshare", NOTE, "installed; which skills it shares is not known", "skillshare list says why")
    ours = sum(_is_ours(str(one.get("source") or ""), root) for one in skills)
    if not ours:
        return Finding("skillshare", FITS, "installed; none of the skills of Gungye Wiki come through it")
    return Finding("skillshare", FITS, f"installed; {ours} skills of Gungye Wiki come through it")


def _is_ours(source: str, root: Path) -> bool:
    return _HOME_OF_SKILLS in source.replace("\\", "/") or Path(source).is_relative_to(root)


def _jao(claude: str) -> Iterator[Finding]:
    plugins = _listed([claude, "plugin", "list", "--json"])
    if plugins is None:
        yield Finding("jao", NOTE, "whether it is installed is not known", "claude plugin list --json says why")
        return
    found = [one for one in plugins if str(one.get("id")).partition("@")[0] == _JAO]
    if not found:
        return
    if not (on := [one for one in found if one.get("enabled")]):
        yield Finding("jao", FITS, f"the plugin {_JAO} is installed in Claude Code and switched off")
        return
    version = shown(on[0].get("version") or "", 40)
    yield Finding("jao", FITS, f"the plugin {_JAO} {version} is on in Claude Code; it picks the model itself, Gungye Wiki hands it nothing")


def _ollama(root: Path) -> Finding:
    try:
        config = load_models_config(root)
        backend, model = config["reader"]["backend"], config["ollama"]["model"]
    except (OSError, RuntimeError, ValueError, LookupError) as exc:
        return Finding("ollama", NOTE, f"installed; which passage reader is set is not known: {shown(exc, 200)}", "correct kag.yaml")
    if backend == "ollama":
        return Finding("ollama", FITS, f"installed; the passage reader uses it, with the model {shown(model, 60)}")
    return Finding("ollama", FITS, f"installed; not connected: the passage reader is {shown(backend, 40)} (GUNGYE_WIKI_READER_BACKEND=ollama switches it)")
