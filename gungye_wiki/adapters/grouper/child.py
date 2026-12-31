"""Runs an algorithm in a process of its own: a crash, a hang or a print of it stays there."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.domain.grouping import Group, GroupEdge, GroupingFailed, GroupNode, UnknownGrouper
from gungye_wiki.ports.grouper import Grouper

CHILD = "--child"  # the first argument of the script that calls `answer`; then name, input file, output file


TIME_LIMIT = 300.0  # seconds for one run of an algorithm


class ChildRun:
    """`script` is started with this Python and calls `answer`. Files instead of pipes: what the algorithm
    itself has started may keep a pipe open for ever."""

    def __init__(self, script: Path, name: str, seconds: float) -> None:
        self.script, self.name, self.seconds = script, name, seconds

    def __call__(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge], seed: int = 0) -> tuple[str, str, list[Group]]:
        with tempfile.TemporaryDirectory(prefix="gungye-wiki-group-", ignore_cleanup_errors=True) as folder:
            given, answered, said = (Path(folder) / name for name in ("given.json", "answered.json", "said.txt"))
            given.write_text(json.dumps([nodes, edges]), encoding="utf-8")
            with said.open("wb") as out:
                # Each seed sorts sets of texts in another way, as another computer may do.
                child = subprocess.Popen(
                    [sys.executable, str(self.script), CHILD, self.name, str(given), str(answered)],
                    stdin=subprocess.DEVNULL, stdout=out, stderr=out, env={**os.environ, "PYTHONHASHSEED": str(seed)})
                try:
                    code = child.wait(self.seconds)
                except subprocess.TimeoutExpired as exc:
                    raise GroupingFailed(f"{self.name!r} took longer than {self.seconds:g} s and was ended (--timeout)") from exc
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
            if code:
                lines = [x.strip() for x in said.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
                raise GroupingFailed(f"{self.name!r} ended with exit {code}" + (f": {lines[-1][:300]}" if lines else ""))
            try:
                return _read(json.loads(answered.read_text(encoding="utf-8")))
            except GroupingFailed:
                raise
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise GroupingFailed(f"{self.name!r} gave no list of groups (key, label, members): {exc}") from exc


def _read(found: dict[str, Any]) -> tuple[str, str, list[Group]]:
    if "unknown" in found:
        raise UnknownGrouper(found["unknown"])
    if found.get("changed"):
        raise GroupingFailed(f"{found['name']!r} changes the lists it is given")
    groups = [Group(name, label, tuple(members)) for name, label, members in found["groups"]]
    texts = [found["name"], found["version"], *(text for g in groups for text in (*g[:2], *g.members))]
    if not all(isinstance(text, str) for text in texts):
        raise TypeError("name, version, key, label and members have to be texts")
    return found["name"], found["version"], groups


def answer(make: Any, name: str, given: str, answered: str) -> int:
    """The child's side. `make`: a name -> its algorithm, ValueError for one that is not on the list."""
    raw_nodes, raw_edges = json.loads(Path(given).read_text(encoding="utf-8"))
    nodes, edges = [GroupNode(*n) for n in raw_nodes], [GroupEdge(*e) for e in raw_edges]
    kept = list(nodes), list(edges)
    found: dict[str, Any]
    try:
        grouper: Grouper = make(name)
    except ValueError as exc:
        found = {"unknown": str(exc)}
    else:
        groups = [[one, label, list(members)] for one, label, members in grouper.group(nodes, edges)]
        found = {"name": grouper.name, "version": grouper.version, "groups": groups, "changed": (nodes, edges) != kept}
    Path(answered).write_text(json.dumps(found), encoding="utf-8")
    return 0
