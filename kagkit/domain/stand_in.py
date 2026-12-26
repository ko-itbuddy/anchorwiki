"""A small file that lies in the place of an original whose content is not on this computer."""

from __future__ import annotations

_LFS = "version https://git-lfs.github.com/spec/v1"
LFS_POINTER = "only a pointer of git LFS is here, not the text; get it with git lfs pull"
IN_THE_CLOUD = "it is still in the cloud, only a placeholder is here; download it"


def is_lfs_pointer(text: str) -> bool:
    return text.startswith(_LFS)


def is_annex_pointer(text: str) -> bool:
    """True when `text` is a single git-annex symlink target or unlocked pointer line."""
    line = text.strip()
    if not line or "\n" in line or "\r" in line:
        return False
    norm = line.replace("\\", "/")
    if norm.startswith("/annex/objects/"):
        return len(norm) > len("/annex/objects/")
    while norm.startswith(("../", "./")):
        norm = norm[3:] if norm.startswith("../") else norm[2:]
    return norm.startswith(".git/annex/objects/") and len(norm) > len(".git/annex/objects/")


def annex_pointer_message(path: str) -> str:
    return f"only a git-annex pointer is here, not the content; get it with git annex get {path}"


def is_pointer(text: str) -> bool:
    return is_lfs_pointer(text) or is_annex_pointer(text)


def in_the_cloud(path: str) -> str:
    """The file that `docs/.plan.md.icloud` stands for, "" when this is no such placeholder."""
    folder, slash, name = path.rpartition("/")
    return f"{folder}{slash}{name[1:-7]}" if name.startswith(".") and name.endswith(".icloud") and len(name) > 8 else ""
