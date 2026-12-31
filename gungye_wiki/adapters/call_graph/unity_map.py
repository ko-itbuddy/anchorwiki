"""Read safe, bounded projections of Unity assets from local and Git streams."""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator
from typing import IO

from gungye_wiki.adapters.call_graph.unity_assets import PACKED, pack_unity
from gungye_wiki.domain.roblox_project import pointer_kind
from gungye_wiki.domain.unity_project import BINARY_NOTICE, MAX_METADATA, MEDIA_EXTENSIONS, YAML_EXTENSIONS, unity_extension, unity_vendor

_LINE_LIMIT = 8192
_PROJECTION_LIMIT = 4 * 1024 * 1024
_MAX_EXTERNALS = 16_384
_HEAVY = frozenset({b"typelessdata", b"image data", b"m_indexbuffer", b"m_vertexdata"})
_CURVES = frozenset({
    b"m_Curve", b"curve", b"m_RotationCurves", b"m_CompressedRotationCurves", b"m_EulerCurves",
    b"m_PositionCurves", b"m_ScaleCurves", b"m_FloatCurves", b"m_EditorCurves", b"m_EulerEditorCurves",
})


def unity_key(path: str, mode: str, blob: str) -> tuple[str, str, str, str]:
    return "unity-projection-4", path, mode, blob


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


def _projection(head: bytes, stream: IO[bytes], *, animation: bool) -> tuple[str, bool, int | None]:
    parts = bytearray()
    skipped: int | None = None
    truncated = False
    at_document_boundary = False
    for line, long in _lines(head, stream):
        body = line.lstrip()
        key, colon, _ = body.partition(b":")
        indent = len(line) - len(body)
        if body and skipped is not None and (indent < skipped or indent == skipped and not body.startswith(b"- ")):
            skipped = None
        if skipped is not None:
            line = b"\n"
        elif long:
            line = b"\n"
        elif (colon and key.lower() in _HEAVY) or (animation and key in _CURVES):
            skipped = indent
            line = b" " * indent + key + b": []\n"
        if len(parts) + len(line) > _PROJECTION_LIMIT:
            truncated = True
            at_document_boundary = line.startswith(b"--- !u!")
            break
        parts.extend(line)
    text = parts.decode("utf-8-sig", "replace").replace("\r\n", "\n").replace("\r", "\n")
    excluded_document = text.count("\n") + 1 if at_document_boundary else None
    return text, truncated, excluded_document


def _serialized_header(head: bytes, stream: IO[bytes], actual_size: int) -> tuple[int, int, int, str]:
    size, full_size, version, data_at = struct.unpack_from(">4I", head)
    if not 15 <= version <= 23:
        raise ValueError("unsupported SerializedFile version")
    offset = 20
    if version >= 22:
        size, full_size, data_at, _ = struct.unpack(">IQQQ", stream.read(28))
        offset += 28
    if not (0 < size <= MAX_METADATA and head[16] in (0, 1)
            and offset + size <= data_at <= full_size == actual_size):
        raise ValueError("invalid SerializedFile header")
    return size, version, offset, ">" if head[16] else "<"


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

    def string(self, limit: int | None = None) -> bytes:
        start = self.at
        stop = len(self.data) if limit is None else start + limit + 1
        self.at = self.data.index(b"\0", start, stop) + 1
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


def serialized_externals(head: bytes, stream: IO[bytes], actual_size: int) -> tuple[tuple[str, str], ...] | None:
    """Read only metadata. A valid table may contain zero external references."""
    try:
        size, version, offset, order = _serialized_header(head, stream, actual_size)
        data = stream.read(size)
        if len(data) != size:
            return None
        meta = _Metadata(data, offset, order)
        release = meta.string(64)
        if not release[:1].isdigit() or any(byte < 32 or byte > 126 for byte in release):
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
        return _external_table(meta)
    except (struct.error, ValueError, IndexError):
        return None


def _external_table(meta: _Metadata) -> tuple[tuple[str, str], ...] | None:
    count = meta.count()
    if count > min(_MAX_EXTERNALS, (len(meta.data) - meta.at) // 22):
        return None
    externals = []
    budget = _PROJECTION_LIMIT
    for _ in range(count):
        meta.string(budget // 4)
        guid = meta.take(16).hex()
        meta.skip(4)
        path = meta.string(budget // 4)
        budget -= 4 * len(path)
        externals.append((guid, path.decode("utf-8", "replace")))
    return tuple(externals)


def _binary(path: str, head: bytes, stream: IO[bytes], size: Callable[[], int]) -> str:
    # Compressed bundles require a decoder that caps memory before expansion.
    externals = serialized_externals(head, stream, size()) if not head.startswith(b"Unity") else None
    if externals is None:
        return BINARY_NOTICE if path.lower().endswith(".unity") else "Unity binary asset"
    lines = ["%YAML 1.1", "--- !u!0 &0", "SerializedFile:"]
    for index, (guid, external_path) in enumerate(externals):
        if unity_vendor(external_path):
            continue
        lines.append(f"  external_{index}: {{fileID: 1, guid: {guid}, type: 0}}")
    return pack_unity(path, "\n".join(lines))


def unity_blob(path: str, stream: IO[bytes], size: Callable[[], int]) -> str:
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
            text, truncated, excluded_document = _projection(head, stream, animation=ext == ".anim")
            return pack_unity(path, text, truncated=truncated, excluded_document=excluded_document)
        if ext != ".asset" or b"\0" in head or head.startswith(b"Unity"):
            return _binary(path, head, stream, size)
    text, truncated, excluded_document = _projection(head, stream, animation=False)
    if ext == ".meta":
        return pack_unity(path, text, truncated=truncated, excluded_document=excluded_document)
    return text


def unity_excerpt(raw: str, line: int, line_end: int) -> str:
    text = raw.rsplit(PACKED, 1)[0]
    return "\n".join(text.splitlines()[max(0, line - 1):line_end])
