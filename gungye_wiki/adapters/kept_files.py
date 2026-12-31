"""The one reader for the files of a wiki folder whose text a command takes over: into an answer, or into the file that it writes anew.

A wiki may come from somebody else. So nothing on the way from its folder to the file may be a link, the file has to be a regular one,
and no more than `MOST_KEPT_BYTES` are read."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from gungye_wiki.adapters.system.any_link import is_link

MOST_KEPT_BYTES = 16 * 1024 * 1024


def read_kept(folder: Path, name: str, most: int = MOST_KEPT_BYTES) -> str:
    """The text of the file `name` below `folder`, with `\\n` as line end. FileNotFoundError where there is none; ValueError where it
    is not read."""
    at = Path(folder)
    for part in Path(name).parts:
        at = at / part
        if is_link(at):
            raise ValueError(f"{at} is a link; this file of a wiki has to be a file of its own, so it is not read")
    if not stat.S_ISREG(os.lstat(at).st_mode):
        raise ValueError(f"{at} is no regular file, so it is not read")
    # a link or a named pipe may take the place of the file meanwhile
    handle = os.open(at, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(handle, "rb") as opened:
        if not stat.S_ISREG(os.fstat(opened.fileno()).st_mode):
            raise ValueError(f"{at} is no regular file, so it is not read")
        data = opened.read(most + 1)
    if len(data) > most:
        raise ValueError(f"{at} has more than {most} bytes, so it is not read")
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
