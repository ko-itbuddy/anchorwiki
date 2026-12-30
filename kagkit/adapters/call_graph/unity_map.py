"""Read safe, bounded projections of Unity assets from local and Git streams."""

from __future__ import annotations

import importlib
import re
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import BinaryIO

from kagkit.adapters.call_graph.unity_assets import PACKED, pack_unity
from kagkit.domain.roblox_project import pointer_kind
from kagkit.domain.unity_project import MEDIA_EXTENSIONS, YAML_EXTENSIONS, serialized_externals

_LINE_LIMIT = 8192
_PROJECTION_LIMIT = 4 * 1024 * 1024
_HEAVY = re.compile(rb"(?:typelessdata|m_DataSize|image data|m_IndexBuffer|m_VertexData|m_StreamData):", re.I)
_CURVES = frozenset({
    b"m_Curve", b"curve", b"m_RotationCurves", b"m_CompressedRotationCurves", b"m_EulerCurves",
    b"m_PositionCurves", b"m_ScaleCurves", b"m_FloatCurves", b"m_EditorCurves", b"m_EulerEditorCurves",
})
from kagkit.domain.unity_project import BINARY_NOTICE


def unity_key(path: str, mode: str, blob: str) -> tuple[str, str, str, str]:
    return "unity-projection-1", path, mode, blob


def _lines(head: bytes, stream: BinaryIO) -> Iterator[tuple[bytes, bool]]:
    while head:
        first, end, head = head.partition(b"\n")
        line = first + (end or stream.readline(_LINE_LIMIT + 1))
        too_long = len(line) > _LINE_LIMIT
        while too_long and line and not line.endswith(b"\n"):
            line = stream.readline(_LINE_LIMIT + 1)
        yield (b"", True) if too_long else (line, False)
        if not head:
            head = stream.readline(_LINE_LIMIT + 1)


def _projection(head: bytes, stream: BinaryIO, *, animation: bool) -> str:
    parts = bytearray()
    skipped: int | None = None
    for line, long in _lines(head, stream):
        body = line.lstrip()
        indent = len(line) - len(body)
        if body and skipped is not None and (indent < skipped or indent == skipped and not body.startswith(b"- ")):
            skipped = None
        if skipped is not None:
            line = b"\n"
        elif long:
            line = b"\n"
        elif (match := _HEAVY.match(body)) or (animation and body.partition(b":")[0] in _CURVES):
            key = match.group()[:-1] if match else body.partition(b":")[0]
            skipped = indent
            line = b" " * indent + key + b": []\n"
        parts.extend(line)
        if len(parts) > _PROJECTION_LIMIT:
            break
    return parts.decode("utf-8-sig", "replace").replace("\r\n", "\n").replace("\r", "\n")


def _optional_externals(head: bytes, stream: BinaryIO) -> tuple[tuple[str, str], ...] | None:
    if not head.startswith((b"UnityFS\0", b"UnityRaw\0", b"UnityWeb\0")):
        return None
    try:
        unity = importlib.import_module("UnityPy")
        rest = stream.read(_PROJECTION_LIMIT + 1)
        if len(rest) > _PROJECTION_LIMIT:
            return None
        externals = []
        for asset in unity.load(head + rest).assets:
            for ext in asset.externals:
                if isinstance(ext.guid, bytes) and len(ext.guid) == 16:
                    externals.append((ext.guid.hex(), str(ext.path)))
        return tuple(externals) or None
    except Exception:
        return None


def _binary(path: str, head: bytes, stream: BinaryIO) -> str:
    bundle = head.startswith((b"UnityFS\0", b"UnityRaw\0", b"UnityWeb\0"))
    externals = _optional_externals(head, stream) if bundle else serialized_externals(head, stream)
    if externals is None:
        return BINARY_NOTICE if path.lower().endswith(".unity") else "Unity binary asset"
    lines = ["%YAML 1.1", "--- !u!0 &0", "SerializedFile:"]
    for index, (guid, _) in enumerate(externals):
        lines.append(f"  external_{index}: {{fileID: 1, guid: {guid}, type: 0}}")
    return pack_unity(path, "\n".join(lines))


def unity_blob(path: str, stream: BinaryIO) -> str:
    ext = PurePosixPath(path).suffix.lower()
    head = stream.read(20)
    if head.startswith(b"version https://git") or head.startswith(b"../") or b"annex" in head:
        head += stream.readline(4097)
        if pointer := pointer_kind(head):
            return f"Unity asset pointer ({pointer})"
    if ext in MEDIA_EXTENSIONS:
        signature = head[:12].hex()
        return f"Unity media {ext[1:]} header {signature}"
    if ext in YAML_EXTENSIONS:
        if head.lstrip(b"\xef\xbb\xbf \r\n").startswith((b"%YAML", b"--- !u!")):
            text = _projection(head, stream, animation=ext == ".anim")
            return pack_unity(path, text)
        if ext != ".asset" or b"\0" in head or head.startswith(b"Unity"):
            return _binary(path, head, stream)
    text = _projection(head, stream, animation=False)
    return pack_unity(path, text) if ext == ".meta" else text


def unity_excerpt(raw: str, line: int, line_end: int) -> str:
    text = raw.rsplit(PACKED, 1)[0]
    return "\n".join(text.splitlines()[max(0, line - 1):line_end])
