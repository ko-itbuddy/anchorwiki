"""Hardened environment and config shared by every git runner."""

from __future__ import annotations

import os

_REDIRECT_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
)
# A bare repository committed inside a checkout can carry core.sshCommand: never discover one.
SAFE_CONFIG = ("-c", "safe.bareRepository=explicit")


def git_env() -> dict[str, str]:
    """A commit id must always mean the same files and history: no replaced objects, no grafts."""
    env = {k: v for k, v in os.environ.items() if k not in _REDIRECT_VARS}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.path.join(os.devnull, "none"))
    return env
