"""What of a source in a git folder is not committed (or not pushed), and so is not read. Also a folder without git."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

NAMED = 5
NOT_TRACKED = "추적 안 함"
NOT_TRACKED_WHY = f"{NOT_TRACKED}: git 폴더가 아니어서 변경과 삭제를 따라가지 않습니다"
_REASONS = (("changed", "고치고 커밋 안 한 내용은 빠졌습니다"), ("new", "아직 커밋 안 한 파일은 빠졌습니다"),
            ("unpushed", "push 안 한 내용은 빠졌습니다"))


@dataclass(frozen=True)
class LeftOut:
    changed: tuple[str, ...] = ()
    new: tuple[str, ...] = ()
    unpushed: tuple[str, ...] = ()
    ignored: int = 0  # files and folders that .gitignore names; they are only counted

    def names(self) -> tuple[str, ...]:
        return tuple(sorted({*self.changed, *self.new, *self.unpushed}))


def _listed(names: tuple[str, ...]) -> str:
    more = f" 외 {len(names) - NAMED}개" if len(names) > NAMED else ""
    return ", ".join(names[:NAMED]) + more


def in_one_line(left: Mapping[str, LeftOut]) -> str:
    """For an answer: the count and the first names over all sources, "" when nothing with a name is left out."""
    held = {source: found.names() for source, found in sorted(left.items()) if found.names()}
    names = tuple(n if len(held) == 1 else f"{source}/{n}" for source, found in held.items() for n in found)
    if not names:
        return ""
    pushed = "·push" if any(found.unpushed for found in left.values()) else ""
    return f"커밋{pushed} 안 된 파일 {len(names)}개는 빠졌습니다: {_listed(names)}"


def by_reason(left: Mapping[str, LeftOut]) -> list[str]:
    """For update and add_source: one line for each source and reason, then what to do."""
    lines: list[str] = []
    named = pushed = False
    for source, found in sorted(left.items()):
        for reason, said in _REASONS:
            if names := getattr(found, reason):
                lines.append(f"source {source!r}: {said}, {len(names)}개: {_listed(names)}")
                named, pushed = True, pushed or reason == "unpushed"
        if found.ignored:
            lines.append(f"source {source!r}: .gitignore 에 적힌 {found.ignored}개는 읽지 않았습니다")
    if named:
        lines.append(f"커밋{'하고 push' if pushed else ''}한 뒤 update 를 다시 돌리면 읽습니다")
    return lines
