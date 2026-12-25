"""An answer that stays below a number of bytes, for a tool that cuts or replaces a longer output.

It takes the best rows with their excerpts as they stand in the whole answer, as many as fit, and names the lines of the
file that holds the whole one. Bytes are counted, as such tools do: a Korean sign has three.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

LEAST = 3000  # below that hardly a row has room beside the head
HEAD_SHARE, HEAD_LINE = 0.4, 700  # of the limit for all of the head, and bytes of one line of it
_CELL = re.compile(r"(?<!\\) \| ")
_EXCERPT = re.compile(r"- \*\*`(.+?)`\*\*")
_WEAK = re.compile(r" \*\*\[weak: [^\[\]]*\]\*\*")
_HELD = re.compile(r" \[맞는 낱말: [^\[\]]*\]")
BRIEF_SHARE = 0.8  # of the room, for the rows that get one line only: a row that is not seen costs more than an excerpt
VALUES_SHARE = 0.8  # of the room, for what becomes of an empty value: the rows beside it only hold the same words
PLACE_LINES = 60  # the most lines of one place that --place prints
_LINES = re.compile(r"[^#`]+:(\d+)(?:-(\d+))?")
_NOTHING = ("- 연결된 관계 경로 없음", "- 발췌 본문 없음")


def _size(lines: list[str]) -> int:
    return sum(len(line.encode("utf-8", "surrogateescape")) + 1 for line in lines)


def _sections(lines: list[str]) -> list[tuple[str, int, int]]:
    """The number of each section with its first and last line, counted from 1; one that says that it holds nothing is left out."""
    starts = [n for n, line in enumerate(lines) if line.startswith("## ")] + [len(lines)]
    found = []
    for begin, end in zip(starts, starts[1:], strict=False):
        while end > begin and not lines[end - 1]:
            end -= 1
        if end > begin + 1 and not lines[begin + 1].startswith(_NOTHING):
            found.append((lines[begin].split()[1].rstrip("."), begin + 1, end))
    return found


def _excerpts(lines: list[str]) -> tuple[dict[str, list[str]], dict[str, int]]:
    """The quoted lines of each place, and the line of the file at which its excerpt begins, counted from 1."""
    found: dict[str, list[str]] = {}
    begins: dict[str, int] = {}
    at: list[str] | None = None
    for number, line in enumerate(lines, 1):
        if m := _EXCERPT.match(line):
            at = None if m[1] in found else found.setdefault(m[1], [])
            begins.setdefault(m[1], number)
        elif at is not None and line.startswith("  "):
            at.append(line)
        else:
            at = None
    return found, begins


def _shortened(line: str) -> str:
    short = line.encode("utf-8", "surrogateescape")[:HEAD_LINE].decode("utf-8", "ignore")
    return line if short == line else f"{short}…"


def _head(lines: list[str], room: float) -> list[str]:
    """What must be known before the rows. The line that sends to the originals comes first, because the next step hangs on it."""
    kept: list[str] = []
    cut = False
    for line in sorted(lines, key=lambda line: (not line.startswith(("# ", ">")), "look in the originals" not in line)):
        short = _shortened(line)
        if _size([*kept, short]) > room:
            cut = True
            continue
        cut |= short != line
        kept.append(short)
    return [*kept, "- 여기 줄인 것은 1 에 모두 있습니다 (cut here, whole in 1)"] if cut else kept


def _cells(row: str) -> list[str]:
    return _CELL.split(row.removeprefix("| ").removesuffix(" |"))


def _line(row: str) -> str:
    return "- " + " · ".join(cell for cell in _cells(row) if cell != "-")


def _more(left: int) -> str:
    return f"{left}행이 더 있습니다 ({left} more row(s) in 5a)."


def _told_briefly(quoted: int, bare: int) -> list[str]:
    """What stands above the rows of one line, and how to come to the text of each."""
    said = [f"그다음 {quoted + bare}행 (the next {quoted + bare} row(s), one line each)"]
    if quoted:
        said.append("[34, 8]: 파일에서 발췌를 읽을 offset, limit (its excerpt in the file)")
    if bare:
        said.append("[place]: 발췌 없음, 글은 (no excerpt, for its text) `--place 'PLACE'`")
    return said


def _brief(row: str, at: Mapping[str, str]) -> str:
    """Badge, id, place, version, what it says and whether it is weak; which words it holds and the source stand in the file."""
    cells = _cells(row)
    if len(cells) != 7:
        return _line(row)
    badge, name, source, place, _, version, text = cells
    pin = version.split(" · ")[0].strip("`")
    version = " ".join([pin.split(" ")[0], *([pin[pin.index("["):]] if "[" in pin else [])])  # a mark that it is not the current state stays
    text = _HELD.sub("", _WEAK.sub(" **[weak]**", text))
    known = place.strip("`")
    where = at.get(known, "")
    if not where and (m := _LINES.fullmatch(known)) and int(m[2] or m[1]) - int(m[1]) < PLACE_LINES:
        place, where = f"`{source.strip('`')}:{known}`", " [place]"
    return f"- {badge} {name.split(' (')[0]} {place}{f' `{version}`' if version != '-' else ''}: {text}{where}"


def _cut(block: list[str], room: int) -> list[str]:
    """The block with as many of its quoted lines as fit; it says when some are left out."""
    if _size(block) <= room:
        return block
    kept = list(block)
    while len(kept) > 1 and _size(kept) + 100 > room:
        kept.pop()
    return [*kept, "  (발췌를 줄였습니다. 나머지는 4 에 있습니다, cut: the rest stands in 4)"]


def _of_breaks(lines: list[str], room: int) -> list[str]:
    """What may break: how far it was looked and the numbers of each thing always, of the ends as many as fit beside them."""
    if _size([*lines, ""]) <= room:
        return lines
    kept = [_shortened(line) for line in lines if not line.startswith("  - ") and not line.endswith("개**")]  # without the names of the repositories
    ends = [line for line in lines if line.startswith("  - ")]
    note = "깨질 수 있는 곳 {}개 가운데 {}개만 여기 있습니다. 나머지는 1b 를 읽으세요 (the rest stands in 1b)."
    fitting = 0
    while fitting < len(ends) and _size([*kept, *ends[:fitting + 1], note, ""]) <= room / 2:
        fitting += 1
    return [*kept, *ends[:fitting], note.format(len(ends), fitting)]


def _of_values(lines: list[str], room: int) -> list[str]:
    """What becomes of an empty value, from its first line on: the verdict, how far it was looked, then as many steps as fit."""
    kept: list[str] = []
    note = "이 절의 {}줄 가운데 {}줄만 여기 있습니다. 나머지는 1c 를 읽으세요 (the rest stands in 1c)."
    for line in lines:
        if _size([*kept, line, note, ""]) > room:
            return [*kept, note.format(len(lines), len(kept))]
        kept.append(line)
    return kept


def fit(whole: str, path: str, most: int) -> str:
    """`whole` when it is short enough, otherwise its best rows and where the rest stands in the file at `path`."""
    if len(whole.encode("utf-8", "surrogateescape")) <= most:
        return whole
    lines = whole.rstrip("\n").split("\n")
    sections = _sections(lines)
    part = {name: lines[begin - 1:end] for name, begin, end in sections}
    first = next((begin for _, begin, _ in sections), 1)
    head = [line for line in lines[:first - 1] if line]
    head += [line for line in part.get("1", [])[1:] if not line.startswith(("- KB:", "- 동기화:", "- 조회 건수:"))]
    places = " · ".join(f"{name}: offset {begin} limit {end - begin + 1}" for name, begin, end in sections)
    rest = [f"전체 답은 {len(lines)}줄입니다 (the whole answer): `{path}`", f"더 필요한 절만 그 줄로 읽으세요 (read only these lines): {places}"]
    out = [*_head(head, most * HEAD_SHARE), ""]
    room = most - _size(out) - _size(["", "", "", *_told_briefly(999, 999), _more(999), *rest])
    if values := part.get("1c"):
        kept = _of_values(values, int(room * VALUES_SHARE))
        out += [*kept, ""]
        room -= _size([*kept, ""])
    if breaks := part.get("1b"):
        kept = _of_breaks(breaks, room)
        out += [*kept, ""]
        room -= _size([*kept, ""])
    if related := part.get("1a"):
        if _size([*related, ""]) <= room:
            out += [*related, ""]
            room -= _size([*related, ""])
        else:
            out.append(f"물은 이름의 관계 {sum(line.lstrip().startswith('- ') for line in related)}줄은 여기 다 들어가지 않습니다. 빠짐없이 읽으려면 1a 를 읽으세요 (too long for here, read 1a).")
            room -= _size(out[-1:])
    rows = [line for name in ("2", "5a") for line in part.get(name, []) if line.startswith("| `")]
    same = [line for line in part.get("2", []) if line.startswith("모든 행 · ")]
    if len(rows) > 2 and len(marks := {"".join(_WEAK.findall(row)) for row in rows}) == 1 and (mark := marks.pop()):
        rows = [row.replace(mark, "") for row in rows]
        same.append(f"모든 행 · {mark.strip()}")
    room -= _size(same)
    quotes, begins = _excerpts(lines)
    at = {place: f" [{begins[place]}, {1 + len(quote)}]" for place, quote in quotes.items()}
    blocks = []
    for row in rows:
        blocks.append([_line(row)])
        for place in [p for p in quotes if f"| `{p}` |" in row]:
            blocks[-1] += quotes.pop(place)
    if blocks:
        blocks[0] = _cut(blocks[0], room)
    briefs = [[_brief(row, at)] for row in rows]
    listed = len(rows)
    while listed > 1 and _size([line for brief in briefs[1:listed] for line in brief]) > room * BRIEF_SHARE:
        listed -= 1
    count = 0
    while count < len(rows) and _size([line for block in (*blocks[:count + 1], *briefs[count + 1:listed]) for line in block]) <= room:
        count += 1
    out += [*same, *(line for block in blocks[:count] for line in block)]
    if count < listed:
        behind = [line for brief in briefs[count:listed] for line in brief]
        bare = sum(line.endswith(" [place]") for line in behind)
        out += ["", *_told_briefly(len(behind) - bare, bare), *behind]
    out.append("")
    if (more := len(rows) - max(count, listed)) > 0:
        out.append(_more(more))
    return "\n".join([*out, *rest]) + "\n"
