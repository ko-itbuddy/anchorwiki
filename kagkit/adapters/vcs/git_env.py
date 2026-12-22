"""The one place that starts git.

A folder that came from someone else brings git settings of its own, and git runs programs that
they name. So before the first command in a folder its own settings are listed (listing runs
nothing), and git is not started there when one of them names a program. The settings of the user
(global, system, environment) are theirs: ssh, login helpers, proxies and LFS go on working.
What our commands do not need is switched off for every repository instead of refused.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs import git_facts
from kagkit.domain.model import UntrustedRepositoryError

_REDIRECT_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
)
_SAFE_CONFIG = {
    # A bare repository committed inside a checkout can carry core.sshCommand: never discover one.
    "safe.bareRepository": "explicit",
    "core.hooksPath": os.devnull,
    "core.fsmonitor": "false",
    "core.sparseCheckout": "false",
    "gc.auto": "0",  # it also prunes worktrees
    "maintenance.auto": "false",
    "log.showSignature": "false",  # starts gpg
    # Settings given here do not reach git inside a submodule, and its own settings are not checked.
    "submodule.recurse": "false",
    "fetch.recurseSubmodules": "false",
}
# Settings that .gitmodules could overrule have to be options.
_OPTIONS = {"fetch": ("--no-recurse-submodules",), "status": ("--ignore-submodules=dirty",)}
# Keys that make git, or git-lfs, start a program in one of the commands used here, or write to a
# file the setting names. Not here, because no command used here reaches them: alias, pager,
# editor, merge drivers and tools, submodule.<name>.update, trailer, sendemail.
_PROGRAM_KEY = re.compile(
    r"""(?:
      core\.(?:sshcommand|gitproxy|askpass|alternaterefscommand)
    | credential\.(?:.+\.)?helper
    | diff\.(?:external|.+\.(?:command|textconv))
    | filter\..+\.(?:clean|smudge|process)
    | gc\.recentobjectshook
    | gpg\.(?:.+\.)?(?:program|defaultkeycommand)
    | hook\..+\.(?:command|event)
    | http\.(?:.+\.)?(?:cookiefile|savecookies)
    | includeif\..+                     # may be true only in the temporary worktree
    | lfs\.(?:customtransfer\..+|extension\..+|.*standalonetransferagent)
    | protocol\..+
    | remote\..+\.(?:uploadpack|receivepack|vcs)
    | uploadpack\.packobjectshook
    )""",
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)
_ADDRESS_KEY = re.compile(r"remote\..+\.(?:url|pushurl)", re.IGNORECASE | re.DOTALL)
_REWRITE_KEY = re.compile(r"url\.(.*)\.(?:insteadof|pushinsteadof)", re.IGNORECASE | re.DOTALL)
_HELPER_ADDRESS = re.compile(r"[A-Za-z0-9+.-]+::")  # `ext::<command>` and other transport programs
_HELPER_NAME = re.compile(r"[a-z][a-z0-9-]*")  # `store`, `osxkeychain`: programs of git or the user
_LFS_COMMANDS = frozenset({  # what `git lfs install --local` writes
    "git-lfs clean -- %f", "git-lfs smudge -- %f", "git-lfs smudge --skip -- %f",
    "git-lfs filter-process", "git-lfs filter-process --skip",
})


def git_env() -> dict[str, str]:
    """A commit id must always mean the same files and history: no replaced objects, no grafts."""
    env = {k: v for k, v in os.environ.items() if k not in _REDIRECT_VARS}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.path.join(os.devnull, "none"))
    return env


def _program() -> str:
    """Windows looks for a program in the current folder first, which may be the foreign one."""
    if os.name == "nt":
        for folder in os.get_exec_path():
            if os.path.isabs(folder) and os.path.isfile(found := os.path.join(folder, "git.exe")):
                return found
        raise FileNotFoundError("git.exe is not on PATH")
    return "git"


def _command(args: list[str]) -> list[str]:
    config = [part for key, value in _SAFE_CONFIG.items() for part in ("-c", f"{key}={value}")]
    return [_program(), "--no-pager", *config, args[0], *_OPTIONS.get(args[0], ()), *args[1:]]


def run_git(cwd: Path | str, args: list[str], **how: Any) -> subprocess.CompletedProcess[Any]:
    """Run git in `cwd`, unless the settings of that repository name a program of their own."""
    git_facts.once(("git-trust", str(cwd)), lambda: _require_harmless(cwd))
    return subprocess.run(_command(args), cwd=str(cwd), env=git_env(), capture_output=True, check=False, **how)


def _require_harmless(cwd: Path | str) -> bool:
    listed = _ask(cwd, "config", "--list", "--show-scope", "-z")
    if listed.returncode != 0:
        raise UntrustedRepositoryError(
            f"git could not list its settings in {cwd} (exit {listed.returncode}); git 2.26 or newer is needed"
        )
    parts = listed.stdout.split("\0")
    keys = sorted({
        key
        for scope, entry in zip(parts[::2], parts[1::2])
        if scope not in ("system", "global", "command")
        for key, _, value in (entry.partition("\n"),)
        if _starts_program(key, value)
    })
    if keys and (folder := _folder_of(cwd)) not in trusted_folders():
        shown = ", ".join("".join(c if c.isprintable() else "?" for c in key)[:80] for key in keys[:5])
        more = f" and {len(keys) - 5} more" if len(keys) > 5 else ""
        raise UntrustedRepositoryError(
            f"git was not started in {folder}: the settings in that folder can start a program ({shown}{more}). "
            f"Someone else may have written them. Only the user may decide to trust them, by adding this line to {trust_file()}: {folder}"
        )
    return True


def _starts_program(key: str, value: str) -> bool:
    if _ADDRESS_KEY.fullmatch(key):
        return bool(_HELPER_ADDRESS.match(value))
    if rewrite := _REWRITE_KEY.fullmatch(key):
        return bool(_HELPER_ADDRESS.match(rewrite.group(1)))
    if not value or not _PROGRAM_KEY.fullmatch(key):
        return False
    lower = key.lower()
    if lower.startswith("credential."):
        return not _HELPER_NAME.fullmatch(value)
    return not (lower.startswith("filter.lfs.") and value in _LFS_COMMANDS)


def _ask(cwd: Path | str, *args: str) -> subprocess.CompletedProcess[str]:
    """Only for commands that start nothing, whatever the settings say."""
    return subprocess.run(
        _command(list(args)), cwd=str(cwd), env=git_env(), capture_output=True, check=False,
        text=True, encoding="utf-8", errors="replace",
    )


def _folder_of(cwd: Path | str) -> Path:
    """The folder the settings belong to: also for a worktree, whose settings are the repository's."""
    said = _ask(cwd, "rev-parse", "--git-common-dir").stdout.rstrip("\n")
    common = (Path(cwd) / said).resolve()
    return common.parent if common.name == ".git" else common


def trust_file() -> Path:
    """A list of the user's own, one folder a line. It never lies in a KB or a source."""
    base = os.environ.get("KAG_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".config" / "anchorwiki") / "trusted-folders.txt"


def trusted_folders() -> frozenset[Path]:
    file = trust_file()
    try:
        info = file.stat()
        if hasattr(os, "getuid") and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022):
            return frozenset()  # others can write to it
        lines = [line.strip() for line in file.read_text(encoding="utf-8").splitlines()]
    except (OSError, UnicodeDecodeError):
        return frozenset()
    named = (Path(line).expanduser() for line in lines if line and not line.startswith("#"))
    return frozenset(folder.resolve() for folder in named if folder.is_absolute())
