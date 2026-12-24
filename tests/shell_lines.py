"""The arguments of a command that the program printed, as the shell reads them that it is written for."""

from __future__ import annotations

import os
import re
import shlex


def words_of(command: str) -> list[str]:
    """On Windows that is PowerShell, where a backslash is a letter."""
    if os.name != "nt":
        return shlex.split(command)
    found = re.findall(r"""'((?:[^']|'')+)'|"([^"$`]+)"|([^\s'"]+)""", command)
    return [single.replace("''", "'") or double or bare for single, double, bare in found]
