"""Why an original could not be looked at, and which texts of originals are not on this computer. Nobody knows then what they say now."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from gungye_wiki.domain.code_files import CODE_ENDINGS
from gungye_wiki.domain.key_files import named, named_beside_code
from gungye_wiki.domain.may_hold_value import why_held
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.told import cell_code, in_text, one_line, plain, to_copy

_Content = TypeVar("_Content", str, bytes)

FOLDER_AWAY = "its folder is not on this computer"
FOLDER_CLOSED = "this computer does not allow opening its folder; check the permissions of the folder"
NAME_OF_ANOTHER_PLACE = "its name is also the name of a place outside the source, such as a drive of Windows; give the file another name"
NAME_NOT_HELD = (
    "this computer cannot hold a file of this name, because Windows forbids it or because another name of the source differs only in "
    "large and small letters or in the spelling of a letter; give the file another name"
)
FOLDER_EMPTY = "its folder is empty now, as when a disk is not connected"
NOT_REACHED = "its remote could not be reached"
NOT_HELD = "its repository on this computer does not hold the version that was read"
FILE_GONE = "the file is not there any more"
OTHER_TEXT = "the text there is another one now"
SENSITIVE = "it holds personal data or a secret"
NO_RULE = "no rule of the pack cuts this file"
OTHER_KIND = "the texts of this kind of source are not read again"
NOT_REGISTERED = "the source is not registered"
NO_TEXT = "its text is not on this computer"
NOT_UTF8 = "it is not saved as UTF-8; save it as UTF-8"
_KOREAN = {
    NOT_REACHED: "소스의 원격 저장소에 닿지 못함", FOLDER_EMPTY: "소스의 폴더가 지금 비어 있음. 디스크가 빠졌을 때 이렇게 됨", FOLDER_AWAY: "소스의 폴더가 이 컴퓨터에 없음", FOLDER_CLOSED: "이 컴퓨터에서 소스의 폴더를 열 권한이 없음. 폴더의 권한을 확인하세요",
    NOT_HELD: "읽었던 버전이 이 컴퓨터의 저장소에 없음", FILE_GONE: "파일이 이제 없음", OTHER_TEXT: "그 자리의 글이 이제 다름",
    NAME_NOT_HELD: "이 컴퓨터에는 이런 이름의 파일을 둘 수 없음. Windows가 막는 이름이거나, 대소문자나 글자 표기만 다른 이름이 소스에 또 있음. 파일 이름을 바꾸세요",
    SENSITIVE: "개인 정보나 비밀값이 있음", NO_RULE: "팩에 이 파일을 나누는 규칙이 없음", OTHER_KIND: "이런 종류의 소스는 글을 다시 읽지 않음",
    NOT_REGISTERED: "소스가 등록되어 있지 않음", NOT_UTF8: "UTF-8로 저장되어 있지 않음. UTF-8로 저장하세요",
}
INSTEAD = "cite the place where the setting is used instead"
_NAMES_A_FILE = ("path", "doc_id", "file", "snapshot")  # in a locator or an anchor


class ClosedByName(PermissionError):
    """The name of a file says that it keeps keys or passwords: its text is given to nobody. It says nothing about whether the file changed.

    `held`: the line and the rule, for a file that was looked through and may hold one."""

    def __init__(self, part: str, held: str = "") -> None:
        self.part, self.held = part, held
        super().__init__(closed_because(part, held))


def closed_because(part: str, held: str = "") -> str:
    if held:
        return f"a file of this name is not opened when it may hold a value: {part!r}, {held}"
    return f"a file of this name is not opened: {part!r} looks like keys or passwords by its name alone"


def closed_to_record(part: str, path: str) -> str:
    """Why nothing can be quoted from the file, and what a person or the one who records can do."""
    way = "cite another file, or give this one a name without such a word"
    if not closed_name(path, opens=True):
        way = "a person who has read it can allow the Markdown files of this source with [[open_by_name]] in kb.toml"
    return f"{closed_because(part)}; it was not read. To record from it, {way}"


_PROSE_ENDINGS = frozenset({"md", "markdown"})  # what a person can allow by such a name: see `handed_on`


def closed_name(path: str, opens: bool = False) -> str:
    """The part of a path that closes the file by its name to whoever reads, cites or stores its text; "" when it may be opened.

    `opens`: a person allowed, in `kb.toml`, Markdown files of this source that a word in their name would close. Whoever
    reads one hands its text on through `handed_on`."""
    return named_beside_code(path, CODE_ENDINGS | _PROSE_ENDINGS if opens else CODE_ENDINGS)


def only_open(*paths: str, opens: bool = False) -> None:
    """Asked by whatever reads the text of a file of a source, before it reads. ClosedByName when one of these names of the file is closed."""
    if part := next(filter(None, (closed_name(path, opens) for path in paths)), ""):
        raise ClosedByName(part)


def handed_on(content: _Content, *paths: str) -> _Content:
    """`content` as whoever read it hands it on. ClosedByName for a Markdown file with such a word in its name that may hold a value:
    a second net behind the permission of a person."""
    for path in paths:
        if path.rpartition(".")[2].lower() in _PROSE_ENDINGS and (part := named(path)):
            if held := why_held(content if isinstance(content, str) else content.decode("utf-8", "replace")):
                raise ClosedByName(part, held)
            break
    return content


def closed_place(*places: Mapping[str, Any], opens: bool = False) -> str:
    """The closed name in a locator or an anchor; "" when the file that it names may be opened."""
    return next((part for place in places for key in _NAMES_A_FILE if (part := closed_name(str(place.get(key) or ""), opens))), "")


def closed_passage(row: Mapping[str, Any]) -> str:
    """The closed name of the file that a stored passage was read from; "" when it may be opened.

    A passage of a Markdown file is stored only for a source that a person allowed, and leaves at the next update when the
    permission is taken back."""
    return closed_place(json.loads(str(row["locator_json"] or "{}")), json.loads(str(row["anchor_json"] or "{}")), opens=True)


SOURCES_SHOWN = 5  # in a sentence; JSON names each


def why_unreadable(error: Exception) -> str:
    """Why the text of one file cannot be had, in words that say what to do."""
    if isinstance(error, UnicodeDecodeError):
        return NOT_UTF8
    if isinstance(error, ClosedByName):
        return str(error)
    if isinstance(error, PermissionError):
        return "this computer does not allow opening it; check the permissions of the file"
    return str(error)


def counted(reasons: Mapping[str, int]) -> str:
    """One reason as it is; several with their numbers, the most frequent first."""
    if len(reasons) < 2:
        return "".join(reasons)
    return "; ".join(f"{count}: {reason}" for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0])))


def reason_in_korean(reason: str) -> str:
    """`<source>: <reason>`, or what `counted` made of several, in Korean; a reason that git or the system gives stays as it is."""
    for said, korean in _KOREAN.items():
        reason = reason.replace(said, korean)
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

    def after_a_build(self, kb: str) -> str:
        """A build has read what it could: the rest needs its original here."""
        return (f"answers may miss something: {self.what()}. When these originals can be read here, run{in_powershell(kb)}: "
                f"uv run scripts/build.py --kb {quoted(kb)}")

    def in_korean(self, kb: str) -> str:
        """For Markdown, with the English in short."""
        parts = [f"`{cell_code(one.source)}` {one.passages}개{f' ({plain(one_line(reason_in_korean(one.reason)))})' if one.reason else ''}" for one in self.of[:SOURCES_SHOWN]]
        parts += [f"그 밖의 소스 {more}개" for more in [len(self.of) - SOURCES_SHOWN] if more > 0]
        again = to_copy("uv run scripts/ingest.py --kb", kb, "`uv run scripts/ingest.py`")
        return (f"**빠진 것이 있을 수 있습니다: 이 컴퓨터에 원문이 없는 구절 {self.passages}개는 찾지 못했습니다 "
                f"({self.passages} passages have no text here and were not searched).** {', '.join(parts)}. 원본 다시 읽기: {again}")

    def to_dict(self) -> Mapping[str, Any]:
        return {"passages": self.passages, "sources": [{"source": one.source, "passages": one.passages, **({"reason": one.reason} if one.reason else {})} for one in self.of],
                "command": "uv run scripts/ingest.py --kb <kb>"}
