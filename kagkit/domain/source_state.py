"""What the user recorded about a source: the branch that runs, and when its service ended. Nothing recorded means unknown."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from kagkit.domain.repository import REPOSITORY

RUNNING, ENDED = "running_branch", "ended"
UNKNOWN = "운영 상태 모름"  # neither the running branch nor an end is written: nobody may take it for running


def ended_mark(settings: Mapping[str, Any]) -> str:
    day = settings.get(ENDED)
    return f"운영 종료 {day}" if day else ""


def said_of_source(branch: str, settings: Mapping[str, Any]) -> str:
    """What stands behind the name of a source where the answer says what was read; "" when there is nothing to say.

    `branch` is the one that was read, "" for a folder that is read as it is.
    """
    running, notes = settings.get(RUNNING), ""
    if branch:
        other = f", not the running branch {running}: it may hold what is not released" if running and running != branch else ""
        notes = f" (branch {branch}{other})"
    elif running:
        notes = f" (running branch {running}: not compared, this folder is read as it is)"
    if ended := ended_mark(settings):
        return f"{notes} ({ended})"
    is_repository = branch or settings.get(REPOSITORY)
    return f"{notes} ({UNKNOWN})" if is_repository and not running else notes
