"""Unity project paths and file types."""

from __future__ import annotations

from collections.abc import Collection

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


def unity_markers(paths: Collection[str]) -> set[str]:
    markers = set()
    for path in paths:
        if unity_vendor(path):
            continue
        if path.split("/")[-2:] == ["ProjectSettings", "ProjectVersion.txt"]:
            markers.add(path)
        elif "/Assets/" in f"/{path}" and path.endswith(".cs.meta") and path[:-5] in paths:
            markers.update((path, path[:-5]))
    return markers


def unity_project(paths: Collection[str]) -> bool:
    return bool(unity_markers(paths))


def unity_extension(path: str) -> str:
    _, dot, suffix = path.rsplit("/", 1)[-1].rpartition(".")
    return dot + suffix.lower() if dot else ""


def unity_language(path: str) -> str | None:
    ext = unity_extension(path)
    parts = path.split("/")
    if (ext in YAML_EXTENSIONS | MEDIA_EXTENSIONS | TEXT_EXTENSIONS
            or parts[-2:] in (["Packages", "manifest.json"], ["Packages", "packages-lock.json"],
                             ["ProjectSettings", "ProjectVersion.txt"])
            or len(parts) >= 3 and parts[-3] == "Packages" and parts[-1] == "package.json"):
        return "unity"
    return None
