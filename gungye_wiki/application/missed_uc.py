"""The questions a KB had no answer for: a list on this machine, to see which words are missing.

It holds what people asked, so it is off unless `missed = "on"` stands in kb.toml, and each answer
that adds to it says where it is. It never leaves the machine: only this user can read it and git
ignores it. Values that look like keys are masked (`domain/redaction.py`); a password written as a
plain word is not recognized.
"""

from __future__ import annotations

import json
from typing import Any

from gungye_wiki.domain.model import KBConfig
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.ports.protocols import Clock, WorkspaceFS

KEEP = 500
FOLDER = (".state", "missed")


def _entries(text: str) -> dict[str, dict[str, Any]]:
    """What can be read of the list. It is a help and no record: anything damaged is left behind."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return {
        q["question"]: {"question": q["question"], "times": q["times"], "last": str(q.get("last", ""))}
        for q in (data if isinstance(data, list) else ())
        if isinstance(q, dict) and isinstance(q.get("question"), str) and type(q.get("times")) is int
    }


def note_missed(fs: WorkspaceFS, clock: Clock, cfg: KBConfig, kb_dir: str, question: str) -> str:
    """Put `question` on the list; one asked again only counts up. The path of the list, "" when nothing is kept."""
    asked = mask_values(" ".join(question.split()))[:300]
    if not cfg.missed or cfg.cache == "null" or not asked:
        return ""
    folder = fs.join_path(kb_dir, *FOLDER)
    path = fs.join_path(folder, "questions.json")

    def add(text: str) -> str:
        known = _entries(text)
        times = known.pop(asked, {"times": 0})["times"] + 1
        known[asked] = {"question": asked, "times": times, "last": clock.now().date().isoformat()}
        return json.dumps(list(known.values())[-KEEP:], ensure_ascii=False, indent=2) + "\n"

    fs.change_private(fs.join_path(folder, ".gitignore"), lambda _: "*\n")
    fs.change_private(path, add)
    return path
