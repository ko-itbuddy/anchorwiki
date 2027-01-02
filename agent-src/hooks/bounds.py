"""What keeps the work of both guards small. A hook that takes 10 seconds is ended, and the call goes on unjudged.

So no text decides how long a guard works: an edit is followed for a few steps only, and a judgment that takes too
long is ended by the guard itself. Runs with Python 3.8, as `plugin_guard.py` does.
"""

from __future__ import annotations

import faulthandler
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

SECONDS = 5.0  # with the start of a child in it; the first Python has to start too, and a computer can be slow
STEPS = 50  # of one change of a kb.toml
TEXT = 100_000  # signs of a kb.toml while it is followed
_WORK = 100_000_000  # places that the patterns of one change may try, roughly
CHILD = "--second-start"
BY_CHILD = not hasattr(signal, "setitimer")  # Windows; a test switches it on elsewhere
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")


class Late(BaseException):
    """No answer in time. No `except Exception` on the way takes it for an ordinary mistake."""


class TooMuch(Exception):
    """An edit that is not followed to its end."""


def in_time(work: Callable[[], Any], args: List[str]) -> Any:
    """What `work` gives, or `Late`. A signal ends a search inside of `re` too; a child is ended by who started it."""
    if CHILD in args:  # should that one be gone, this ends by itself
        faulthandler.dump_traceback_later(SECONDS + 2, exit=True)
        try:
            return work()
        finally:
            faulthandler.cancel_dump_traceback_later()
    if BY_CHILD:
        return work()

    def ring(*_: object) -> None:
        raise Late

    before = signal.signal(signal.SIGALRM, ring)
    signal.setitimer(signal.ITIMER_REAL, SECONDS)
    try:
        return work()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def in_short_time(work: Callable[[], Any], seconds: float = 1.5) -> Any:
    """Best-effort short timer for non-security advisory work on POSIX."""
    if BY_CHILD:
        return work()

    def ring(*_: object) -> None:
        raise Late

    before = signal.signal(signal.SIGALRM, ring)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return work()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def needs_child(args: List[str]) -> bool:
    """Every call does, a short one too: it can name a file that takes long to read. Only an argument says who is the child, so there is never a third one."""
    return BY_CHILD and CHILD not in args


def ask_child(raw: bytes, args: List[str]) -> Tuple[int, bytes, bytes]:
    """Exit code, output and errors of the same guard in a process that can be ended. `Late` when it gives no answer."""
    # The python.exe of a venv only starts another one, which would live on.
    python = getattr(sys, "_base_executable", "") or sys.executable
    line = [python, "-I", "-B", *(["-X", "utf8"] if sys.flags.utf8_mode else []), SCRIPT, *args, CHILD]
    said = []

    def talk() -> None:
        try:
            said.append(child.communicate(raw))
        except (OSError, ValueError):
            pass

    try:
        child = subprocess.Popen(
            line, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        raise Late from None
    talking = threading.Thread(target=talk, daemon=True)  # a pipe that nobody closes holds up this thread only
    talking.start()
    talking.join(SECONDS)
    if not said:
        child.kill()
        talking.join(1)
        child.poll()
        raise Late
    if child.returncode not in (0, 2):
        raise Late
    return (child.returncode, *said[0])


def plain_name(name: str) -> str:
    """The name of the file that is opened by this name. macOS and Windows ignore case; Windows opens the same file when
    dots or spaces follow the name, or `::$DATA`. Where case matters, comparing this only refuses more."""
    return name.partition("::")[0].rstrip(". ").lower()


_DASHES = ("\u2013", "\u2014", "\u2015")  # Windows PowerShell takes each of them for `-`


def powershell_option(word: str) -> str:
    """A word as PowerShell reads it as an option: `-name` for each spelling of what stands in front. Any other word as it is."""
    if word[:1] not in ("-", "/", *_DASHES):
        return word
    rest = word[1:]
    if word[0] != "/" and rest[:1] == word[0]:
        rest = rest[1:]
    return "-" + rest.lower()


def program_name(name: str) -> str:
    """The name of a program or script without its path, as it is compared: other spellings are treated alike."""
    plain = plain_name(name)
    return (plain[:-4] if plain.endswith(".exe") else plain) or name  # `.` is a command too


def is_kb_toml(name: str) -> bool:
    return plain_name(name) == "kb.toml"


def swapped(before: str, old: str, new: str, most: int = -1) -> str:
    """`str.replace`, but `TooMuch` instead of a text that grows without end."""
    times = before.count(old) if most < 0 else min(most, before.count(old))
    if len(before) + times * (len(new) - len(old)) > TEXT:
        raise TooMuch
    return before.replace(old, new, most)


_SPELLINGS = (("old_string", "new_string"), ("TargetContent", "ReplacementContent"), ("Target", "Replacement"))


def commands(given: Dict[str, Any]) -> List[str]:
    """Every command that a shell call may stand for. Which name a program reads is its own affair, so each of them counts."""
    found = []  # type: List[str]
    for name in ("command", "CommandLine", "cmd", "Input"):  # Input: typed into a command that already runs
        value = given.get(name)
        if isinstance(value, list):  # ["bash", "-lc", "..."], or the words of one command
            words = [str(word) for word in value]
            found += [*words[-1:], " ".join(map(shlex.quote, words)), str(value) if words else ""]
        elif value:
            found.append(str(value))
    return [text for text in dict.fromkeys(found) if text]


def readings(given: Dict[str, Any], before: str) -> List[Optional[str]]:
    """The file after each way in which some program may read this call; None for a way whose end cannot be told.

    A program passes over names that it does not know, so no name may decide which way counts: the guards ask all of them.
    """
    found: List[Optional[str]] = []
    for key in ("content", "Content", "CodeContent"):
        if isinstance(given.get(key), str):
            found += [given[key], before + given[key]] if given.get("Append") else [given[key]]
    for edits in (given.get("edits"), given.get("ReplacementChunks"), [given]):
        if edits is None:
            continue
        if not isinstance(edits, list):
            found.append(None)
            continue
        if len(edits) > STEPS:
            raise TooMuch
        for names in _SPELLINGS:
            if any(isinstance(edit, dict) and edit.keys() & set(names) for edit in edits):
                found += [_through(edits, names, most, before) for most in (1, -1)]
    return found


def _through(edits: List[Any], names: Tuple[str, str], most: int, text: str) -> Optional[str]:
    for edit in edits:
        old, new = (edit.get(name) for name in names) if isinstance(edit, dict) else (None, None)
        if not (isinstance(old, str) and isinstance(new, str) and old and old in text):
            return None
        text = swapped(text, old, new, most)
    return text


def followed(before: str, steps: List[Tuple[str, str, bool]]) -> Tuple[str, bool]:
    """(the text after every (pattern, what it puts in, whether the case counts not), whether all of them were run).

    A pattern is run on one line at a time where it cannot see more. One that could try too many places is left out.
    """
    if len(steps) > STEPS:
        raise TooMuch
    work, whole = 0.0, True
    for old, new, small in steps:
        bare = re.sub(r"\\.", "x", old)
        repeats = len(re.findall(r"[*+?}|]", bare))
        parts = [before] if re.search(r"\\[nrsWDR]|\[\^|\(\?|\[:", old) else before.split("\n")
        if len(old) > 300 or len(new) > 300 or repeats > 6 or re.search(r"\)[*+{]", bare):
            whole = False
            continue
        cost = sum((len(part) + 1) * max(len(part) / 2, 4.0) ** repeats for part in parts)
        if work + cost > _WORK:
            whole = False
            continue
        work += cost
        left = [TEXT - len(before)]

        def given(found: "re.Match[str]", new: str = new, left: List[int] = left) -> str:
            text = re.sub(r"[\\$](\d)|\\(.)|&", lambda part: (found[int(part[1])] or "") if part[1] else part[2] or found[0], new)
            left[0] -= len(text) - len(found[0])
            if left[0] < 0:
                raise TooMuch
            return text

        try:
            pattern = re.compile(old.replace("[:space:]", r"\s").replace("[:blank:]", r" \t"), re.MULTILINE | (re.IGNORECASE if small else 0))
            before = "\n".join([pattern.sub(given, part) for part in parts])
        except (re.error, IndexError, RecursionError, OverflowError):
            continue  # not read
    return before, whole
