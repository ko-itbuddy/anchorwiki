"""Read safe, bounded projections of Unity assets from local and Git streams."""

from __future__ import annotations

import importlib
import re
import struct
from collections.abc import Iterator
from typing import IO

from kagkit.adapters.call_graph.unity_assets import PACKED, pack_unity
from kagkit.domain.roblox_project import pointer_kind
from kagkit.domain.unity_project import BINARY_NOTICE, MAX_METADATA, MEDIA_EXTENSIONS, YAML_EXTENSIONS, unity_extension, unity_vendor

_LINE_LIMIT = 8192
_PROJECTION_LIMIT = 4 * 1024 * 1024
_HEAVY = re.compile(rb"(?:typelessdata|image data|m_IndexBuffer|m_VertexData):", re.I)
_CURVES = frozenset({
    b"m_Curve", b"curve", b"m_RotationCurves", b"m_CompressedRotationCurves", b"m_EulerCurves",
    b"m_PositionCurves", b"m_ScaleCurves", b"m_FloatCurves", b"m_EditorCurves", b"m_EulerEditorCurves",
})


def unity_key(path: str, mode: str, blob: str) -> tuple[str, str, str, str]:
    return "unity-projection-2", path, mode, blob


def _lines(head: bytes, stream: IO[bytes]) -> Iterator[tuple[bytes, bool]]:
    while head:
        first, end, head = head.partition(b"\n")
        line = first + (end or stream.readline(_LINE_LIMIT + 1))
        too_long = len(line) > _LINE_LIMIT
        while too_long and line and not line.endswith(b"\n"):
            line = stream.readline(_LINE_LIMIT + 1)
        yield (b"", True) if too_long else (line, False)
        if not head:
            head = stream.readline(_LINE_LIMIT + 1)


def _projection(head: bytes, stream: IO[bytes], *, animation: bool) -> str:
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


def _serialized_header(head: bytes, stream: IO[bytes]) -> tuple[int, int, int, int, str]:
    size, full_size, version, data_at = struct.unpack_from(">4I", head)
    offset = 20
    if version >= 22:
        size, full_size, data_at, _ = struct.unpack(">IQQQ", stream.read(28))
        offset += 28
    if not (15 <= version <= 100 and 0 < size <= MAX_METADATA and head[16] in (0, 1)
            and offset + size <= data_at <= full_size):
        raise ValueError("invalid SerializedFile header")
    return size, version, offset, data_at, ">" if head[16] else "<"


class _Metadata:
    def __init__(self, data: bytes, offset: int, order: str) -> None:
        self.data, self.offset, self.order = data, offset, order
        self.at = 0

    def take(self, size: int) -> bytes:
        end = self.at + size
        if size < 0 or end > len(self.data):
            raise ValueError("truncated SerializedFile metadata")
        result = self.data[self.at:end]
        self.at = end
        return result

    def skip(self, size: int) -> None:
        if size < 0 or self.at + size > len(self.data):
            raise ValueError("truncated SerializedFile metadata")
        self.at += size

    def number(self, code: str = "i") -> int:
        return int(struct.unpack(self.order + code, self.take(struct.calcsize(code)))[0])

    def count(self) -> int:
        n = self.number()
        if n < 0 or n > len(self.data) - self.at:
            raise ValueError("invalid SerializedFile count")
        return n

    def align(self) -> None:
        self.skip(-(self.at + self.offset) % 4)

    def string(self) -> bytes:
        start = self.at
        self.at = self.data.index(b"\0", start) + 1
        return self.data[start:self.at - 1]


def _serialized_type(meta: _Metadata, version: int, tree: bool) -> None:
    class_id = meta.number()
    meta.skip(int(version >= 16) + 2 * int(version >= 17))
    if class_id == 114 and version >= 16 or class_id < 0 and version < 16:
        meta.skip(16)
    meta.skip(16)
    if not tree:
        return
    if version >= 23:
        meta.skip(16)
        meta.skip(meta.number("I"))
    else:
        nodes = meta.count()
        strings = meta.count()
        meta.skip(nodes * (32 if version >= 19 else 24) + strings)
    if version >= 21:
        meta.skip(meta.count() * 4)


def serialized_externals(head: bytes, stream: IO[bytes]) -> tuple[tuple[str, str], ...] | None:
    """Read only metadata. A valid table may contain zero external references."""
    try:
        size, version, offset, _, order = _serialized_header(head, stream)
        data = stream.read(size)
        if len(data) != size:
            return None
        meta = _Metadata(data, offset, order)
        if re.fullmatch(rb"[0-9][ -~]{0,63}", meta.string()) is None:
            return None
        meta.skip(4)
        tree = bool(meta.number("B"))
        for _ in range(meta.count()):
            _serialized_type(meta, version, tree)
        for _ in range(meta.count()):
            meta.align()
            extra = 2 * int(version < 16) + 2 * int(version < 17) + int(version in (15, 16))
            meta.skip(8 + (8 if version >= 22 else 4) + 8 + extra)
        for _ in range(meta.count()):
            meta.skip(4)
            meta.align()
            meta.skip(8)
        externals = []
        for _ in range(meta.count()):
            meta.string()
            guid = meta.take(16).hex()
            meta.skip(4)
            externals.append((guid, meta.string().decode("utf-8", "replace")))
        return tuple(externals)
    except (struct.error, ValueError, IndexError):
        return None


def _optional_externals(head: bytes, stream: IO[bytes]) -> tuple[tuple[str, str], ...] | None:
    if not head.startswith((b"UnityFS\0", b"UnityRaw\0", b"UnityWeb\0")):
        return None
    try:
        unity = importlib.import_module("UnityPy")
        rest = stream.read(_PROJECTION_LIMIT + 1)
        if len(rest) > _PROJECTION_LIMIT:
            return None
        externals = []
        unity_env = unity.load(head + rest)
        for asset in unity_env.assets:
            for ext in asset.externals:
                if isinstance(ext.guid, bytes) and len(ext.guid) == 16:
                    externals.append((ext.guid.hex(), str(ext.path)))
        return tuple(externals) if unity_env.assets else None
    except Exception:
        return None


def _binary(path: str, head: bytes, stream: IO[bytes]) -> str:
    bundle = head.startswith((b"UnityFS\0", b"UnityRaw\0", b"UnityWeb\0"))
    externals = _optional_externals(head, stream) if bundle else serialized_externals(head, stream)
    if externals is None:
        return BINARY_NOTICE if path.lower().endswith(".unity") else "Unity binary asset"
    lines = ["%YAML 1.1", "--- !u!0 &0", "SerializedFile:"]
    for index, (guid, external_path) in enumerate(externals):
        if unity_vendor(external_path):
            continue
        lines.append(f"  external_{index}: {{fileID: 1, guid: {guid}, type: 0}}")
    return pack_unity(path, "\n".join(lines))


def unity_blob(path: str, stream: IO[bytes]) -> str:
    ext = unity_extension(path)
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
