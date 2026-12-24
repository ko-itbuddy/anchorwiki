"""What the user recorded about a source: the branch that runs, and when its service ended. Nothing recorded means unknown."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from kagkit.domain.repository import REPOSITORY

RUNNING, ENDED = "running_branch", "ended"
ENDED_MARK = "운영 종료"
UNKNOWN = "운영 상태 모름"  # neither the running branch nor an end is written: nobody may take it for running
NOT_THERE = "아직 운영 브랜치에 없음"
NOT_TOLD = "운영 브랜치에 있는지 확인 못 함"


def stands_on(blob: str | None, text: str | None, locator: Mapping[str, Any], anchor: Mapping[str, Any]) -> str:
    """"" when the cited lines stand in the file of the running branch, at any line; otherwise the mark.

    `blob` and `text` describe that file: "" for one that is not there, None for what is not known.
    """
    if blob == "":
        return NOT_THERE
    if blob is not None and blob == anchor.get("blob_sha"):
        return ""
    expected = anchor.get("sha256")
    if text is None or not expected:
        return NOT_TOLD
    first = int(locator.get("line", 1))
    span = max(1, int(locator.get("line_end", first)) - first + 1)
    lines = text.replace("\r\n", "\n").split("\n")
    for at in range(max(1, len(lines) - span + 1)):
        block = "\n".join(lines[at:at + span])
        if expected in (_sha256(block), _sha256(block.strip("\n"))):
            return ""
    return NOT_THERE


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ended_mark(settings: Mapping[str, Any]) -> str:
    day = settings.get(ENDED)
    return f"{ENDED_MARK} {day}" if day else ""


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
