"""Why an original could not be looked at, and which texts of originals are not on this computer. Nobody knows then what they say now."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.told import cell_code, in_text, one_line, plain

FOLDER_AWAY = "its folder is not on this computer"
FOLDER_CLOSED = "this computer does not allow opening its folder; check the permissions of the folder"
FOLDER_EMPTY = "its folder is empty now, as when a disk is not connected"
NOT_REACHED = "its remote could not be reached"
NO_TEXT = "its text is not on this computer"
NOT_UTF8 = "it is not saved as UTF-8; save it as UTF-8"
_KOREAN = {NOT_REACHED: "소스의 원격 저장소에 닿지 못함", FOLDER_EMPTY: "소스의 폴더가 지금 비어 있음. 디스크가 빠졌을 때 이렇게 됨", FOLDER_AWAY: "소스의 폴더가 이 컴퓨터에 없음", FOLDER_CLOSED: "이 컴퓨터에서 소스의 폴더를 열 권한이 없음. 폴더의 권한을 확인하세요"}
SOURCES_SHOWN = 5  # in a sentence; JSON names each


def why_unreadable(error: Exception) -> str:
    """Why the text of one file cannot be had, in words that say what to do."""
    if isinstance(error, UnicodeDecodeError):
        return NOT_UTF8
    if isinstance(error, PermissionError):
        return "this computer does not allow opening it; check the permissions of the file"
    return str(error)


def reason_in_korean(reason: str) -> str:
    """`<source>: <reason>` in Korean; a reason that git or the system gives stays as it is."""
    for said, korean in _KOREAN.items():
        if reason.endswith(said):
            return reason.removesuffix(said) + korean
    return reason


@dataclass(frozen=True)
class WithoutText:
    """The passages of one source whose text is not on this computer."""

    source: str
    passages: int
    reason: str = ""  # "" while nobody has looked for them


@dataclass(frozen=True)
class MissingTexts:
    """What nothing can search here. False when every text is here: then nothing is said of it."""

    of: tuple[WithoutText, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.of)

    @property
    def passages(self) -> int:
        return sum(one.passages for one in self.of)

    def what(self) -> str:
        parts = [f"{in_text(one_line(one.source))} {one.passages}{f' ({in_text(one_line(one.reason))})' if one.reason else ''}" for one in self.of[:SOURCES_SHOWN]]
        parts += [f"{more} more source(s)" for more in [len(self.of) - SOURCES_SHOWN] if more > 0]
        return f"{self.passages} passage(s) have no text on this computer, so nothing here searches or checks what they say: {', '.join(parts)}"

    def sentence(self, kb: str) -> str:
        """`kb`: what stands behind `--kb`."""
        return f"answers may miss something: {self.what()}. Read the originals again{in_powershell(kb)}: uv run scripts/ingest.py --kb {quoted(kb)}"

    def in_korean(self, kb: str) -> str:
        """For Markdown, with the English in short."""
        parts = [f"`{cell_code(one.source)}` {one.passages}개{f' ({plain(one_line(reason_in_korean(one.reason)))})' if one.reason else ''}" for one in self.of[:SOURCES_SHOWN]]
        parts += [f"그 밖의 소스 {more}개" for more in [len(self.of) - SOURCES_SHOWN] if more > 0]
        again = "`uv run scripts/ingest.py`" if "`" in kb or not kb.isprintable() else f"`uv run scripts/ingest.py --kb {quoted(kb)}`{in_powershell(kb)}"
        return (f"**빠진 것이 있을 수 있습니다: 이 컴퓨터에 원문이 없는 구절 {self.passages}개는 찾지 못했습니다 "
                f"({self.passages} passages have no text here and were not searched).** {', '.join(parts)}. 원본 다시 읽기: {again}")

    def to_dict(self) -> Mapping[str, Any]:
        return {"passages": self.passages, "sources": [{"source": one.source, "passages": one.passages, **({"reason": one.reason} if one.reason else {})} for one in self.of],
                "command": "uv run scripts/ingest.py --kb <kb>"}
