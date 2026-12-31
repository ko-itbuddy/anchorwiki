"""One line of JSON for each command, on this computer, while somebody looks for a fault.

A line holds names of steps, times, counts and places in this program. It never holds a question, a text, a path, an
address or a command line. A knowledge base is `kb1`, `kb2`: the number stands in a second file, beside a hash that needs
the random value in the same file, so that a line can be shown to others.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gungye_wiki import __version__
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.system.file_lock import take_lock
from gungye_wiki.adapters.system.kind import system_name
from gungye_wiki.domain import steps

VARIABLE = "GUNGYE_WIKI_DEBUG"
LIMIT = 2_000_000  # bytes of one file; the one before it is kept, an older one goes
_PROGRAM = Path(__file__).resolve().parents[2]


def folder() -> Path:
    return default_cache_dir() / "debug"


def files() -> tuple[Path, Path]:
    """The older file and the one that is written now."""
    return folder() / "log.1.jsonl", folder() / "log.jsonl"


class _Counted:
    """An output that is measured: how long, never what."""

    def __init__(self, stream: Any) -> None:
        self._stream, self.length = stream, 0

    def write(self, text: str) -> int:
        self.length += len(text)
        with steps.step("print"):
            return self._stream.write(text)

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


class Steps:
    """The seconds and the number of each step of one command. Steps may lie in each other: the time of the inner one is not
    counted again for the outer one, so in one thread all steps together are never longer than the command."""

    def __init__(self, seconds: Callable[[], float]) -> None:
        self._now = seconds
        self._lock = threading.Lock()
        self._open = threading.local()
        self.took: dict[str, float] = {}
        self.times: dict[str, int] = {}
        self.counts: dict[str, int] = {}
        self.where = ""  # the folder of the knowledge base; whoever writes it down makes a number of it
        self.broke: BaseException | None = None  # the last error that ended a step

    @contextlib.contextmanager
    def of(self, name: str) -> Iterator[None]:
        inner: list[float] = self._open.__dict__.setdefault("inner", [])  # of each open step: what the steps in it took
        inner.append(0.0)
        begun = self._now()
        try:
            yield
        except Exception as exc:
            self.broke = exc
            raise
        finally:
            whole = self._now() - begun
            own = whole - inner.pop()
            if inner:
                inner[-1] += whole
            with self._lock:
                self.took[name] = self.took.get(name, 0.0) + own
                self.times[name] = self.times.get(name, 0) + 1


class Recording:
    code: int | None = None


@contextlib.contextmanager
def recording(command: str) -> Iterator[Recording]:
    """Whatever goes wrong with the log itself changes nothing for the command."""
    taken, mine = Steps(time.monotonic), Recording()
    at, load, before = datetime.now(timezone.utc), _load(), _cpu()
    out, begun = _Counted(sys.stdout), time.monotonic()
    steps.listen(taken)
    failed: BaseException | None = None
    try:
        with contextlib.redirect_stdout(out):  # type: ignore[type-var]
            yield mine
    except BaseException as exc:
        failed = exc
        raise
    finally:
        steps.listen(None)
        total = time.monotonic() - begun
        code = _code(failed) if failed is not None else mine.code
        line: dict[str, Any] = {
            "at": at.isoformat(timespec="milliseconds"), "version": __version__, "command": command, "exit": code,
            "seconds": round(total, 3), "cpu": round(_cpu() - before, 3), "cpu_before": round(before, 3),
            "steps": {name: [round(took, 3), taken.times[name]] for name, took in taken.took.items()},
            "counts": {**taken.counts, "printed": out.length}, "load": load, "cores": os.cpu_count(), "system": system_name(),
        }
        broke = None if isinstance(failed, SystemExit) else failed or taken.broke
        if code and broke is not None:
            line["broke"] = _place(broke)
        with contextlib.suppress(OSError, ValueError):
            _append(line, taken.where)


def _code(failed: BaseException) -> int:
    if isinstance(failed, SystemExit):
        return failed.code if isinstance(failed.code, int) else int(failed.code is not None)
    return 1


def _cpu() -> float:
    """Seconds of work, with those of the programs that this one started and that have ended."""
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


def _load() -> float | None:
    """How many programs wanted to work in the last minute; Windows does not tell."""
    try:
        return round(os.getloadavg()[0], 2)
    except (AttributeError, OSError):
        return None


def _place(exc: BaseException) -> dict[str, str]:
    """The kind of an error and the last line of this program it came through. Its message can hold anything and stays out."""
    for frame in reversed(traceback.extract_tb(exc.__traceback__)):
        with contextlib.suppress(ValueError):
            inside = Path(frame.filename).resolve().relative_to(_PROGRAM)
            if inside.parts[0] in ("gungye_wiki", "scripts"):
                return {"kind": type(exc).__name__, "at": f"{inside.as_posix()}:{frame.lineno}"}
    return {"kind": type(exc).__name__, "at": ""}


def _append(line: dict[str, Any], where: str) -> None:
    place = folder()
    place.parent.mkdir(parents=True, exist_ok=True)
    place.mkdir(mode=0o700, exist_ok=True)
    if is_link(place):
        return
    older, now = files()
    with _private(place / ".lock") as lock:  # closing it unlocks
        take_lock(lock)
        if where:
            line["kb"] = _number(place / "kbs.json", where)
        with contextlib.suppress(FileNotFoundError):
            if now.stat().st_size > LIMIT:
                os.replace(now, older)
        with _private(now) as out:
            out.write((json.dumps(line, ensure_ascii=False) + "\n").encode())


def _private(path: Path) -> Any:
    """Opened to add at its end, and only this user can read it."""
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    return os.fdopen(os.open(path, flags, 0o600), "r+b")


def _number(path: Path, where: str) -> str:
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
        salt, seen = str(known["salt"]), list(known["seen"])
    except (OSError, ValueError, KeyError, TypeError):
        salt, seen = os.urandom(16).hex(), []
    name = hashlib.sha256(f"{salt}\0{where}".encode("utf-8", "surrogatepass")).hexdigest()
    if name not in seen:
        seen.append(name)
        with _private(path) as out:
            out.truncate(0)
            out.write(json.dumps({"salt": salt, "seen": seen}).encode())
    return f"kb{seen.index(name) + 1}"


def read_log() -> list[dict[str, Any]]:
    """Every line that can be read, the oldest first."""
    found = []
    for path in files():
        with contextlib.suppress(FileNotFoundError):
            for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
                with contextlib.suppress(ValueError):
                    if isinstance(line := json.loads(text), dict):
                        found.append(line)
    return found
