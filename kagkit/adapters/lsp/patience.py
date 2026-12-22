"""How long to wait for a server: as long as it works, not for a fixed time.

A busy computer or a large project makes a healthy server slow. So a wait ends when the server
is gone, when nothing of it has moved for a while, or at an upper limit, and says which it was.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from kagkit.ports.lsp import ServerFailed

_WORKING = 0.05  # of one processor: a server that only waits uses less, a starved one still more
_CLOCK = re.compile(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Patience:
    quiet: float = 60.0  # seconds in which nothing moved
    most: float = 900.0  # seconds for one wait, however busy the server is


class Watched(Protocol):
    @property
    def dead(self) -> str: ...  # why it is gone, "" while it runs

    @property
    def heard(self) -> int: ...  # what it sent without being asked

    def cpu_seconds(self) -> float | None: ...  # None where that cannot be read


class Watch:
    """One wait. `look` returns while waiting on makes sense and raises ServerFailed when it does not."""

    def __init__(self, servers: Sequence[Watched], patience: Patience, missing: str) -> None:
        self._servers, self._patience, self._missing = servers, patience, missing
        self._begun = self._moved = self._measured = time.monotonic()
        self._heard = self._count()
        self._cpu = self._used()
        self._most_seen = 0

    def pause(self) -> float:
        """Seconds until the next look; longer the longer it takes, so that asking is not the work we see."""
        waited = time.monotonic() - self._begun
        return min(max(0.05, waited / 20), 2.0, self._patience.quiet / 5)

    def look(self, seen: int = 0) -> None:
        """`seen` is the length of what it has listed so far."""
        for server in self._servers:
            if server.dead:
                raise ServerFailed(server.dead)
        now = time.monotonic()
        heard = self._count()
        if heard != self._heard or seen > self._most_seen:
            self._heard, self._most_seen, self._moved = heard, max(seen, self._most_seen), now
        if now - self._measured >= self._patience.quiet / 10:
            self._measured, used = now, self._used()
            if used < self._cpu:  # a child that ended took its time with it
                self._cpu = used
            elif used - self._cpu >= _WORKING * self._patience.quiet:
                self._cpu, self._moved = used, now
        if now - self._begun >= self._patience.most:
            raise ServerFailed(
                f"{self._missing}: still working after {self._patience.most:g} s, the upper limit; "
                "run it again when the computer is less busy")
        if now - self._moved >= self._patience.quiet:
            raise ServerFailed(
                f"{self._missing}: nothing moved for {self._patience.quiet:g} s; "
                "run it again, and if it stays silent, check the server with `anc doctor`")

    def _count(self) -> int:
        return sum(server.heard for server in self._servers)

    def _used(self) -> float:
        return sum(server.cpu_seconds() or 0.0 for server in self._servers)


def cpu_seconds(process: subprocess.Popen[bytes]) -> float | None:
    """Processor time of a server; with the processes it started, except on Windows."""
    if os.name == "nt":
        return _windows_seconds(int(getattr(process, "_handle")))
    if Path("/proc/self/stat").exists():
        return _proc_seconds(Path("/proc"), process.pid, os.sysconf("SC_CLK_TCK"))
    try:
        done = subprocess.run(
            ["ps", "-A", "-o", "pgid=,time="], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return _ps_seconds(done.stdout, process.pid)


def _ps_seconds(listing: str, group: int) -> float | None:
    found = []
    for line in listing.splitlines():
        pgid, _, clock = line.strip().partition(" ")
        if pgid == str(group) and (match := _CLOCK.fullmatch(clock.strip())):
            days, hours, minutes, seconds = match.groups(default="0")
            found.append(int(days) * 86400 + int(hours) * 3600 + int(minutes) * 60 + float(seconds))
    return sum(found) if found else None


def _proc_seconds(folder: Path, group: int, ticks: int) -> float | None:
    found = []
    for stat in folder.glob("[0-9]*/stat"):
        try:
            fields = stat.read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()
        except OSError:
            continue  # it ended meanwhile
        if len(fields) > 12 and fields[2] == str(group):
            found.append((int(fields[11]) + int(fields[12])) / ticks)
    return sum(found) if found else None


def _windows_seconds(handle: int) -> float | None:
    import ctypes

    times = [ctypes.c_ulonglong() for _ in range(4)]  # created, ended, kernel, user; in 100 ns
    kernel = getattr(ctypes, "windll").kernel32
    if not kernel.GetProcessTimes(ctypes.c_void_p(handle), *(ctypes.byref(t) for t in times)):
        return None
    return (times[2].value + times[3].value) / 10_000_000
