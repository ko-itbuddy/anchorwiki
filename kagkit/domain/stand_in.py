"""A small file that lies in the place of an original whose content is not on this computer."""

from __future__ import annotations

_LFS = "version https://git-lfs.github.com/spec/v1"
LFS_POINTER = "only a pointer of git LFS is here, not the text; get it with git lfs pull"
IN_THE_CLOUD = "it is still in the cloud, only a placeholder is here; download it"


def is_lfs_pointer(text: str) -> bool:
    return text.startswith(_LFS)


def in_the_cloud(path: str) -> str:
    """The file that `docs/.plan.md.icloud` stands for, "" when this is no such placeholder."""
    folder, slash, name = path.rpartition("/")
    return f"{folder}{slash}{name[1:-7]}" if name.startswith(".") and name.endswith(".icloud") and len(name) > 8 else ""
