"""Which lessons stand in a line of a day and in a registered file, as whoever makes one of the two has to see them: side by side."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from gungye_wiki.domain.lesson_doubles import Doubles, doubles, only_in_the_line
from gungye_wiki.domain.lesson_files import Lesson
from gungye_wiki.domain.log_lessons import files_of
from gungye_wiki.domain.log_lines import LESSON
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.writer_rules import attrs_of

OF_A_FILE, OF_A_LINE = "lesson.", "log."  # what the ids of the rows begin with
ALL = "all"  # `--project` of lessons that hold for every project


@dataclass(frozen=True)
class Beside:
    """A line of a day and the lesson of a file that says the same, or nearly the same."""

    line: str  # its row
    line_id: str
    at: str  # 2026-12-14.md:8
    text: str
    project: str  # of the lesson, as it is given to `learn`
    lesson: str  # the row of the lesson
    source: str
    stands: str  # lessons.md:5
    lesson_id: str
    raw: str
    when: str
    files: tuple[str, ...]  # of both
    more: tuple[str, ...]  # what only the line says

    @property
    def only_a_copy(self) -> bool:
        """Nothing is lost when the line is taken out."""
        return not self.more


def open_doubles(rows: Rows, lessons: Mapping[str, Lesson], deleted: Collection[str], gone: Collection[str] = ()) -> tuple[tuple[Beside, ...], Doubles]:
    """`lessons`: by their row, also where there is none yet. `deleted`: keys of rows that were taken out. `gone`: lines that are in no day any more."""
    wrong = refuted_rows(rows)
    shown = {name: one for name, one in lessons.items() if f"node:{name}" not in wrong and f"node:{name}" not in deleted}
    if not shown:
        return (), Doubles()
    lines = {
        name: attrs_of(node) for node in rows.table("node")
        if node["type"] == LESSON and (name := str(node["id"])).startswith(OF_A_LINE) and name not in gone and f"node:{name}" not in wrong}
    found = doubles(lines, shown)
    named = {one.line for one in found.found}
    tied, numbers = hanging(rows, named), {
        name: json.loads(proof["locator_json"]).get("line") for proof in rows.table("evidence")
        if (name := str(proof["row_key"]).removeprefix("node:")) in named and proof["seq"] == 1}
    beside = []
    for one in found.found:
        attrs, lesson, (day, _, line_id) = lines[one.line], shown[one.lesson], one.line.removeprefix(OF_A_LINE).rpartition(".")
        beside.append(Beside(
            one.line, line_id, f"{day}.md:{numbers.get(one.line)}", f"[{attrs.get('project')}] {attrs.get('happened')} -> {attrs.get('next_time')}",
            lesson.project or ALL, one.lesson, one.lesson.removeprefix(OF_A_FILE).rpartition(".")[0], f"{lesson.place}:{lesson.line}", lesson.id, lesson.raw,
            lesson.when or str(attrs.get("applies_when") or ""), tuple(dict.fromkeys((*lesson.files, *files_of(attrs)))),
            only_in_the_line(attrs, lesson, tied[one.line])))
    return tuple(beside), found


def hanging(rows: Rows, lines: Collection[str]) -> dict[str, set[str]]:
    """What is tied to the rows of these lines, and would go with them."""
    found: dict[str, set[str]] = defaultdict(set)
    for edge in rows.table("edge"):
        if edge["rel"] != "in_project":
            for end in ("src", "dst"):
                if edge[end] in lines:
                    found[str(edge[end])].add(str(edge["rel"]))
    for table, column, what in (("review", "row_key", "a review"), ("node_concept", "node_id", "links to words")):
        for row in rows.table(table):
            if (name := str(row[column]).removeprefix("node:")) in lines:
                found[name].add(what)
    return found
