"""The kept questions as a file of the KB folder: one question on each line, sorted.

Git carries it beside the rows, and `merge=union` lets two branches join it line by line: a question that both changed
then stands twice, and the later line is taken."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from kagkit.adapters.fs import LocalFS
from kagkit.domain.redaction import mask_tree

QUESTIONS_FILE = "questions.jsonl"
_UNION = f"{QUESTIONS_FILE} merge=union"


class QuestionsFile:
    def __init__(self, kb_dir: Path) -> None:
        self.path = kb_dir / QUESTIONS_FILE
        self._attributes = kb_dir / ".gitattributes"

    def read(self) -> list[dict[str, Any]]:
        """In the order of the file; ValueError when a line cannot be read as a kept question."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"{QUESTIONS_FILE} cannot be read ({type(exc).__name__}); set it right first") from None
        found: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                question, expected = entry["question"], entry["expected"]
                if not (isinstance(question, str) and question.strip() and isinstance(expected, list) and expected
                        and all(isinstance(i, str) and i for i in expected)):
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
        fs.replace_text(str(self.path), "".join(f"{line}\n" for line in lines))
        before = fs.read_text(str(self._attributes)) if self._attributes.is_file() else ""
        if _UNION not in before.splitlines():
            fs.replace_text(str(self._attributes), before + ("" if not before or before.endswith("\n") else "\n") + _UNION + "\n")
