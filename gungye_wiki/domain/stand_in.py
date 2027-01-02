"""A small file that lies in the place of an original whose content is not on this computer."""

from __future__ import annotations

import unicodedata
from collections.abc import Collection, Iterable

from gungye_wiki.domain.doc_formats import READ_FROM_A_FILE, extension_of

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


def names_annex_content(text: str) -> bool:
    """A stand-in that ends in a key of git-annex, of any backend."""
    if not is_annex_pointer(text):
        return False
    head, dashes, name = text.strip().replace("\\", "/").rpartition("/")[2].partition("--")
    backend = head.partition("-")[0]
    return bool(dashes and name) and backend == backend.upper() and backend.replace("_", "").isalnum()


def of_this_repository(stand_in: str) -> bool:
    return _of_this_repository(stand_in.strip().replace("\\", "/"))


def proved(versions: Iterable[tuple[int, str, Collection[str]] | None], size: int, digest: str, block: str) -> str:
    """"same", "changed" or, when the history cannot tell, why not: is the content of the key the one that was quoted?

    `versions`: (size, sha256, block sha256s) of each plain version in the history, None for one that git does not have.
    """
    held = incomplete = False
    for version in versions:
        if version is None:
            incomplete = True
            continue
        length, sha, blocks = version
        if block in blocks:
            if (length, sha) == (size, digest):
                return "same"
            held = True
    if incomplete:
        return "the history is incomplete"
    return "changed" if held else "no committed version holds the quoted text"


def line_end_forms(data: bytes) -> tuple[bytes, ...]:
    """The bytes of a text file with the line ends that git can give it: as committed, LF and CRLF.

    git-annex names the file on disk, and git may keep it with other line ends (`core.autocrlf`).
    """
    if b"\0" in data:
        return (data,)
    lf = data.replace(b"\r\n", b"\n")
    return tuple(dict.fromkeys((data, lf, lf.replace(b"\n", b"\r\n"))))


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


class KeptElsewhere(str):
    """Why a file was not read: its content is kept elsewhere, which is a state and no fault."""


def annex_pointer_message(path: str, stand_in: str, from_a_file: bool = True, why: str = "", folder: str = "") -> KeptElsewhere:
    """The command is named only where the content is read once it is here. Code is read from what git committed.

    `why`: what kept the content out, when it is not only that it is absent. `folder`: the source folder of the user."""
    if why:
        return KeptElsewhere(why)
    said = "only a git-annex pointer is here, not the content"
    read = from_a_file and extension_of(path) in READ_FROM_A_FILE
    if not (read and annex_key(stand_in) and _of_this_repository(stand_in.strip().replace("\\", "/"))):
        return KeptElsewhere(f"{said}; the content is not read here")
    if not (_plain_to_a_shell(path) and _plain_to_a_shell(folder)):
        return KeptElsewhere(f"{said}; the name holds characters that a shell reads, so no command is given; "
                             f"get it with git annex get in {folder or 'the source folder'}")
    at = f'-C "{folder}" ' if folder else ""
    return KeptElsewhere(f'{said}; get it with git {at}annex get -- "{path}"')


def _plain_to_a_shell(name: str) -> bool:
    """Letters and digits of any script, blanks and `_ . - /`: nothing that a shell reads between double quotes."""
    return all(char in " _.-/" or unicodedata.category(char)[0] in "LMN" for char in name)


def is_pointer(text: str) -> bool:
    return is_lfs_pointer(text) or is_annex_pointer(text)


def in_the_cloud(path: str) -> str:
    """The file that `docs/.plan.md.icloud` stands for, "" when this is no such placeholder."""
    folder, slash, name = path.rpartition("/")
    return f"{folder}{slash}{name[1:-7]}" if name.startswith(".") and name.endswith(".icloud") and len(name) > 8 else ""
