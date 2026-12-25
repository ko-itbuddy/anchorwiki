"""How long to wait for a server: as long as it works, not for a fixed time.

A busy computer or a large project makes a healthy server slow. So a wait ends when the server
is gone, when nothing of it has moved for a while, or at an upper limit, and says which it was.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Protocol

from kagkit.ports.lsp import ServerFailed

_WORKING = 0.05  # of one processor: a server that only waits uses less, a starved one still more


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

    @contextmanager
    def asking(self) -> Iterator[None]:
        """For a question inside of the wait. What it costs the server and what comes for it is no sign that the server gets on by
        itself, and the time it takes is not silence."""
        begun, heard, used = time.monotonic(), self._count(), self._used()
        yield
        self._heard += self._count() - heard
        self._cpu += max(0.0, self._used() - used)
        self._moved += time.monotonic() - begun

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
    """Processor time of a server, with the processes it started; None where it cannot be read, as without `psutil`."""
    try:
        import psutil
    except ImportError:
        return None
    try:
        if os.name == "nt":  # a tree; `children` leaves out whoever is older than the server and kept its parent's id
            started = [process.pid, *(child.pid for child in psutil.Process(process.pid).children(recursive=True))]
        else:  # the process group the server was started with
            started = [pid for pid in psutil.pids() if _group(pid) == process.pid]
    except (psutil.Error, OSError):
        return None
    used = []
    for pid in started:
        with suppress(psutil.Error):  # it ended meanwhile, or belongs to somebody else
            times = psutil.Process(pid).cpu_times()
            used.append(times.user + times.system)
    return sum(used) if used else None


def _group(pid: int) -> int | None:
    try:
        return os.getpgid(pid)
    except OSError:  # it ended meanwhile
        return None
