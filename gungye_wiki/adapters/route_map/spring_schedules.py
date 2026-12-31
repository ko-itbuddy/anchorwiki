"""Functions that Spring starts by the clock (`@Scheduled`), and when."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import takewhile

from gungye_wiki.adapters.route_map.java_code import JavaCode
from gungye_wiki.adapters.route_map.spring_routes import _annotation_nodes, _arguments
from gungye_wiki.adapters.route_map.syntax import Node, lines, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.route_map import Use

READS = {"java": ("org.springframework.scheduling.annotation",)}  # the libraries it reads, as adapters/libraries/known.toml names them

RUNS_AT, SCHEDULE = "runs_at", "schedule"
UNKNOWN = "미확인"
_PACKAGE = "org.springframework.scheduling.annotation."
_SCHEDULED, _SEVERAL = _PACKAGE + "Scheduled", _PACKAGE + "Schedules"
_TIMES = ("cron", "fixedRate", "fixedRateString", "fixedDelay", "fixedDelayString")
_MORE = ("initialDelay", "initialDelayString", "timeUnit", "zone")


def _marks(java: JavaCode, file: str, method: Node) -> Iterator[Node]:
    for mark in _annotation_nodes(method):
        kind = java.full(file, text(child(mark, "name")), (_SCHEDULED, _SEVERAL))
        if kind == _SCHEDULED:
            yield mark
        elif kind == _SEVERAL:
            for _, values in _arguments(mark):
                yield from (v for v in values if v.type == "annotation")


def _is_number(value: Node) -> bool:
    """`5_000L`, `60 * 1000`"""
    if value.type == "binary_expression":
        return text(child(value, "operator")) == "*" and _is_number(child(value, "left")) and _is_number(child(value, "right"))
    return value.type in ("decimal_integer_literal", "octal_integer_literal")


def _said(java: JavaCode, file: str, key: str, value: Node) -> tuple[str, list[str]]:
    """(the value, settings it needs); a value that is not written in the code is unknown."""
    written = text(value)
    if key == "timeUnit":
        return written.rsplit(".", 1)[-1], []
    if _is_number(value):
        return written, []
    found = java.literal(file, value)
    if found is None or "#{" in found:
        return UNKNOWN, []
    names = [name for part in found.split("${")[1:] if (name := "".join(takewhile(lambda c: c not in "${}:", part)))]
    return (UNKNOWN if names else found), names


def schedules(repo: str, java: JavaCode) -> list[Use]:
    uses = []
    for file, root in java.roots.items():
        for method in walk(root):
            if method.type != "method_declaration":
                continue
            for mark in _marks(java, file, method):
                said = {k: _said(java, file, k, v[0]) for k, v in _arguments(mark) if k in (*_TIMES, *_MORE) and v}
                if not any(k in said for k in _TIMES) or said.get("cron", ("", []))[0] == "-":  # "-" switches it off
                    continue
                when = " ".join(f"{k}={said[k][0]}" for k in (*_TIMES, *_MORE) if k in said)
                settings = ", ".join(dict.fromkeys(name for _, names in said.values() for name in names))
                around = java.spot(repo, file, method)
                first, last = lines(mark)
                uses.append(Use(
                    RUNS_AT, repo, file, first, last, around.function, around.function_lines, SCHEDULE, repo,
                    f"{around.function} {when}" + (f" ({settings})" if settings else ""),
                    {"when": when, **({"setting": settings} if settings else {})}))
    return uses
