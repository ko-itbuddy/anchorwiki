"""Stored groups as a reader sees them: beside the evidence and never as evidence, and only while they are current."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from gungye_wiki.domain.filters import FilterError
from gungye_wiki.domain.grouping import CLUSTER, NO_GROUPER, look, stored_rows
from gungye_wiki.domain.model import DriftStatus, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.source_date import day_of
from gungye_wiki.domain.told import NEXT_IN_JSON, cell, cell_code, in_text, option_in_text, to_copy, told_in_json
from gungye_wiki.domain.writer_rules import attrs_of

MOST_GROUPS, MOST_MEMBERS = 3, 5
OLD, MIXED, OTHER, NONE = "old", "mixed", "other", "none"
WHY = {
    OLD: ("the rows changed since they were calculated", "계산한 뒤에 내용이 바뀌었습니다"),
    MIXED: ("they are not the result of one run", "한 번에 계산한 결과가 아닙니다"),
    OTHER: ("kb.toml names another algorithm", "kb.toml에 다른 알고리즘이 적혀 있습니다"),
    NONE: ("no groups are stored, or kb.toml names no algorithm (grouper)", "저장된 묶음이 없거나 kb.toml에 알고리즘(grouper)이 없습니다"),
}
AGAIN = "uv run scripts/group.py"
# What became of the row that gives a group its key and its label.
_TITLE = {
    DriftStatus.GONE.value: ("the original of its title is gone", "제목이 된 항목의 원본이 없어짐"),
    DriftStatus.UNCHECKED.value: ("the original of its title could not be checked", "제목이 된 항목의 원본을 확인하지 못함"),
}
_TITLE_CHANGED = "the original of its title has changed", "제목이 된 항목의 원본이 바뀜"


@dataclass(frozen=True)
class StoredGroups:
    """What the KB holds, without the setting: the name in `kb.toml` may change while a view is kept."""

    name: str
    version: str
    at: str  # when they were calculated, "" = this KB stores no times
    state: str  # "" = current, OLD or MIXED
    titles: dict[str, tuple[str, str]] = field(default_factory=dict)  # id of the group -> its key and its label
    members: dict[str, list[str]] = field(default_factory=dict)  # id of the group -> ids of rows

    def to_meta(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_meta(cls, meta: Mapping[str, Any]) -> StoredGroups:
        return cls(**{**meta, "titles": {i: (key, label) for i, (key, label) in meta["titles"].items()}})

    def of(self, node_id: str) -> list[str]:
        return [i for i, held in self.members.items() if node_id in held]

    def named(self, asked: str) -> str:
        """The group that an id, a key or a label means; a label only when no other group has it."""
        if asked in self.titles:
            return asked
        for part in (0, 1):
            found = [i for i, title in self.titles.items() if title[part] == asked]
            if len(found) == 1:
                return found[0]
        return ""

    def head(self, group: str, outdated: Mapping[str, str] | None = None) -> dict[str, Any]:
        """`outdated`: row -> what became of its original. A key may be such a row, or a name that the algorithm made."""
        key, label = self.titles[group]
        return {
            **({"title_status": outdated[key]} if outdated is not None and outdated.get(key) else {}),
            "id": group, "key": key, "label": label, "grouper": self.name, "version": self.version, "calculated_at": self.at or None,
            "current": not self.state, "size": len(self.members[group])}


def stored_groups(all_rows: Rows, readable: Rows, pack: Pack, at: Mapping[str, str]) -> StoredGroups | None:
    """`readable`: the rows that an answer may show. `at`: row key -> when it last changed."""
    if not (stored := stored_rows(all_rows, pack)):
        return None
    name = min((str(attrs_of(r)["grouper"]) for t, r in stored.values() if t == "node"), default="")
    found = look(all_rows, pack, name)
    ids = {str(n["id"]) for n in readable.table("node")}
    titles = {str(r["id"]): (str(attrs_of(r)["key"]), str(r["label"])) for _, (_, r) in sorted(stored.items()) if r.get("type") == CLUSTER}
    members: dict[str, list[str]] = {i: [] for i in titles}
    for _, (table, row) in sorted(stored.items()):
        if table == "edge" and row["src"] in members and row["dst"] in ids:
            members[row["src"]].append(str(row["dst"]))
    return StoredGroups(name, found.version, at.get(found.made_from, ""), MIXED if found.broken else OLD if found.old else "", titles, members)


def left_out(groups: StoredGroups | None, named: str, include_stale: bool) -> str:
    """Why the groups are not shown; "" = they are. `named`: the algorithm in `kb.toml`."""
    if groups is None or named == NO_GROUPER:
        return NONE
    if groups.state == MIXED:
        return MIXED
    if groups.name != named:
        return OTHER
    return OLD if groups.state and not include_stale else ""


@dataclass(frozen=True)
class Beside:
    """What stands beside an answer."""

    groups: tuple[dict[str, Any], ...] = ()
    more: int = 0  # further groups that hold a row of the answer
    left_out: str = ""  # OLD, MIXED or OTHER, when a row of the answer is in a group that is not shown

    def to_dict(self) -> dict[str, Any]:
        return {
            **({"groups": [dict(g) for g in self.groups]} if self.groups else {}), **({"groups_more": self.more} if self.more else {}),
            **({"groups_left_out": self.left_out} if self.left_out else {})}


def beside(groups: StoredGroups | None, named: str, answer: Sequence[str], outdated: Mapping[str, str], include_stale: bool) -> Beside:
    """The groups that hold the most rows of `answer`. `outdated`: rows whose evidence no longer says so -> what became of it."""
    why = left_out(groups, named, include_stale)
    if groups is None or why == NONE:
        return Beside()
    there = dict.fromkeys(answer)
    of: dict[str, list[str]] = {}
    for group, members in groups.members.items():
        held = set(members)
        if both := [i for i in there if i in held]:
            of[group] = both
    if not of or why:
        return Beside(left_out=why if of else "")
    first = {i: n for n, i in enumerate(there)}
    order = sorted(of, key=lambda g: (-len(of[g]), first[of[g][0]], g))
    hidden: Mapping[str, str] = {} if include_stale else outdated
    shown = [
        {**groups.head(g, outdated), "of": of[g][:MOST_MEMBERS], "members": [m for m in groups.members[g] if m not in there and m not in hidden][:MOST_MEMBERS]}
        for g in order[:MOST_GROUPS]]
    return Beside(tuple(shown), len(order) - len(shown))


def usable(groups: StoredGroups | None, named: str, include_stale: bool) -> StoredGroups:
    """For a question about groups: they are there and shown, or the reason is an error."""
    if why := left_out(groups, named, include_stale):
        more = " or add --include-stale" if why == OLD else ""
        raise FilterError(f"the groups cannot be used: {WHY[why][0]}; calculate them with {AGAIN}{more}")
    assert groups is not None
    return groups


def rows_in(groups: StoredGroups | None, named: str, asked: str, include_stale: bool) -> tuple[str, frozenset[str]]:
    """(key, members) of the group that `--group` means."""
    there = usable(groups, named, include_stale)
    if not (group := there.named(asked)):
        some = ", ".join(in_text(repr(key)) for key, _ in list(there.titles.values())[:5])
        raise FilterError(f"there is no group {asked!r} (its key, its id, or a label that only one has); there are {len(there.titles)}, such as {some or 'none'}")
    return there.titles[group][0], frozenset(there.members[group])


@dataclass(frozen=True)
class GroupList:
    asked: str
    groups: tuple[dict[str, Any], ...]
    members: tuple[dict[str, Any], ...]  # one page
    total: int
    next: str = ""

    def to_dict(self) -> dict[str, Any]:
        return told_in_json({**asdict(self), "groups": list(self.groups), "members": list(self.members)})


def list_of(
    groups: StoredGroups | None, named: str, asked: str, nodes: Mapping[str, Mapping[str, Any]], status: Mapping[str, str], *,
    include_stale: bool, limit: int, after: str,
) -> GroupList:
    """All members of the groups that hold the row `asked`, or of the group `asked`."""
    there = usable(groups, named, include_stale)
    found = there.of(asked) if asked in nodes else [group] if (group := there.named(asked)) else None
    if found is None:
        raise FilterError(f"--group-of {asked!r}: there is no row and no group of that name")
    every = [(g, m) for g in found for m in there.members[g]]
    places = [f"{g}|{m}" for g, m in every]
    if after and after not in places:
        raise FilterError(f"--after {after!r}: this list does not hold that place; start again without --after")
    start = places.index(after) + 1 if after else 0
    page = every[start:start + limit]
    members = tuple(
        {"group": g, "id": m, "type": str(nodes[m]["type"]), "label": str(nodes[m]["label"]), "confidence": str(nodes[m]["confidence"]),
         "status": status.get(m, "")} for g, m in page)
    return GroupList(asked, tuple(there.head(g, status) for g in found), members, len(every), places[start + limit - 1] if start + limit < len(every) else "")


# ---- as text ----------------------------------------------------------------------------------------


def _title(one: Mapping[str, Any], korean: bool) -> str:
    day = day_of(one["calculated_at"] or "")
    when = (f", {day} 계산" if korean else f", calculated {day}") if day else ""
    old = "" if one["current"] else " **[오래됨]**" if korean else " [old]"
    if status := one.get("title_status"):
        words = _TITLE.get(status, _TITLE_CHANGED)[korean]
        old += f" **[{words}]**" if korean else f" [{words}]"
    said = f"{one['label']} [{one['key']}, {one['grouper']}@{one['version']}{when}]"  # as a whole: the key could be the name of a grade
    return f"{cell(said) if korean else in_text(said)}{old}"


def lines_beside(found: Beside, korean: bool) -> list[str]:
    if found.left_out:
        more = "" if found.left_out != OLD else " (`--include-stale`로 볼 수 있음)" if korean else " (--include-stale shows them)"
        return [f"저장된 묶음은 뺐습니다: {WHY[found.left_out][1]}. `{AGAIN}`로 다시 계산하세요{more}." if korean
                else f"stored groups are left out: {WHY[found.left_out][0]}; {AGAIN} calculates them again{more}"]
    lines = []
    for one in found.groups:
        with_it = ", ".join(f"`{cell_code(m)}`" if korean else in_text(m) for m in one["members"])
        text = f"{one['size']}개 중 이 답에 없는 것: {with_it}" if korean else f"{one['size']} member(s), not in this answer: {with_it}"
        if not with_it:
            text = f"{one['size']}개" if korean else f"{one['size']} member(s)"
        whole = (f"전체: {to_copy('--group-of', one['id'], 'JSON 답에 있는 이 묶음의 id 로')}" if korean
                 else f"all: {option_in_text('--group-of', one['id'], 'by the id of this group in the JSON answer')}")
        lines.append(f"{_title(one, korean)} {text} | {whole}")
    if found.more:
        lines.append(f"그 밖의 묶음 {found.more}개" if korean else f"{found.more} more group(s)")
    return lines


def list_text(found: GroupList) -> str:
    lines = [f"[groups] calculated groups, not evidence: {len(found.groups)} for {in_text(found.asked)}, {len(found.members)} of {found.total} member(s)"]
    shown = ""
    titles = {g["id"]: _title(g, False) for g in found.groups}
    for one in found.members:
        if one["group"] != shown:
            shown = one["group"]
            lines.append(f"{titles[shown]}: {next(g['size'] for g in found.groups if g['id'] == shown)} member(s)")
        lines.append(f"  - {in_text(one['id'])} ({in_text(one['type'])}): {in_text(one['label'])}" + (f" [{one['status']}]" if one["status"] else ""))
    if not found.groups:
        lines.append("no group holds this row")
    if found.next:
        lines.append(f"next page: {option_in_text('--after', found.next, NEXT_IN_JSON)}")
    return "\n".join(" ".join(line.splitlines()) for line in lines)


def list_table(found: GroupList) -> str:
    lines = ["## 계산된 묶음 (근거 아님)", "", f"- 물은 것: `{cell_code(found.asked)}`"]
    lines += [f"- {_title(g, True)}: {g['size']}개" for g in found.groups]
    if not found.groups:
        lines.append("- 이 항목이 들어 있는 묶음이 없습니다.")
    if found.members:
        keys = {g["id"]: g["key"] for g in found.groups}
        lines += ["", "| 묶음 | 항목 | 종류 | 이름 | 상태 |", "|---|---|---|---|---|"]
        lines += [f"| {cell(keys[m['group']])} | `{cell_code(m['id'])}` | {cell(m['type'])} | {cell(m['label'])} | {cell(m['status'] or '-')} |" for m in found.members]
    if found.next:
        lines += ["", f"다음 쪽: {to_copy('--after', found.next, 'JSON 답의 next 값 다음부터')}"]
    return "\n".join(lines)
