"""Files that are confidential by their name. The one list of these names; no text of such a file is shown to an AI.

The guard reads this file with any Python that is there, so it stays readable for Python 3.9 and imports only `re`.
"""

from __future__ import annotations

import re

PATTERNS = (
    re.compile(r"^\.env(?!\.example$)", re.IGNORECASE),
    re.compile(r"\.pem$", re.IGNORECASE),
    re.compile(r"\.key$", re.IGNORECASE),
    re.compile(r"\.p12$", re.IGNORECASE),
    re.compile(r"\.jks$", re.IGNORECASE),
    re.compile(r"\.keystore$", re.IGNORECASE),
    re.compile(r"^id_rsa", re.IGNORECASE),
    re.compile(r"^id_ed25519", re.IGNORECASE),
    re.compile(r"^\.netrc$", re.IGNORECASE),
    re.compile(r"^\.npmrc$", re.IGNORECASE),
    re.compile(r"^\.pypirc$", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"credential", re.IGNORECASE),
)
OF_FOLDERS = PATTERNS[:-2]  # the last two are ordinary words too: code below `src/credentials/` is no key
ALLOWED = ".env.example"  # it holds the names of the settings and no values


def named(path: str) -> str:
    """The part of `path`, the file or a folder above it, that has such a name; "" when none has."""
    return _part(path, PATTERNS)


def named_beside_code(path: str, code_endings: frozenset[str]) -> str:
    """The same, but a word in the name closes no file of program code: `CredentialService.java` is a class and no key.
    `code_endings`: those of the programming languages, in small letters and without a dot. Settings and data are none."""
    before, _, ending = path.rpartition(".")
    return _part(path, OF_FOLDERS if before and ending.lower() in code_endings else PATTERNS)


def _part(path: str, of_files: tuple[re.Pattern[str], ...]) -> str:
    *folders, file = path.replace("\\", "/").split("/")
    if file.lower() != ALLOWED and any(pattern.search(file) for pattern in of_files):
        return file
    return next((folder for folder in folders if any(pattern.search(folder) for pattern in OF_FOLDERS)), "")
