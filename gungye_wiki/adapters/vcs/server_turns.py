"""How all sessions of this user on this computer ask git servers together.

- At most `GUNGYE_WIKI_GIT_AT_ONCE` git commands ask a server at the same time.
- A server that refuses, or takes a question and gives no answer, is left alone for a while.
- Sessions that wait for the same question share one answer, but only one whose asking began after they came: who
  pushes and then asks must see the push.

Everything lies in the cache folder. A lock is the operating system's, so a killed command holds nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.system.file_lock import try_lock
from gungye_wiki.domain.git_address import SCHEMES, parts_of
from gungye_wiki.domain.signs import is_number
from gungye_wiki.domain.steps import in_step, step

LIMIT = "GUNGYE_WIKI_GIT_AT_ONCE"
WAIT = 120.0  # seconds: as long as a git command may take that asks for new commits
_AT_ONCE = 6  # more could be refused by a git server
_REFUSED, _FIRST, _LONGEST, _DAY = 600.0, 30.0, 600.0, 86_400.0
_TRACE = re.compile(r"\d\d:\d\d:\d\d\.\d{6} \S+:\d+ ")
_RECEIVED = "<= Recv header: "
_SENT = "=> Send header"
_said: set[str] = set()
_saying = threading.Lock()

Answer = subprocess.CompletedProcess[str]
Git = Callable[[dict[str, str]], Answer]


class _Late(Exception):
    """A turn did not come in time."""


def at_once() -> int:
    given = os.environ.get(LIMIT, "")
    if is_number(given, 2) and not given.startswith("0"):
        return int(given)
    if given:
        _note(f"{LIMIT} is not a number from 1 to 99, so {_AT_ONCE} is used")
    return _AT_ONCE


def server_of(address: str) -> str:
    """The server an address names, "" for a folder of this computer."""
    scheme, web, rest = address.partition("://")
    if web:
        return rest.partition("/")[0].rpartition("@")[2].lower() if scheme.lower() in SCHEMES else ""
    found = parts_of(address)
    return found.host.lower() if found and len(found.host) > 1 else ""  # one letter is a drive of Windows


def ask_server(address: str, asker: str, args: list[str], git: Git) -> Answer:
    """Starts git when it is this command's turn. What keeps it from starting comes back as a failure of git."""
    server = server_of(address)
    if not server:
        return git({})
    until, asked = time.monotonic() + WAIT, False

    def once(more: dict[str, str]) -> Answer:
        nonlocal asked
        asked = True
        return git(more)

    try:
        folder = _folder()
        if args[0] != "ls-remote":
            return _in_a_place(folder, server, address, args, once, until)
        return _shared(folder, server, address, asker, args, once, until)
    except OSError as exc:
        if asked:  # it is git itself that could not start
            raise
        _alone_note(exc)
        return _start(None, server, address, args, git)
    except _Late:
        return _failed(args, f"{server} was not asked: for {WAIT:.0f} s other commands on this computer were asking git servers. Try again")


@contextmanager
def alone(what: str) -> Iterator[None]:
    """One session at a time, e.g. to fetch into one clone. After the longest wait it goes on without the turn."""
    until, handle = time.monotonic() + WAIT, None
    try:
        handle = (_folder() / f"{_digest('alone', what)}.lock").open("a+b")
        _wait_for(handle, until)
    except OSError:
        pass
    try:
        yield
    finally:
        if handle:
            handle.close()


def _shared(folder: Path, server: str, address: str, asker: str, args: list[str], git: Git, until: float) -> Answer:
    name = _digest(address, asker, *args)
    file = folder / f"{name}.json"
    came = _number(_read(file), "began")  # counted, not timed: the clock of a computer can be set back
    with _turn(folder / f"{name}.lock", until):
        kept = _read(file)
        if _number(kept, "ended") > came and isinstance(kept.get("out"), str):
            return subprocess.CompletedProcess(args, 0, kept["out"], "")
        mine = max(came, _number(kept, "began")) + 1

        told = True

        def begin(more: dict[str, str]) -> Answer:
            nonlocal told
            try:
                _write(file, {"began": mine})
            except OSError as exc:
                told = False
                _alone_note(exc)
            return git(more)

        answer = _in_a_place(folder, server, address, args, begin, until)
        if told and answer.returncode == 0:  # who came in the meantime could not see an asking that was not told
            try:
                _write(file, {"began": mine, "ended": mine, "out": answer.stdout})
            except OSError as exc:
                _alone_note(exc)
        return answer


def _in_a_place(folder: Path, server: str, address: str, args: list[str], git: Git, until: float) -> Answer:
    if told := _left_alone(folder, server):
        return _failed(args, told)
    with _place(folder, until):
        if told := _left_alone(folder, server):  # it refused somebody else in the meantime
            return _failed(args, told)
        return _start(folder, server, address, args, git)


def _nameless(text: str) -> str:
    """Addresses without the user name and password they may hold."""
    return re.sub(r"(\w://)[^/@\s'\"]*@", r"\1", text)


def _start(folder: Path | None, server: str, address: str, args: list[str], git: Git) -> Answer:
    # Only this trace of git tells how long to wait. It goes to stderr, which stays in memory, because it also shows the
    # user name and password of an address.
    web = address.startswith("http")
    try:
        answer = git({"GIT_TRACE_CURL": "2", "GIT_TRACE_CURL_NO_DATA": "1", "GIT_TRACE_REDACT": "1"} if web else {})
    except subprocess.TimeoutExpired as exc:
        said = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else exc.stderr or ""
        exc.stdout = exc.stderr = None
        exc.cmd = [_nameless(part) for part in args]  # the words of the error show it
        if folder and (not web or _SENT in said):
            _leave_alone(folder, server, "gave no answer", None, _FIRST)
        raise
    lines = answer.stderr.splitlines(keepends=True)
    answer.stderr = _nameless("".join(line for line in lines if not _TRACE.search(line)))
    if folder is None:
        return answer
    if answer.returncode == 0:
        _answered(folder, server)
        return answer
    status, after = 0, None
    for line in lines:
        name, _, value = line.partition(_RECEIVED)[2].partition(":")
        if name.startswith("HTTP/"):
            code = name.split()[1:2]
            status, after = int(code[0]) if code and is_number(code[0], 3) else 0, None
        elif name.lower() == "retry-after":
            after = _seconds(value.strip())
    if status == 429 or status >= 500:
        _leave_alone(folder, server, f"answered HTTP {status}", after, _REFUSED if status == 429 else _FIRST)
    elif web and not status and any(_SENT in line for line in lines):
        _leave_alone(folder, server, "gave no answer", None, _FIRST)
    return answer


def _seconds(value: str) -> float | None:
    """`Retry-After` is a number of seconds or a date."""
    import email.utils

    if is_number(value, 9):
        return min(float(value), _DAY)
    try:
        return min(max(email.utils.parsedate_to_datetime(value).timestamp() - time.time(), 0.0), _DAY)
    except (ValueError, TypeError, OverflowError):
        return None


def _left_alone(folder: Path, server: str) -> str:
    kept = _read(_pause_file(folder, server))
    until = _number(kept, "until")
    if not 0 < until - time.time() <= _DAY:
        return ""
    clock = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(until + 1))
    return f"{server} {kept.get('why', 'refused')} and is not asked again before {clock}"


def _leave_alone(folder: Path, server: str, why: str, after: float | None, first: float) -> None:
    file = _pause_file(folder, server)
    try:
        with _turn(file.with_suffix(".lock"), time.monotonic() + 5):
            kept, now = _read(file), time.time()
            until, failures = _number(kept, "until"), int(_number(kept, "failures"))
            if not 0 < until - now <= _DAY:  # else the question was under way already when another one failed: that counts once
                until, failures = 0, min(failures + 1, 20)
            wait = min(first * 2 ** (max(failures, 1) - 1), _LONGEST) if after is None else after
            _write(file, {"until": max(until, now + wait), "failures": failures, "why": why})
    except (_Late, OSError):
        pass


def _answered(folder: Path, server: str) -> None:
    file = _pause_file(folder, server)
    if file.exists() and not _left_alone(folder, server):  # an answer to an older question does not end a pause
        with contextlib.suppress(OSError):
            file.unlink()


@contextmanager
def _turn(file: Path, until: float) -> Iterator[None]:
    with file.open("a+b") as handle:
        if not _wait_for(handle, until):
            raise _Late
        yield


@in_step("turn")
def _wait_for(handle: IO[bytes], until: float) -> bool:
    while not try_lock(handle):
        if time.monotonic() > until:
            return False
        time.sleep(0.05)
    return True


@contextmanager
def _place(folder: Path, until: float) -> Iterator[None]:
    while True:
        for number in range(at_once()):
            with (folder / f"place-{number + 1}.lock").open("a+b") as handle:
                if try_lock(handle):
                    yield
                    return
        if time.monotonic() > until:
            raise _Late
        with step("turn"):
            time.sleep(0.05)


def _folder() -> Path:
    folder = default_cache_dir() / "git-servers"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder):  # says whether it can be written, on every system
        return folder


def _pause_file(folder: Path, server: str) -> Path:
    return folder / f"pause-{_digest(server)}.json"


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogateescape")).hexdigest()[:32]


def _read(file: Path) -> dict[str, Any]:
    try:
        kept = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


def _number(kept: dict[str, Any], key: str) -> float:
    value = kept.get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _write(file: Path, what: dict[str, Any]) -> None:
    handle, fresh = tempfile.mkstemp(prefix="new-", dir=file.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(what, out)
        os.replace(fresh, file)
    except OSError:
        Path(fresh).unlink(missing_ok=True)
        raise


def _failed(args: list[str], why: str) -> Answer:
    return subprocess.CompletedProcess(args, 128, "", why)


def _alone_note(exc: OSError) -> None:
    _note(f"the cache folder cannot be used ({exc.strerror}), so this command counts its questions to git servers alone")


def _note(text: str) -> None:
    with _saying:
        if text not in _said:
            _said.add(text)
            print(f"NOTE {text}", file=sys.stderr, flush=True)
