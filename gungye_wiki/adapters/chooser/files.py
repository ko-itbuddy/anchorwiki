"""The assistant of the session answers: the questions are printed, and it writes the answers to a
file. No key, and no name out of the code leaves the machine."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.domain.keyword_choice import UNSURE, Answer, Question


class FileChooser:
    name = "session"
    most_options = 60
    most_questions = 40

    def __init__(self, path: Path) -> None:
        try:
            held = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            held = None
        self.readable = isinstance(held, dict)
        held = held if isinstance(held, dict) else {}
        self._choices = [c for c in _list(held.get("choices")) if isinstance(c, dict)]
        self.new = [n for n in _list(held.get("new")) if isinstance(n, dict)]  # keywords that the assistant made

    def choose(self, questions: Sequence[Question]) -> list[Answer]:
        """Every answer of the file, also one to a word that was not asked: the caller refuses it.

        `sure` is true or false: a figure that a model gives itself is not measured.
        """
        return [
            Answer(str(c.get("word", "")).lower(), str(c.get("choice", UNSURE)), 1.0 if c.get("sure") is True else 0.0)
            for c in self._choices
        ]


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []
