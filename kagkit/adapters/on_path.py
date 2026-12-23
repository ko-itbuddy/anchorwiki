"""The one place that finds a program to start.

The folder that the user has open may come from a stranger. Windows looks for a program there first, and so does
Python (`shutil.which`); on every system an empty or relative entry of PATH leads there too. So a program is started
by its full path, and only from a full folder of PATH. The programs we start look for others in their turn, a server
for its `node` for example: they get a PATH without such entries, and Windows is told to leave the open folder out.
"""

from __future__ import annotations

import os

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
        folders = _entries(os.environ.get("PATH", os.defpath))
    names = _with_endings(name) if os.name == "nt" else [name]
    for folder in filter(_is_full, folders):
        for each in names:
            if os.path.isfile(found := os.path.join(folder, each)) and os.access(found, os.X_OK):
                return found
    return None


def leave_out_the_open_folder() -> None:
    """For this process and all that it starts."""
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"  # read by cmd.exe
    if (path := os.environ.get("PATH")) is not None:
        # An empty PATH would mean the open folder again, and `os.defpath` of Windows names it.
        system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32") if os.name == "nt" else os.defpath
        os.environ["PATH"] = os.pathsep.join(filter(_is_full, _entries(path))) or system


def _entries(path: str) -> list[str]:
    # cmd.exe takes an entry in quotes as well.
    return [entry.strip('"') if os.name == "nt" else entry for entry in path.split(os.pathsep)]


def _is_full(folder: str) -> bool:
    # On Windows `\tools` depends on the drive that is open, and `C:tools` on the folder that is open there.
    return os.path.isabs(folder) and (os.name != "nt" or bool(os.path.splitdrive(folder)[0]))


def _with_endings(name: str) -> list[str]:
    endings = [e for e in os.environ.get("PATHEXT", "").split(";") if e.startswith(".")] or _ENDINGS.split(";")
    if name.lower().endswith(tuple(e.lower() for e in endings)):
        return [name]
    return [name + ending for ending in endings]


leave_out_the_open_folder()
