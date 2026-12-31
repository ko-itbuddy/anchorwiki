"""What may be done to a file or folder while it is open, or with one that is in the way."""

from __future__ import annotations

from gungye_wiki.adapters.system.kind import windows_or_here


def can_rename_open_file() -> bool:
    """Whether a file that a program holds open can get another name."""
    return not windows_or_here()


def deletes_open_files() -> bool:
    """Whether a file that a program holds open can be deleted or replaced."""
    return not windows_or_here()


def refusal_may_pass() -> bool:
    """While a folder is being deleted, Windows opens nothing in it and says that no right is there."""
    return windows_or_here()


def rename_takes_empty_folder() -> bool:
    """Whether a folder can be renamed to the name of an empty one, which then is gone."""
    return not windows_or_here()
