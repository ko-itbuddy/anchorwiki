"""Why an original could not be looked at. Nobody knows then whether it has changed."""

from __future__ import annotations

FOLDER_AWAY = "its folder is not on this computer"
FOLDER_CLOSED = "this computer does not allow opening its folder; check the permissions of the folder"
FOLDER_EMPTY = "its folder is empty now, as when a disk is not connected"
NOT_REACHED = "its remote could not be reached"
NOT_UTF8 = "it is not saved as UTF-8; save it as UTF-8"
_KOREAN = {NOT_REACHED: "소스의 원격 저장소에 닿지 못함", FOLDER_EMPTY: "소스의 폴더가 지금 비어 있음. 디스크가 빠졌을 때 이렇게 됨", FOLDER_AWAY: "소스의 폴더가 이 컴퓨터에 없음", FOLDER_CLOSED: "이 컴퓨터에서 소스의 폴더를 열 권한이 없음. 폴더의 권한을 확인하세요"}

NO_TEXT = "its text is not on this computer"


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
