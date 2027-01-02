"""Read accepted lessons for hook events and remember what the conversation has seen."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from datetime import date
from typing import Protocol

from gungye_wiki.domain.lesson_files import Lesson
from gungye_wiki.domain.lesson_fit import REQUEST, TOOL, By, fitting
from gungye_wiki.domain.lesson_move import MOVE_TELLINGS, TOLD, move_line, told_mark
from gungye_wiki.domain.lesson_page import Holding, as_it_stands, held_lines, on_one_line, original, overflow_index, with_room
from gungye_wiki.domain.lessons_shown import history_cell

_WRITE = frozenset({
    "write", "edit", "multiedit", "notebookedit", "write_file", "edit_file", "replace", "apply_patch", "write_to_file",
    "replace_file_content", "multi_replace_file_content", "notebook_edit", "notebook_execution", "sed_file", "delete_file",
})
_SHELL = frozenset({
    "bash", "powershell", "monitor", "run_command", "shell", "local_shell", "exec_command", "run_shell_command", "manage_task",
    "send_command_input",
})
_PATHS = ("file_path", "path", "Path", "TargetFile", "AbsolutePath", "absolute_path", "notebook_path", "NotebookPath",
          "filePath", "SearchPath", "dir_path", "paths", "Paths", "files")
_PATCH_PATHS = ("*** Add File: ", "*** Update File: ", "*** Delete File: ", "*** Move to: ")
_OPENED = "skill:"  # before the name of an opened skill, in the history of what the conversation has


class LessonHookStore(Protocol):
    def original_files(self, cwd: str, home: str | None, env: Mapping[str, str] | None) -> Iterator[str]: ...
    def read(self, cwd: str) -> Sequence[Lesson]: ...
    def current_session(self) -> str: ...
    def shown(self, today: date, session_id: str, helper: str) -> set[str]: ...
    def claim(self, ids: Sequence[str], today: date, session_id: str, helper: str) -> set[str]: ...
    def held(self, lessons: Sequence[Lesson], agent: str, cwd: str) -> Mapping[str, Sequence[Holding]]: ...
    def told(self, mark: str, today: date) -> int: ...
    def log_command(self, cwd: str) -> str: ...
    def clear(self, session_id: str) -> None: ...
    def shell_paths(self, text: str) -> Iterator[str]: ...


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        if value:
            yield value
    elif isinstance(value, (list, tuple)):
        yield from (item for item in value if isinstance(item, str) and item)


class LessonHooks:
    def __init__(self, store: LessonHookStore) -> None:
        self.store = store

    def compact_recovery_notice(self, cwd: str, home: str | None = None, env: Mapping[str, str] | None = None) -> str:
        """Remind a compacted conversation where to reread the accepted originals."""
        files = dict.fromkeys(self.store.original_files(cwd, home, env))
        if not files:
            return ""
        return as_it_stands("Gungye Wiki lessons after context reset. Re-read these original files in full:\n"
                            + "\n".join(f"- {on_one_line(path)}" for path in files))

    def clear_session_shown(self, session_id: str = "") -> None:
        self.store.clear(session_id)

    def _shown_block(
        self, lessons: Sequence[Lesson], text: str, files: Sequence[str], rules: Collection[By], cwd: str, session_id: str, agent: str, helper: str,
    ) -> str:
        """Each lesson once in a conversation: whole, or counted in the line of the skill or rule that holds it, or not at all when that was read."""
        fits = fitting(lessons, text, files, rules=rules).fits
        if not fits:
            return ""
        today = date.today()
        conversation = self._conversation(session_id)
        try:
            seen = self.store.shown(today, conversation, helper) if conversation else set()
        except OSError:
            seen = set()
        unseen = [fit.lesson for fit in fits if fit.lesson.id not in seen]
        if not unseen:
            return ""
        try:
            held = self.store.held(unseen, agent, cwd)
        except (OSError, ValueError, RuntimeError):
            held = {}
        # A helper has a conversation of its own, under the same name: what the main one was shown, read or always loads is not known to be there.
        opened = {one.removeprefix(_OPENED) for one in seen if one.startswith(_OPENED)}
        read = set() if helper else {number for number, holdings in held.items() if any(one.is_read(opened) for one in holdings)}
        whole = [one for one in unseen if one.id not in held]
        folded = [one for one in unseen if one.id in held and one.id not in read]
        blocks = [f"{one.raw}\n{original(f'{one.place}:{one.line}', one.id)}" for one in whole]
        shown = with_room([block + "\n\n" for block in blocks])
        claimed = self._claim([one.id for one in (*whole[:shown], *folded)], today, conversation, helper)
        said = [block for one, block in zip(whole[:shown], blocks) if one.id in claimed]
        lines = held_lines(held[one.id][0] for one in folded if one.id in claimed)
        if not said and not lines:
            return ""
        more = overflow_index(whole, shown) if said else ""
        return as_it_stands("\n\n".join(filter(None, ("Gungye Wiki lessons for this work", *said, "\n".join(lines), more))))

    def _conversation(self, session_id: str) -> str:
        return history_cell(session_id or self.store.current_session())

    def _claim(self, ids: Sequence[str], today: date, conversation: str, helper: str = "") -> set[str]:
        """All of them where nothing can be noted: rather said twice than never."""
        try:
            return self.store.claim(ids, today, conversation, helper) if conversation and ids else set(ids)
        except (OSError, ValueError):
            return set(ids)

    def lessons_for_prompt(self, prompt: str, cwd: str, session_id: str = "", *, agent: str = "", helper: str = "") -> str:
        if not prompt.strip():
            return ""
        lessons = self.store.read(cwd)
        block = self._shown_block(lessons, prompt, (), REQUEST, cwd, session_id, agent, helper)
        return "\n\n".join(filter(None, (block, "" if helper else self._move_notice(lessons, cwd, session_id))))

    def _move_notice(self, lessons: Sequence[Lesson], cwd: str, session_id: str) -> str:
        """Once in a conversation, and in none after `MOVE_TELLINGS` of them were told with not one more lesson marked."""
        line = move_line(lessons, lambda: self.store.log_command(cwd))
        conversation = self._conversation(session_id) if line else ""
        if not conversation:
            return ""
        today, mark = date.today(), told_mark(lessons)
        try:
            if any(one.startswith(TOLD) for one in self.store.shown(today, conversation, "")) or self.store.told(mark, today) >= MOVE_TELLINGS:
                return ""
            return line if self.store.claim([mark], today, conversation, "") else ""
        except (OSError, ValueError):
            return ""

    def lessons_for_tool(
        self, tool_name: str, tool_input: Mapping[str, object], cwd: str, session_id: str = "", *, agent: str = "", helper: str = "",
    ) -> str:
        tool = tool_name.casefold()
        if tool == "skill" and agent == "claude" and not helper and (conversation := self._conversation(session_id)):
            opened = [_OPENED + name.casefold() for name in _strings(tool_input.get("skill"))]
            self._claim(opened, date.today(), conversation)
        if tool not in _WRITE and tool not in _SHELL:
            return ""
        files = [value for key in _PATHS for value in _strings(tool_input.get(key))]
        text = ""
        if tool == "apply_patch":
            files.extend(line[len(prefix):].strip() for key in ("patch", "input", "patch_text")
                         for patch in _strings(tool_input.get(key)) for line in patch.splitlines()
                         for prefix in _PATCH_PATHS if line.startswith(prefix))
        if tool in _SHELL:
            text = "\n".join(value for key in ("command", "CommandLine", "cmd", "Input", "command_line")
                             for value in _strings(tool_input.get(key)))
            files.extend(self.store.shell_paths(text))
        if not text and not files:
            return ""
        return self._shown_block(self.store.read(cwd), text, tuple(dict.fromkeys(files)), TOOL, cwd, session_id, agent, helper)
