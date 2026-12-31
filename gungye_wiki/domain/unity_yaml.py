"""Pure Unity YAML text-serialization helpers (zero I/O, zero regex, zero adapter imports)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from gungye_wiki.domain.qualified_name import last
from gungye_wiki.domain.signs import is_hex, is_number
from gungye_wiki.domain.unity_project import YAML_EXTENSIONS

UNITY_ASSET_EXTENSIONS = YAML_EXTENSIONS


@dataclass(frozen=True)
class UnityDocHeader:
    index: int
    class_id: str
    file_id: str
    line: int


@dataclass(frozen=True)
class UnityScriptLink:
    file: str
    line: int
    guid: str
    file_id: str


@dataclass(frozen=True)
class UnityEventCall:
    file: str
    line: int
    target_file_id: str
    method_name: str


@dataclass(frozen=True)
class UnityAssetRef:
    file: str
    line: int
    guid: str
    field_name: str


@dataclass(frozen=True)
class UnityFileMap:
    scripts: tuple[UnityScriptLink, ...]
    events: tuple[UnityEventCall, ...]
    refs: tuple[UnityAssetRef, ...]
    unread: tuple[int, ...] = ()


def is_unity_guid(value: str) -> bool:
    """True when `value` is a 32-character hexadecimal Unity asset GUID."""
    return is_hex(value.strip().lower(), 32)


def is_unity_text_yaml(text: str) -> bool:
    """True when the file begins with a YAML header (skips binary-serialized assets)."""
    for line in text.lstrip("\ufeff").split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        return stripped.startswith(("%YAML", "--- !u!"))
    return False


def _parse_unity_doc_header(raw_line: str, index: int, line_no: int) -> UnityDocHeader:
    rest = raw_line[len("--- !u!") :].strip()
    class_part, amp, tail = rest.partition("&")
    class_id = class_part.strip() if is_number(class_part.strip()) else ""
    file_id = ""
    if amp:
        candidate = tail.strip().split(" ", 1)[0].strip()
        if candidate.startswith("-") and is_number(candidate[1:]):
            file_id = candidate
        elif is_number(candidate):
            file_id = candidate
    return UnityDocHeader(index=index, class_id=class_id, file_id=file_id, line=line_no)


def strip_unity_headers(text: str) -> tuple[str, tuple[UnityDocHeader, ...]]:
    """Rewrite Unity `!u!` tags/directives into standard YAML while keeping 1:1 line numbers."""
    out: list[str] = []
    headers: list[UnityDocHeader] = []
    for line_no, raw_line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), start=1):
        if raw_line.startswith("%TAG !u!"):
            out.append("# unity tag")
        elif raw_line.startswith("--- !u!"):
            headers.append(_parse_unity_doc_header(raw_line, len(headers), line_no))
            out.append("---")
        elif raw_line.startswith("---"):
            headers.append(UnityDocHeader(index=len(headers), class_id="", file_id="", line=line_no))
            out.append(raw_line)
        else:
            out.append(raw_line)
    return "\n".join(out), tuple(headers)


def asset_path_from_meta(meta_path: str) -> str:
    """Return the asset path associated with a `.meta` sidecar path."""
    return meta_path[:-5] if meta_path.endswith(".meta") else meta_path


def pick_primary_class(cs_path: str, class_names: Sequence[str]) -> str:
    """Pick the class whose name matches the `.cs` filename stem, else the first class."""
    if not class_names:
        return ""
    stem = cs_path.replace("\\", "/").rsplit("/", 1)[-1]
    if stem.lower().endswith(".cs"):
        stem = stem[:-3]
    for name in class_names:
        if name == stem or last(name) == stem:
            return name
    return class_names[0]
