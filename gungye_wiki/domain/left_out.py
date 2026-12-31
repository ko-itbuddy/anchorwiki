"""What of a source in a git folder is not committed (or not pushed), and so is not read. Also a folder without git."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from gungye_wiki.domain.cache_policy import DEFAULT_CODE_ALLOW_EXTENSIONS

# Besides what the rules of a pack take, the endings of the files that are read of a source of code, the map with its frameworks
# included. One too many is one name too many in a warning; one too few says that nothing was left out.
CODE_ENDINGS = tuple(sorted(DEFAULT_CODE_ALLOW_EXTENSIONS | {
    ".cjs", ".cts", ".csproj", ".gql", ".gradle", ".graphql", ".html", ".json", ".kts", ".mjs", ".mts", ".prisma", ".properties",
    ".toml", ".vue", ".xml", ".yaml", ".yml"}))
NAMED = 5
NOT_TRACKED = "추적 안 함"
NOT_TRACKED_WHY = f"{NOT_TRACKED}: git 폴더가 아니어서 변경과 삭제를 따라가지 않습니다"
_REASONS = (("changed", "고치고 커밋 안 한 내용은 빠졌습니다"), ("new", "아직 커밋 안 한 파일은 빠졌습니다"),
            ("unpushed", "push 안 한 내용은 빠졌습니다"))
_IN_SHORT = (("커밋 안 된", ("changed", "new")), ("커밋했지만 push 안 한", ("unpushed",)))  # the next step differs


@dataclass(frozen=True)
class LeftOut:
    changed: tuple[str, ...] = ()
    new: tuple[str, ...] = ()
    unpushed: tuple[str, ...] = ()
    ignored: int = 0  # files and folders that .gitignore names; they are only counted

    def names(self) -> tuple[str, ...]:
        return tuple(sorted({*self.changed, *self.new, *self.unpushed}))


def only_read(left: Mapping[str, LeftOut], takes: Mapping[str, Callable[[str], bool]]) -> dict[str, LeftOut]:
    """`left` without the files that their source would not read either; a source that `takes` does not name keeps them all."""
    out = {}
    for source, found in left.items():
        if take := takes.get(source):
            changed, new, unpushed = (tuple(filter(take, names)) for names in (found.changed, found.new, found.unpushed))
            found = replace(found, changed=changed, new=new, unpushed=unpushed)
        if found != LeftOut():
            out[source] = found
    return out


def _listed(names: tuple[str, ...]) -> str:
    more = f" 외 {len(names) - NAMED}개" if len(names) > NAMED else ""
    return ", ".join(names[:NAMED]) + more


def in_short(left: Mapping[str, LeftOut]) -> list[str]:
    """For an answer: the count and the first names over all sources, what is to commit apart from what is to push."""
    several = sum(bool(found.names()) for found in left.values()) > 1
    lines = []
    for said, reasons in _IN_SHORT:
        names = tuple(f"{source}/{name}" if several else name for source, found in sorted(left.items())
                      for name in sorted({name for reason in reasons for name in getattr(found, reason)}))
        if names:
            lines.append(f"{said} 파일 {len(names)}개는 빠졌습니다: {_listed(names)}")
    return lines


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
