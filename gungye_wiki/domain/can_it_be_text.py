"""The answer to "can this column come to be empty?" as a person reads it: the verdict, what proves it or what is missing, what to do.

Gungye Wiki prints the query and the steps. It never runs one of them against a database."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from gungye_wiki.domain.can_it_be import (
    CAN, NO_WAY_FOUND, DEFINITION_READ, LINE_SHOWN, NO_OPEN_PLACE, NOT_NAMED, SOURCES_READ, UNKNOWN, WRITERS_KEEP_OUT, WRITERS_KNOWN, Verdict,
)
from gungye_wiki.domain.reach_text import Badge
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.told import cell_code, in_text, told
from gungye_wiki.domain.value_steps import VALUE_TYPES
from gungye_wiki.domain.value_steps_text import WORDS, lines_of_value
from gungye_wiki.domain.value_use import PASSED_ON

_SAID = {
    NO_WAY_FOUND: ("비는 경우를 찾지 못함", "no way found"), CAN: ("생길 수 있음", "can come to be"), UNKNOWN: ("모름", "unknown"),
}
VALUE_PREFIXES = tuple(f"{kind}." for kind in VALUE_TYPES)
_NAMED = 5  # places of a missing condition that are written out; the others are a number
_LINE = {**WORDS, NOT_NAMED: ("이 열을 적지 않음", "does not name the column")}
_ONLY_IF = ("조건: 이 줄이 실제로 실행되고, 그 문장의 다른 조건(WHERE, JOIN, LIMIT)이 그런 행을 통과시킬 때입니다",
            "only if this line really runs, and the other conditions of its statement (WHERE, JOIN, LIMIT) let such a row through")
_NO_PROOF = ("증명은 아닙니다: 이름을 조립한 SQL, 테이블 이름을 따로 적지 않은 ORM 모델, 읽지 않은 프로그램이 이 값을 비울 수 있습니다. 확실히 알려면 아래 조회를 실행하세요",
             "this is no proof: SQL whose names are put together, an ORM model that does not name its table, or a program that was not read may empty it. "
             "To be sure, run the query below")
_HOLDS = {CAN: _ONLY_IF, NO_WAY_FOUND: _NO_PROOF}  # printed right below the verdict
_MISSING = {  # what is missing, and what a person can do next; `{}`: a command
    SOURCES_READ: (("끝까지 읽지 못한 저장소나 묻지 않은 위키가 있습니다", "a repository was not read to the end, or a linked wiki was not asked"),
                   ("저장소면 다시 읽힌 뒤 같은 질문을 하세요: {}. 다른 위키면 그 위키에 따로 물으세요",
                    "for a repository, read it again and ask once more: {}. Another wiki has to be asked by itself"), "read"),
    NO_OPEN_PLACE: (("이 테이블에 쓸지도 모르는데 도구가 읽지 못했거나 어느 테이블인지 정하지 못한 곳이 있습니다",
                      "there are places that may write or change this table, and no tool could read them or tell which table they mean"),
                    ("그 줄을 열어 이 테이블에 무엇을 하는지 보세요. 테이블이 정해지지 않은 곳은 이 명령으로 채웁니다: {}",
                     "open these lines and see what they do to this table. Where only the table is not known, fill it in with: {}"), "close"),
    WRITERS_KNOWN: (("이 테이블에 쓰면서 이 값을 어떻게 하는지 정하지 못한 곳이 있습니다", "there are places that write this table, and no tool could tell what they do with this value"),
                    ("그 줄을 사람이 읽어 빈 값이 들어갈 수 있는지 보세요. SQL 문장이 그대로 적힌 곳만 도구가 정합니다",
                     "read these lines yourself and see whether an empty value can get in. The tool decides only where the SQL text stands in the code"), ""),
    WRITERS_KEEP_OUT: (("빈 값을 막지 않는 줄이 있는데, 빈 값이 거기까지 오는지는 증명하지 못했습니다", "a line does not keep the empty value out, and it is not proved that one gets there"),
                       ("그 줄에 값을 주는 쪽을 따라가 빈 값을 막는지 보세요", "go to what gives this line its value and see whether it keeps an empty one out"), ""),
    DEFINITION_READ: (("테이블 정의를 끝까지 읽지 못했거나, 트리거·외래 키처럼 값을 바꿀 수 있는 것이 있습니다",
                       "the definition of the table was not read to the end, or something in it may change the value, such as a trigger or a foreign key"),
                      ("적힌 줄이 있으면 그 줄을 확인하세요. 없으면 정의 파일을 읽는 도구와 함께 다시 물으세요: {}",
                       "look at the lines that are named. When there is none, ask again together with the reader of definition files: {}"), "judge"),
    LINE_SHOWN: (("빈 값을 막는 줄을 보여 줄 수 없습니다", "no line can be shown that keeps the empty value out"),
                 ("이 테이블에 쓰는 코드가 등록되지 않은 저장소에 있는지 확인하세요", "see whether the code that writes this table is in a repository that is not registered"), ""),
}


def verdict_as_dict(found: Verdict, query: str, begins: Sequence[Mapping[str, Any]], again: Sequence[Mapping[str, Any]], commands: Mapping[str, str]) -> dict[str, Any]:
    """`begins`: where the value first comes in, a value or a function that gets it from the code. `again`: who calculates what from it, in the
    order of the value. `commands`: read, close, judge -> what a person can run as it is printed."""
    return dict(mask_tree({
        "said": found.said, "state": "NULL",
        "lines": [{"place": line.where, "if_empty": line.if_empty, "id": line.id} for line in found.lines],
        "missing": [{"condition": one.condition, "names": list(one.names), "command": commands.get(_MISSING[one.condition][2], "")} for one in found.missing],
        "comes_in": [{"id": one.id, "place": one.where, "accepts": one.accepts} for one in found.comes_in],
        "begins": [dict(one) for one in begins], "run_again": [dict(one) for one in again],
        "commits": dict(found.commits), "check_query": query, **({"only_if": _ONLY_IF[1]} if found.said == CAN else {}), **({"no_proof": _NO_PROOF[1]} if found.said == NO_WAY_FOUND else {}),
    }))


def _what_it_does(line: Mapping[str, Any], korean: bool) -> str:
    if line["if_empty"] == PASSED_ON and str(line["id"]).startswith(VALUE_PREFIXES):  # a definition: nothing goes on from there
        return "빈 값을 받음" if korean else "takes an empty value"
    return f"{'비면' if korean else 'if empty'}: {_LINE[line['if_empty']][0 if korean else 1]}"


def _verdict_lines(one: Mapping[str, Any], korean: bool) -> list[str]:
    at, code = 0 if korean else 1, _code(korean)
    verdict, begin = one["can_be"], "  - " if korean else "    "
    said, name = _SAID[verdict["said"]][at], code(one["id"])
    lines = [f"- **{said}**: {name} 이 비어 있는(NULL) 상태" if korean else f"  {said}: the state in which {name} is empty (NULL)"]
    for nth, line in enumerate(verdict["lines"], 1):
        lines.append(f"{begin}{nth}. {code(line['place'])} {code(line['id'])} — {_what_it_does(line, korean)}")
    if note := _HOLDS.get(verdict["said"]):
        lines.append(f"{begin}{note[at]}")
    if missing := verdict["missing"]:
        first, (what, then, _) = missing[0], _MISSING[missing[0]["condition"]]
        places = ", ".join(map(code, first["names"][:_NAMED])) or ("이름을 댈 수 없음" if korean else "none can be named")
        more = len(first["names"]) - _NAMED
        rest = (f" 외 {more}곳" if korean else f" and {more} more") if more > 0 else ""
        lines.append(f"{begin}{'먼저 빠진 것' if korean else 'the first thing that is missing'}: {what[at]}: {places}{rest}")
        lines.append(f"{begin}{'다음에 할 일' if korean else 'what to do next'}: {then[at].format(_to_run(first['command'], korean))}")
        if len(missing) > 1:
            lines.append(f"{begin}{'그 밖에 빠진 것' if korean else 'also missing'}: {'; '.join(_MISSING[m['condition']][0][at] for m in missing[1:])}")
    commits = ", ".join(f"{code(name)} {code(commit[:12])}" for name, commit in verdict.get("commits", {}).items()) or ("없음" if korean else "none")
    lines.append(f"- 이 커밋의 코드만 보고 한 판정입니다: {commits}. 예전에 들어간 행, 손으로 고친 값, 시험 코드, 등록하지 않은 저장소는 들어 있지 않습니다" if korean
                 else f"  as the code of these commits is: {commits}. Older rows, changes by hand and test code are not covered, nor are repositories that are not registered")
    return lines


def _to_do(one: Mapping[str, Any], korean: bool) -> list[str]:
    """What a person does about such rows. The order matters: what is calculated from the value is made again after it is right."""
    verdict, code = one["can_be"], _code(korean)
    begin = "  - " if korean else "    "
    begins = [code(b["id"]) + (f" ({code(b['place'])})" if b["place"] else "") if b["is_value"] else
              (f"{code(b['id'])} 를 부르는 쪽 ({code(b['place'])})" if korean else f"whoever calls {code(b['id'])} ({code(b['place'])})") for b in verdict["begins"]]
    lines = ["- 그런 행이 이미 있으면 사람이 할 일입니다. Gungye Wiki 는 데이터베이스에 접속하지 않습니다:" if korean
             else "  when there are such rows already, this is for a person to do; Gungye Wiki connects to no database:"]
    query = _to_run(verdict["check_query"], korean)
    lines.append(f"{begin}그런 행이 몇 개인지 봅니다. 읽기만 하는 조회입니다: {query}" if korean else f"{begin}see how many there are, this query only reads: {query}")
    where = ", ".join(begins) or ("위키에 적혀 있지 않습니다" if korean else "the wiki does not record it")
    lines.append(f"{begin}{'값이 처음 들어오는 곳에서 고칩니다' if korean else 'change the value where it first comes in'}: {where}")
    if made := verdict["run_again"]:
        again = []
        for by in dict.fromkeys(m["by"] for m in made):
            clocks = next(m["started_by"] for m in made if m["by"] == by)
            again.append(code(by) + (f" ({'예약' if korean else 'schedule'} {', '.join(map(code, clocks))})" if clocks else ""))
        lines.append(f"{begin}{'그다음 이 값을 계산하는 것을 차례로 다시 돌립니다' if korean else 'then run again what calculates from it, in this order'}: {', '.join(again)}")
        stored = ", ".join(dict.fromkeys(code(m["gives"]) for m in made))
        lines.append(f"{begin}{'계산해서 저장한 값이라 손으로 고치지 않습니다' if korean else 'do not change these by hand, they are calculated'}: {stored}")
    else:
        lines.append(f"{begin}{'이 값으로 계산해 저장한 것은 위키에 적혀 있지 않습니다' if korean else 'the wiki records nothing that is calculated from it and stored'}")
    return lines


def _to_run(text: str, korean: bool) -> str:
    """A command or a query, every sign of it as it has to be typed."""
    text = " ".join(told(text).splitlines())
    fence = "``" if "`" in text else "`"
    pad = " " if fence == "``" else ""
    return f"{fence}{pad}{text}{pad}{fence}" if korean else text


def _code(korean: bool) -> Any:
    return (lambda text: f"`{cell_code(text)}`") if korean else in_text


def lines_of_asked(values: Sequence[Mapping[str, Any]], badge: Badge, *, korean: bool) -> list[str]:
    """In Markdown (Korean) or for a terminal (English). `values`: as application/ask_value_uc.py makes them."""
    out: list[str] = []
    for one in values:
        lines = []
        if not one["followed"]:
            name = _code(korean)(one["id"])
            if "can_be" in one:
                lines.append(f"- **모름**: {name} 이 비어 있는(NULL) 상태" if korean else f"  unknown: the state in which {name} is empty (NULL)")
            lines.append(f"- {name} 의 값은 아직 따라가지 않습니다. 그래서 비면 어떻게 되는지 위키에 없습니다" if korean
                         else f"  the value of {name} is not followed yet, so the wiki does not know what becomes of it when it is empty")
            lines.append(f"- 이 명령을 한 번 실행한 뒤 같은 질문을 하세요: {_to_run(one['to_follow'], True)}" if korean
                         else f"  run this once, then ask the same again: {_to_run(one['to_follow'], False)}")
        else:
            if "can_be" in one:
                lines += _verdict_lines(one, korean)
            lines += lines_of_value(one, badge, korean=korean)
            if "to_follow" in one:
                lines.append(f"- 따라가지 않는 열까지 이어서 보려면 이 명령을 한 번 실행하세요: {_to_run(one['to_follow'], True)}" if korean
                             else f"  to see on beyond a column that is not followed, run this once: {_to_run(one['to_follow'], False)}")
            if one.get("can_be", {}).get("check_query"):
                lines += _to_do(one, korean)
        out += [" ".join(line.splitlines()) for line in lines]
    return out


def steps_in(values: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The steps that these answers state, each with its grade."""
    return [step for one in values for step in one.get("steps", ())]


__all__ = ["lines_of_asked", "steps_in", "verdict_as_dict"]
