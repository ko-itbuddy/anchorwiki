"""What the name of a saved paper says: which paper it is, and which version of it (`river_v2.txt`)."""

from __future__ import annotations

from gungye_wiki.domain.signs import is_number


def is_version(text: str) -> bool:
    """`v2`"""
    return text.startswith("v") and is_number(text[1:])


def title_and_version(file: str, otherwise: str) -> tuple[str, str]:
    """(the path without version and ending, the version); `otherwise` is the version of a file that names none."""
    folder, slash, name = file.rpartition("/")
    stem = name.rpartition(".")[0] or name
    title, v, number = stem.rpartition("v")
    if v and is_version(v + number):
        return folder + slash + title.rstrip("_-. "), v + number
    return folder + slash + stem, otherwise
