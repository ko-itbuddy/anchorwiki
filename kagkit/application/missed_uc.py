"""The questions a KB had no answer for: a list on this machine, to see which words are missing.

It never leaves the machine. Its folder ignores itself in git, keys and the like are masked, and
`missed = "off"` in kb.toml keeps nothing. A KB with `cache = "null"` keeps nothing either.
"""

from __future__ import annotations

from kagkit.domain.model import KBConfig
from kagkit.domain.redaction import mask_values
from kagkit.ports.protocols import Clock, WorkspaceFS

KEEP = 500
FOLDER = (".state", "missed")


def note_missed(fs: WorkspaceFS, clock: Clock, cfg: KBConfig, kb_dir: str, question: str) -> bool:
    """Put `question` on the list; one asked again only counts up. False when nothing is kept."""
    asked = mask_values(" ".join(question.split()))[:300]
    if not cfg.missed or cfg.cache == "null" or not asked:
        return False
    folder = fs.join_path(kb_dir, *FOLDER)
    path = fs.join_path(folder, "questions.json")
    try:
        known = {q["question"]: q for q in fs.read_json(path)} if fs.exists(path) else {}
    except (ValueError, TypeError, KeyError):
        known = {}  # a damaged list is started again: it is a help, not a record
    before = known.pop(asked, {"times": 0})
    known[asked] = {"question": asked, "times": int(before["times"]) + 1, "last": clock.now().date().isoformat()}
    fs.mkdir(folder)
    fs.replace_text(fs.join_path(folder, ".gitignore"), "*\n")
    fs.write_json(path, list(known.values())[-KEEP:])
    return True
