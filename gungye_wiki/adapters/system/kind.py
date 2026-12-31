"""Questions about the system as a whole, each named by what the caller needs."""

from __future__ import annotations

import os
import platform
import signal
import sys


def windows_or_here(windows: bool | None = None) -> bool:
    """For a rule of this package that takes `windows`: what was given, else what this computer is."""
    return os.name == "nt" if windows is None else windows


def windows_shells(windows: bool | None = None) -> bool:
    """Whether PowerShell, cmd.exe or Git Bash reads a pasted command, and a .cmd file starts a program."""
    return windows_or_here(windows)


def windows_paths() -> bool:
    """Whether a folder here may be written `C:\\...` or `\\\\server\\...`."""
    return windows_or_here()


def system_name() -> str:
    """As the system calls itself, for a report."""
    return platform.system()


def desktop_has_display() -> bool:
    """Whether a native window can try opening a display on this system."""
    return sys.platform in ("darwin", "win32") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def binary_target() -> str:
    """The operating system and architecture names used by binary releases."""
    system = system_name().lower()
    machine = platform.machine().lower()
    if system == "darwin" and machine in {"arm64", "x86_64"}:
        return "macos"
    arch = {"aarch64": "arm64", "amd64": "x86_64"}.get(machine, machine)
    return f"{system}-{arch}"


def has_mac_keychain() -> bool:
    return sys.platform == "darwin"


def has_windows_key_store() -> bool:
    return windows_or_here()


def php_is_without_posix() -> bool:
    """PHP for Windows comes without the extension `posix`."""
    return windows_or_here()


def has_alarm_signal() -> bool:
    """Whether a signal can tell that a time is over."""
    return hasattr(signal, "setitimer")
