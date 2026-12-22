"""Read a long git output as it comes, and stop git as soon as enough was read."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from kagkit.adapters.vcs.git_env import SAFE_CONFIG, git_env


class Stream:
    def __init__(self, out: IO[bytes]) -> None:
        self.out = out
        self.failed = False


@contextmanager
def git_stream(cwd: Path, args: list[str], given: IO[bytes] | None = None) -> Iterator[Stream]:
    """`failed` is known after the block, and only when the output was read to its end.
    `given` is a file for the standard input of git."""
    with subprocess.Popen(
        ["git", *SAFE_CONFIG, *args], cwd=str(cwd), env=git_env(), stdin=given, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        assert process.stdout is not None
        stream = Stream(process.stdout)
        try:
            yield stream
            at_end = not process.stdout.read(1)
        except BaseException:
            process.kill()
            raise
        if at_end:
            stream.failed = process.wait() != 0
        else:
            process.kill()
