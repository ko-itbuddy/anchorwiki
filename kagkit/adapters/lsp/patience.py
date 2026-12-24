"""How long to wait for a server: as long as it works, not for a fixed time.

A busy computer or a large project makes a healthy server slow. So a wait ends when the server
is gone, when nothing of it has moved for a while, or at an upper limit, and says which it was.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from kagkit.adapters.on_path import on_path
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
    """Processor time of a server; with the processes it started."""
    if os.name == "nt":
        return _windows_seconds(_kernel(), process.pid)
    if Path("/proc/self/stat").exists():
        return _proc_seconds(Path("/proc"), process.pid, os.sysconf("SC_CLK_TCK"))
    if (ps := on_path("ps")) is None:
        return None
    try:
        done = subprocess.run(
            [ps, "-A", "-o", "pgid=,time="], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return _ps_seconds(done.stdout, process.pid)


def _clock_seconds(clock: str) -> float | None:
    """`1-02:03:04`, `02:03:04`, `3:04.56`; None for anything else."""
    days, dash, rest = clock.rpartition("-")
    parts = rest.split(":")
    try:
        numbers = [int(days) if dash else 0, *(int(p) for p in parts[:-1]), float(parts[-1])]
    except ValueError:
        return None
    return sum(n * size for n, size in zip(numbers[::-1], (1, 60, 3600, 86400) if len(parts) == 3 else (1, 60, 86400))) \
        if len(parts) in (2, 3) else None


def _ps_seconds(listing: str, group: int) -> float | None:
    found = []
    for line in listing.splitlines():
        pgid, _, clock = line.strip().partition(" ")
        if pgid == str(group) and (seconds := _clock_seconds(clock.strip())) is not None:
            found.append(seconds)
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


def _tree(root: int, processes: Mapping[int, tuple[int, int]]) -> set[int]:
    """`root` and everything below it, from process id -> (parent's id, when it was created).

    Windows keeps the parent's id after the parent has ended and gives the id to another process:
    whoever is older than its parent is no child of it.
    """
    found, todo = {root}, [root]
    while todo:
        parent = todo.pop()
        begun = processes.get(parent, (0, 0))[1]
        for pid, (above, created) in processes.items():
            if above == parent and pid not in found and created >= begun:
                found.add(pid)
                todo.append(pid)
    return found


class _Entry(ctypes.Structure):
    """PROCESSENTRY32W, in types of a fixed size: a DWORD of ctypes has 8 bytes outside Windows."""

    _fields_ = [
        ("size", ctypes.c_uint32), ("usage", ctypes.c_uint32), ("pid", ctypes.c_uint32),
        ("heap", ctypes.c_size_t), ("module", ctypes.c_uint32), ("threads", ctypes.c_uint32),
        ("parent", ctypes.c_uint32), ("priority", ctypes.c_int32), ("flags", ctypes.c_uint32),
        ("name", ctypes.c_uint16 * 260),
    ]


_ALL_PROCESSES = 0x2  # TH32CS_SNAPPROCESS
_MAY_ASK = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_NO_SNAPSHOT = ctypes.c_void_p(-1).value  # INVALID_HANDLE_VALUE


def _kernel() -> Any:
    """kernel32 with declared types: without them ctypes cuts a 64-bit handle to 32 bits."""
    handle, number, done, pointer = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.POINTER
    kernel = getattr(ctypes, "WinDLL")("kernel32")
    for name, result, *wanted in (
        ("CreateToolhelp32Snapshot", handle, number, number),
        ("Process32FirstW", done, handle, pointer(_Entry)),
        ("Process32NextW", done, handle, pointer(_Entry)),
        ("OpenProcess", handle, number, done, number),
        ("GetProcessTimes", done, handle, *[pointer(ctypes.c_uint64)] * 4),
        ("CloseHandle", done, handle),
    ):
        function = getattr(kernel, name)
        function.restype, function.argtypes = result, wanted
    return kernel


def _windows_seconds(kernel: Any, root: int) -> float | None:
    """The process and all below it: python.exe of a venv and a .cmd file only start the one that works."""
    snapshot = kernel.CreateToolhelp32Snapshot(_ALL_PROCESSES, 0)
    if snapshot in (None, _NO_SNAPSHOT):
        return None
    parents: dict[int, int] = {}
    entry = _Entry(size=ctypes.sizeof(_Entry))
    try:
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            parents[entry.pid] = entry.parent
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    used: dict[int, float] = {}
    processes: dict[int, tuple[int, int]] = {}
    for pid in _tree(root, {pid: (parent, 0) for pid, parent in parents.items()}):
        handle = kernel.OpenProcess(_MAY_ASK, 0, pid)
        if not handle:
            continue  # it ended meanwhile, or belongs to somebody else
        times = [ctypes.c_uint64() for _ in range(4)]  # created, ended, kernel, user; in 100 ns
        try:
            if kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                processes[pid] = (parents.get(pid, 0), times[0].value)
                used[pid] = (times[2].value + times[3].value) / 10_000_000
        finally:
            kernel.CloseHandle(handle)
    return sum(used[pid] for pid in _tree(root, processes)) if root in used else None
