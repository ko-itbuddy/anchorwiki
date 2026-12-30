"""Unity project paths and the SerializedFile external reference table."""

from __future__ import annotations

import re
import struct
from collections.abc import Collection
from pathlib import PurePosixPath
from typing import BinaryIO

YAML_EXTENSIONS = frozenset({".unity", ".prefab", ".mat", ".controller", ".playable", ".anim", ".asset"})
MEDIA_EXTENSIONS = frozenset({".fbx", ".obj", ".blend", ".wav", ".ogg", ".mp3", ".png", ".jpg", ".tga"})
TEXT_EXTENSIONS = frozenset({
    ".meta", ".asmdef", ".asmref", ".shader", ".shadergraph", ".hlsl", ".cginc",
    ".compute", ".inputactions", ".uss", ".uxml",
})
BUILTIN_GUIDS = frozenset({
    "0" * 32, "0000000000000000e000000000000000", "0000000000000000f000000000000000",
})
MAX_METADATA = 16 * 1024 * 1024
BINARY_NOTICE = "U03_binary_scene_notice"
_VENDOR = frozenset({"library", "temp", "obj", "logs", "usersettings"})


def unity_vendor(path: str) -> bool:
    folders = path.lower().rstrip("/").split("/")
    return bool(_VENDOR.intersection(folders[:-1] if not path.endswith("/") else folders))


def unity_project(paths: Collection[str]) -> bool:
    return any(
        path.endswith("ProjectSettings/ProjectVersion.txt")
        or ("/Assets/" in f"/{path}" and path.endswith(".cs.meta")
            and path[:-5] in paths)
        for path in paths if not unity_vendor(path)
    )


def unity_language(path: str) -> str | None:
    ext = PurePosixPath(path).suffix.lower()
    if ext in YAML_EXTENSIONS | MEDIA_EXTENSIONS | TEXT_EXTENSIONS or path.endswith(
        ("Packages/manifest.json", "Packages/packages-lock.json", "ProjectSettings/ProjectVersion.txt")
    ):
        return "unity"
    return None


def unity_evidence(kind: str, path: str) -> bool:
    # Legacy code sources can already have map evidence for Assets/ serialization.
    return unity_language(path) is not None and (
        kind == "unity" or ("Assets" in path.split("/")[:-1]
                            and PurePosixPath(path).suffix.lower() in YAML_EXTENSIONS)
    )


def _serialized_header(head: bytes, stream: BinaryIO) -> tuple[int, int, int, int, str]:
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
    if tree:
        nodes = meta.count()
        strings = meta.count()
        meta.skip(nodes * (32 if version >= 19 else 24) + strings)
        if version >= 21:
            meta.skip(meta.count() * 4)


def serialized_externals(head: bytes, stream: BinaryIO) -> tuple[tuple[str, str], ...] | None:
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
