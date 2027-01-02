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
    if _of_this_repository(norm):
        return True
    # A link to the object of another clone: .../.git/annex/objects/<..>/<key>/<key>
    parts = norm.split("/")
    return norm.startswith(("/", "../")) and "/.git/annex/objects/" in norm and parts[-1] == parts[-2]


def _of_this_repository(norm: str) -> bool:
    """A pointer line, or the target of a link into the git folder beside the file or above it."""
    if norm.startswith("/annex/objects/"):
        return len(norm) > len("/annex/objects/")
    while norm.startswith(("../", "./")):
        norm = norm[3:] if norm.startswith("../") else norm[2:]
    return norm.startswith(".git/annex/objects/") and len(norm) > len(".git/annex/objects/")


def annex_key(text: str) -> tuple[str, int, str] | None:
    """(key, size, sha256) of a stand-in whose content can be proved by its name: SHA256 and SHA256E keys only."""
    if not is_annex_pointer(text):
        return None
    key = text.strip().replace("\\", "/").rpartition("/")[2]
    head, _, tail = key.partition("--")
    backend, _, size = head.partition("-s")
    digest, ending = tail[:64], tail[64:]
    if backend not in ("SHA256", "SHA256E") or not (size.isascii() and size.isdigit()):
        return None
    if len(digest) != 64 or not set(digest) <= set("0123456789abcdef"):
        return None
    if ending and (backend == "SHA256" or not ending.startswith(".") or not ending.replace(".", "").replace("_", "").isalnum()):
        return None
    return key, int(size), digest


def annex_pointer_message(path: str, stand_in: str) -> str:
    """The command is named only where the content is read once it is here."""
    said = "only a git-annex pointer is here, not the content"
    if not (annex_key(stand_in) and _of_this_repository(stand_in.strip().replace("\\", "/"))):
        return f"{said}, and it cannot be read here"
    return f"{said}; get it with git annex get {path}"


def is_pointer(text: str) -> bool:
    return is_lfs_pointer(text) or is_annex_pointer(text)


def in_the_cloud(path: str) -> str:
    """The file that `docs/.plan.md.icloud` stands for, "" when this is no such placeholder."""
    folder, slash, name = path.rpartition("/")
    return f"{folder}{slash}{name[1:-7]}" if name.startswith(".") and name.endswith(".icloud") and len(name) > 8 else ""
