"""Find the shipped lesson use case from a hook started with Python's isolated mode."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from gungye_wiki.application.lesson_hook_uc import LessonHooks


def lesson_use_case() -> LessonHooks:
    root = str(Path(__file__).resolve().parents[2])
    before = sys.dont_write_bytecode
    sys.path.insert(0, root)
    try:
        sys.dont_write_bytecode = True
        from gungye_wiki.adapters.lesson_hook_store import LocalLessonHookStore
        from gungye_wiki.application.lesson_hook_uc import LessonHooks

        return LessonHooks(LocalLessonHookStore())
    finally:
        sys.dont_write_bytecode = before
        sys.path.pop(0)


def session_id(data: Mapping[str, object]) -> str:
    return str(data.get("session_id") or data.get("rootConversationId") or data.get("conversationId") or "")


def tool_context(
    agent: str, data: Mapping[str, object], tool: str, given: Mapping[str, object], folder: str,
) -> str:
    lesson = lesson_use_case().lessons_for_tool(tool, given, folder, session_id(data), agent=agent, helper=str(data.get("agent_id") or ""))
    if not lesson:
        return ""
    if agent == "agy":
        return json.dumps({"decision": "allow", "systemMessage": lesson, "reason": lesson}, ensure_ascii=False)
    event = "BeforeTool" if agent == "gemini" else "PreToolUse"
    payload: dict[str, object] = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": lesson}}
    if agent == "gemini":
        # BeforeTool does not document additionalContext. Keep the advisory in the common output too.
        payload.update(decision="allow", systemMessage=lesson)
    return json.dumps(payload, ensure_ascii=False)
