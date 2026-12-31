"""The kept questions as a file of the KB folder: one question on each line, sorted.

Git carries it beside the rows, and `merge=union` lets two branches join it line by line: a question that both changed
then stands twice, and the later line is taken. Both this file and `.gitattributes` are read by `read_kept`: neither may be
a link, and no question holds a sign that moves the cursor."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.kept_files import read_kept
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.told import has_control

QUESTIONS_FILE = "questions.jsonl"
_ATTRIBUTES_FILE = ".gitattributes"
_UNION = f"{QUESTIONS_FILE} merge=union"


class QuestionsFile:
    def __init__(self, kb_dir: Path) -> None:
        self._kb_dir = kb_dir
        self.path = kb_dir / QUESTIONS_FILE
        self._attributes = kb_dir / _ATTRIBUTES_FILE

    def _text(self, name: str) -> str:
        """Of a file that is not there, nothing."""
        try:
            return read_kept(self._kb_dir, name)
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"{name} cannot be read ({type(exc).__name__}); set it right first") from None

    def read(self) -> list[dict[str, Any]]:
        """In the order of the file; ValueError when a line cannot be read as a kept question."""
        self._text(_ATTRIBUTES_FILE)  # `keep` takes its lines over; one that is not read stops a write before any row
        text = self._text(QUESTIONS_FILE)
        found: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                question, expected = entry["question"], entry["expected"]
                if not (isinstance(question, str) and question.strip() and isinstance(expected, list) and expected
                        and all(isinstance(i, str) and i for i in expected)) or has_control(entry):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise ValueError(f"{QUESTIONS_FILE} line {number} is not a kept question; set it right first") from None
            found[(question, tuple(expected))] = entry
        return list(found.values())

    def keep(self, questions: Sequence[Mapping[str, Any]]) -> None:
        """All of them, written as a whole. The caller holds the lock of the rows."""
        ordered = sorted(questions, key=lambda q: (q["expected"], q["question"]))
        lines = [json.dumps(mask_tree(dict(q)), ensure_ascii=False, sort_keys=True) for q in ordered]
        fs = LocalFS()
        before = self._text(_ATTRIBUTES_FILE)
        self._text(QUESTIONS_FILE)  # refused here too where it is no file of this wiki
        fs.replace_text(str(self.path), "".join(f"{line}\n" for line in lines))
        if _UNION not in before.splitlines():
            fs.replace_text(str(self._attributes), before + ("" if not before or before.endswith("\n") else "\n") + _UNION + "\n")
