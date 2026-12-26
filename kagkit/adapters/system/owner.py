"""Whose a file is and what others may do with it.

Windows gives no user a number and a file no such rights: the profile folder carries the access rules there.
"""

from __future__ import annotations

import os


def files_have_owners() -> bool:
    """Whether a file has an owner and rights of its own, as 0o700."""
    return hasattr(os, "getuid")


def belongs_to_me(info: os.stat_result, shut: int = 0) -> bool:
    """Whether the file is this user's and nobody else has one of the `shut` rights. True where files have no owners."""
    return not files_have_owners() or (info.st_uid == os.getuid() and not info.st_mode & shut)
