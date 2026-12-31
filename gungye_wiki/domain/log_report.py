"""The report of some days of the work log, and the check of a text that somebody made from it. No sentence is made here."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from gungye_wiki.domain.answer_schema import grade_badge
from gungye_wiki.domain.decision import OPEN, REPLACED
from gungye_wiki.domain.log_lines import HEADINGS, PERSON

NO_RECORD = "기록 없음"
_ID = re.compile(r"(?<![\w.])log\.\d{4}-\d{2}-\d{2}\.[a-z0-9]{2,12}(?![\w])")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_NOTHING = re.compile(rf"^(?:[-*]\s+)?{NO_RECORD}\b")
_RULE = re.compile(r"^\|?[\s:|-]*-{3}[\s:|-]*$")
_SURE = re.compile(r"\[(?:confirmed|tool-checked)")


@dataclass(frozen=True)
class Reported:
    """The rows of the lines of some days, as an answer gave them."""

    first: date
    last: date  # never after today
    facts: tuple[Mapping[str, Any], ...]  # of an AnswerPacket
    changed: tuple[str, ...]  # nodes whose line says something else now, or is gone
    attrs: Mapping[str, Mapping[str, Any]]  # of each node: its project, its day, its status
    badge: str = "미확인"

    def days_without(self) -> list[str]:
        held = {str(self.attrs[i].get("day")) for i in (*(str(f["id"]) for f in self.facts), *self.changed)}
        every = (self.first + timedelta(days=n) for n in range((self.last - self.first).days + 1))
        return [day for d in every if (day := d.isoformat()) not in held]


def _cell(text: object) -> str:
    return " ".join(str(text).replace("|", "\\|").split())


def _where(fact: Mapping[str, Any]) -> tuple[str, str]:
    """`2026-12-14.md:4` and the version of the line itself: the first evidence; a second one is what ended it."""
    for pin in fact.get("evidence") or []:
        locator = str(pin.get("locator") or "")
        return f"{locator.split('#')[0]}:{locator.rpartition(':')[2]}", str(pin.get("version") or "")
    return "", ""


def _stands(fact: Mapping[str, Any], attrs: Mapping[str, Any]) -> str:
    """What a reader must know beside the text."""
    decision = fact.get("decision") or {}
    if decision.get("state") == OPEN:
        return " [미정]"
    if decision.get("state") == REPLACED:
        return f" [대체됨: {decision.get('replaced_by')}]"
    if attrs.get("status") == "ended":
        return f" [끝남: {attrs.get('ended_on')}]"
    return f" [마감: {attrs['due']}]" if attrs.get("due") else ""


def render(report: Reported) -> str:
    first, last = report.first.isoformat(), report.last.isoformat()
    lines = [f"# 작업 일지: {first}" + (f" ~ {last}" if last != first else "")]
    of_project: dict[str, list[Mapping[str, Any]]] = {}
    for fact in report.facts:
        of_project.setdefault(str(report.attrs[str(fact["id"])].get("project")), []).append(fact)
    for project in sorted(of_project):
        lines += ["", f"## {_cell(project)}", "", "| 종류 | 날짜 | 신뢰도 | 줄 | 근거 | 내용 |", "|---|---|---|---|---|---|"]
        for kind, heading in HEADINGS.items():
            for fact in (f for f in of_project[project] if f.get("type") == kind):
                attrs = report.attrs[str(fact["id"])]
                place, version = _where(fact)
                lines.append(
                    f"| {heading} | {attrs.get('day')} | `{grade_badge(fact, report.badge)}` | `{fact['id']}` | `{_cell(place)}` (`{_cell(version)}`) "
                    f"| {_cell(fact.get('summary') or fact.get('label'))}{_stands(fact, attrs)} |")
    if report.changed:
        lines += ["", "## 적은 뒤에 줄이 바뀌거나 없어진 것", "", "아래 줄은 확인된 내용이 아닙니다. `log.py index`를 다시 실행하세요.", ""]
        lines += [f"- `{node}`" for node in report.changed]
    if without := report.days_without():
        lines += ["", f"{NO_RECORD}: {', '.join(without)}"]
    return "\n".join(lines) + "\n"


def problems_of(text: str, report: Reported) -> list[str]:
    """Why a text does not follow from the report: each line that says something names a line of the log, with its grade."""
    known = {str(f["id"]): f for f in report.facts}
    newer = {str((f.get("decision") or {}).get("replaced_by") or "") for f in report.facts}  # may be of a later day; it proves nothing here
    without = set(report.days_without())
    rows = text.splitlines()
    found = []
    for number, row in enumerate(rows, start=1):
        said = row.strip()
        head = said.startswith("|") and number < len(rows) and _RULE.match(rows[number].strip())  # the names of the columns
        if not said or said.startswith("#") or _RULE.match(said) or head:
            continue
        if _NOTHING.match(said):
            days = _DAY.findall(said)
            if wrong := [d for d in days if d not in without]:
                found.append(f"line {number}: {', '.join(wrong)} has records, or is not in this report")
            elif not days and (known or report.changed):
                found.append(f"line {number}: there are records; name the days without any")
            continue
        named = list(dict.fromkeys(_ID.findall(said)))
        if not named:
            found.append(f"line {number}: names no line of the log, such as log.2026-12-14.k3f9")
            continue
        cited = [i for i in named if i in known]
        if strange := [i for i in named if i not in known and not (cited and i in newer)]:
            why = "its line changed since it was indexed" if strange[0] in report.changed else "it is not in this report"
            found.append(f"line {number}: {strange[0]}: {why}")
            continue
        grades = {str(known[i].get("confidence")) for i in cited}
        if "heuristic" in grades and report.badge not in said:
            found.append(f"line {number}: rests on a line that nobody confirmed; write {report.badge} there")
        if grades == {"heuristic"} and _SURE.search(said):
            found.append(f"line {number}: gives a better grade than the log")
        if "confirmed:person" in said and not any(known[i].get("confirmed_by") == PERSON for i in cited):
            found.append(f"line {number}: says that a person confirmed it, and no person did")
    return found


def week_of(day: date) -> tuple[date, date]:
    """Monday to Sunday."""
    first = day - timedelta(days=day.weekday())
    return first, first + timedelta(days=6)
