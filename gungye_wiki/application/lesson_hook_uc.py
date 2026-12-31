"""Read accepted lessons for hook events and remember what the conversation has seen."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from datetime import date
from typing import Protocol

from gungye_wiki.domain.lesson_files import Lesson
from gungye_wiki.domain.lesson_fit import REQUEST, TOOL, By, fitting
from gungye_wiki.domain.lesson_page import as_it_stands, original, overflow_index, with_room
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


class LessonHookStore(Protocol):
    def original_files(self, cwd: str, home: str | None, env: Mapping[str, str] | None) -> Iterator[str]: ...
    def read(self, cwd: str) -> Sequence[Lesson]: ...
    def current_session(self) -> str: ...
    def shown(self, today: date, session_id: str) -> set[str]: ...
    def remember(self, ids: Sequence[str], today: date, session_id: str) -> None: ...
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
                            + "\n".join(f"- {path}" for path in files))

    def clear_session_shown(self, session_id: str = "") -> None:
        self.store.clear(session_id)

    def _shown_block(self, lessons: Sequence[Lesson], text: str, files: Sequence[str], rules: Collection[By], session_id: str) -> str:
        fits = fitting(lessons, text, files, rules=rules).fits
        if not fits:
            return ""
        today = date.today()
        conversation = history_cell(session_id or self.store.current_session())
        try:
            seen = self.store.shown(today, conversation) if conversation else set()
        except OSError:
            seen = set()
        unseen = [fit.lesson for fit in fits if fit.lesson.id not in seen]
        if not unseen:
            return ""
        blocks = [f"{one.raw}\n{original(f'{one.place}:{one.line}', one.id, held_by=one.held_by)}" for one in unseen]
        shown = with_room([block + "\n\n" for block in blocks])
        try:
            if conversation:
                self.store.remember([one.id for one in unseen[:shown]], today, conversation)
        except (OSError, ValueError):
            pass
        return as_it_stands("\n\n".join(filter(None, ("Gungye Wiki lessons for this work", *blocks[:shown], overflow_index(unseen, shown)))))

    def lessons_for_prompt(self, prompt: str, cwd: str, session_id: str = "") -> str:
        return self._shown_block(self.store.read(cwd), prompt, (), REQUEST, session_id) if prompt.strip() else ""

    def lessons_for_tool(self, tool_name: str, tool_input: Mapping[str, object], cwd: str, session_id: str = "") -> str:
        tool = tool_name.casefold()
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
        return self._shown_block(self.store.read(cwd), text, tuple(dict.fromkeys(files)), TOOL, session_id) if text or files else ""
