"""The one place that finds a program to start.

The folder that the user has open may come from a stranger. Windows looks for a program there first, and so does
Python (`shutil.which`); on every system an empty or relative entry of PATH leads there too. So a program is started
by its full path, and only from a full folder of PATH. The programs we start look for others in their turn, a server
for its `node` for example: they get a PATH without such entries, and Windows is told to leave the open folder out.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import errno
import ntpath
import os
import posixpath
import stat
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from kagkit.adapters.system.kind import windows_or_here

# The same for a script that sh starts, before it names a program. These lines stand in scripts/anc too.
FULL_FOLDERS = """folders=; rest=$PATH:
while [ "$rest" ]; do case $rest in (/*) folders=$folders:${rest%%:*};; esac; rest=${rest#*:}; done
PATH=${folders#:}; [ "$PATH" ] || PATH=/usr/bin:/bin
"""
_ENDINGS = ".COM;.EXE;.BAT;.CMD"  # when PATHEXT is not set


def on_path(name: str) -> str | None:
    """The full path of a program, None when PATH has none. A name with a folder has to be a full path itself."""
    if os.path.dirname(name) or os.path.splitdrive(name)[0]:
        folders, name = [os.path.dirname(name)], os.path.basename(name)
    else:
        folders = entries(os.environ.get("PATH", os.defpath))
    names = _with_endings(name) if windows_or_here() else [name]
    for folder in filter(is_full, folders):
        for each in names:
            if os.path.isfile(found := os.path.join(folder, each)) and os.access(found, os.X_OK):
                return found
    return None


def real_git(path: str, selected: Callable[[str], str]) -> str:
    """Use the developer tool selected for the macOS system wrapper, when executable."""
    wrapper = PurePosixPath(path)
    if wrapper.parent.as_posix() != "/usr/bin" or not hasattr(os, "uname") or os.uname().sysname != "Darwin":
        return path
    try:
        found = selected(wrapper.name)
        candidate = PurePosixPath(found)
        if found != candidate.as_posix() or candidate.name != wrapper.name or not _developer_install(candidate):
            return path
        for parent in reversed(candidate.parents):
            if not _trusted_mode(Path(parent), stat.S_ISDIR):
                return path
        if _trusted_mode(Path(found), stat.S_ISREG) and os.access(found, os.X_OK):
            return found
    except (OSError, ValueError):
        return path
    return path


def _developer_install(candidate: PurePosixPath) -> bool:
    parts = candidate.parts
    if ".." in parts:
        return False
    return (
        len(parts) > 4 and parts[:4] == ("/", "Library", "Developer", "CommandLineTools")
        or len(parts) > 5 and parts[:2] == ("/", "Applications")
        and parts[2].startswith("Xcode") and parts[2].endswith(".app") and parts[3:5] == ("Contents", "Developer")
    )


_DARWIN_ADMIN_GID = 80
_DARWIN_APPLICATIONS = Path("/Applications")
_ACL_TYPE_EXTENDED = 0x100
_LIBC: Any = False


def _darwin_libc() -> Any:
    global _LIBC
    if _LIBC is False:
        lib = ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libSystem.B.dylib", use_errno=True)
        lib.acl_get_link_np.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.acl_get_link_np.restype = ctypes.c_void_p
        lib.acl_to_text.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ssize_t)]
        lib.acl_to_text.restype = ctypes.c_void_p
        lib.acl_free.argtypes = [ctypes.c_void_p]
        lib.acl_free.restype = ctypes.c_int
        _LIBC = lib
    return _LIBC


def _extended_acl_text(path: Path) -> str | None:
    if sys.platform != "darwin":
        return None
    lib = _darwin_libc()
    ctypes.set_errno(0)
    acl = lib.acl_get_link_np(os.fsencode(path), _ACL_TYPE_EXTENDED)
    if not acl:
        err = ctypes.get_errno()
        if err == errno.ENOENT:
            return None
        raise OSError(err or errno.EINVAL, os.strerror(err) if err else "acl_get_link_np failed", str(path))
    text_ptr = None
    try:
        length = ctypes.c_ssize_t()
        text_ptr = lib.acl_to_text(acl, ctypes.byref(length))
        if not text_ptr:
            raise OSError(ctypes.get_errno() or errno.EINVAL, "acl_to_text failed", str(path))
        return ctypes.string_at(text_ptr, length.value).decode("utf-8", "strict")
    finally:
        if text_ptr:
            lib.acl_free(text_ptr)
        lib.acl_free(acl)


def _no_allow_acl(path: Path) -> bool:
    text = _extended_acl_text(path)
    if text is None:
        return True
    lines = [line for line in text.splitlines() if line]
    if not lines or not lines[0].startswith("!#acl "):
        return False
    return all(len(parts := line.split(":")) >= 6 and parts[4] == "deny" for line in lines[1:])


def _trusted_mode(path: Path, is_kind: Callable[[int], bool]) -> bool:
    info = path.lstat()
    if not is_kind(info.st_mode) or info.st_uid != 0:
        return False
    writable_ok = (info.st_mode & 0o022) == 0 or (
        path == _DARWIN_APPLICATIONS
        and is_kind is stat.S_ISDIR
        and (info.st_mode & 0o002) == 0
        and getattr(info, "st_gid", -1) == _DARWIN_ADMIN_GID
    )
    return writable_ok and _no_allow_acl(path)


def leave_out_the_open_folder(windows: bool | None = None) -> None:
    """For this process and all that it starts."""
    windows = windows_or_here(windows)
    paths = ntpath if windows else posixpath
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"  # read by cmd.exe
    if (path := os.environ.get("PATH")) is not None:
        # An empty PATH would mean the open folder again, and `os.defpath` of Windows names it.
        system = paths.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32") if windows else posixpath.defpath
        os.environ["PATH"] = paths.pathsep.join(folder for folder in entries(path, windows) if is_full(folder, windows)) or system


def entries(path: str, windows: bool | None = None) -> list[str]:
    """The folders that a PATH names."""
    if windows_or_here(windows):
        return [entry.strip('"') for entry in path.split(ntpath.pathsep)]  # cmd.exe takes an entry in quotes as well
    return path.split(posixpath.pathsep)


def is_full(folder: str, windows: bool | None = None) -> bool:
    """Whether it names the same folder whatever folder is open."""
    if windows_or_here(windows):  # `\tools` depends on the drive that is open, `C:tools` on the folder that is open there
        return ntpath.isabs(folder) and bool(ntpath.splitdrive(folder)[0])
    return posixpath.isabs(folder)


def program_file(name: str, windows: bool | None = None) -> str:
    """The name of the file of a program."""
    return f"{name}.exe" if windows_or_here(windows) else name


def python_of(venv: Path, windows: bool | None = None) -> Path:
    """The Python of an environment."""
    return venv / ("Scripts/python.exe" if windows_or_here(windows) else "bin/python")


def _with_endings(name: str) -> list[str]:
    endings = [e for e in os.environ.get("PATHEXT", "").split(";") if e.startswith(".")] or _ENDINGS.split(";")
    if name.lower().endswith(tuple(e.lower() for e in endings)):
        return [name]
    return [name + ending for ending in endings]


leave_out_the_open_folder()
