"""Folders that a git repository lies in: remove one on every system, and put the dumps of a KB into one."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path


def keep_dumps_in_git(kb: Path) -> None:
    """Then a write that waits in this KB is known to be of this machine, and is finished without a question."""
    for args in (["init", "-q"], ["add", "-f", "--", "dumps"]):
        subprocess.run(["git", *args], cwd=str(kb), check=True, capture_output=True)


def remove_tree(folder: Path) -> None:
    """shutil.rmtree, also for read-only files: git writes its objects so, and Windows deletes no such file."""

    def make_writable(function: object, path: str, _: object) -> None:
        if function not in (os.unlink, os.rmdir) or not isinstance(sys.exc_info()[1], PermissionError):
            raise  # noqa: PLE0704 - rmtree calls this while it handles the error
        os.chmod(path, stat.S_IWRITE)
        function(path)

    if sys.version_info >= (3, 12):
        shutil.rmtree(folder, onexc=make_writable)
    else:
        shutil.rmtree(folder, onerror=make_writable)
