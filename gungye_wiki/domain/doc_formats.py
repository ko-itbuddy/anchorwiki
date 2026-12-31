"""Pure constants and extension checks for education and office document formats."""

from __future__ import annotations

# The text that one document gives has at most this many letters. The limits on an archive say nothing about it: one shared text
# of a sheet may stand in every cell, and the head of a table on every row.
MOST_EXTRACTED_LETTERS = 32_000_000

BINARY_DOC_EXTENSIONS = frozenset({".hwpx", ".docx", ".pptx", ".xlsx", ".pdf", ".hwp", ".apkg"})
TEXT_DOC_EXTENSIONS = frozenset({".srt", ".vtt", ".csv", ".tsv"})
EXTRA_DOC_EXTENSIONS = BINARY_DOC_EXTENSIONS | TEXT_DOC_EXTENSIONS
EXTRA_DOC_GLOBS = ("*.hwpx", "*.docx", "*.pptx", "*.xlsx", "*.csv", "*.tsv", "*.srt", "*.vtt", "*.pdf", "*.hwp", "*.apkg")


def extension_of(path: str) -> str:
    name = path.replace("\\", "/").rpartition("/")[2]
    stem, dot, ext = name.rpartition(".")
    return f".{ext.lower()}" if dot and stem else ""


def is_binary_doc(path: str) -> bool:
    return extension_of(path) in BINARY_DOC_EXTENSIONS


def is_extra_doc(path: str) -> bool:
    return extension_of(path) in EXTRA_DOC_EXTENSIONS
