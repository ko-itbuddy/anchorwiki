"""A command of the program, run inside the test program as if in a new process of its own.

Starting Python and reading the program's modules costs far more than most commands do. `run` calls `main()` of the
script here instead, with what a new process would have: its own arguments and environment, output of its own, and
nothing left over from an earlier command. GUNGYE_WIKI_TESTS_OWN_PROCESS=1 starts every command as a process again.
"""

from __future__ import annotations

import contextlib
import contextvars
import importlib
import io
import os
import subprocess
import sys
import tempfile
import threading
import warnings
from collections.abc import Iterator
from pathlib import Path

from tests import TELLS_WHERE

ROOT = Path(__file__).resolve().parents[1]
# record.py in a process of its own, without the refusal of bare rows, as tests/__init__.py has it in this one.
RECORD_BARE = ("import sys\nfrom pathlib import Path\nsys.argv.pop(0)\nsys.path[0] = str(Path(sys.argv[0]).parents[1])\n"
               "from scripts import record\nrecord._not_linked = lambda *_: ({}, 0)\nraise SystemExit(record.main())")
OWN_PROCESS = "GUNGYE_WIKI_TESTS_OWN_PROCESS"
# They look at their arguments as soon as they are read, or are what another program starts (a hook).
ALWAYS_OWN_PROCESS = frozenset({"gye", "doctor", "push_check"})

# Everything that lives as long as a program and that the program changes: each command finds it empty.
# tests/test_in_program.py looks for one that is missing here. The `functools` caches are found by themselves.
CONTAINERS = (
    "gungye_wiki.adapters.cache.passing_folder._held",
    "gungye_wiki.adapters.state_lock._CLOSED",
    "gungye_wiki.adapters.store.subtypes._VOCAB_CACHE",
    "gungye_wiki.adapters.vcs.annex_fill.WHY_LEFT",
    "gungye_wiki.adapters.vcs.annex_fill.READ_INSTEAD",
    "gungye_wiki.adapters.vcs.git_env._PROGRAMS_OF_GIT",
    "gungye_wiki.adapters.vcs.inside._TOLD",
    "gungye_wiki.adapters.system.names_here._NOT_HELD",
    "gungye_wiki.adapters.vcs.server_turns._said",
    "gungye_wiki.adapters.vcs.settings_files._ORIGINS",
    "gungye_wiki.domain.now_reading._watchers",
    "scripts._wiring._SNAPSHOTTERS",
)
GIVEN_ONCE = {"gungye_wiki.domain.markdown._reader"}  # set when the adapters are imported, the same for every command
VALUES = {"gungye_wiki.domain.steps._listening": None, "scripts._wiring._told_readers_updated": False}
THREAD_LOCALS = ("gungye_wiki.adapters.codec.units._OPEN", "gungye_wiki.adapters.state_lock._HELD")
# A command runs in a context of its own, so every `ContextVar` has its first value.
CONTEXT_VARS = (
    "gungye_wiki.adapters.store.one_opening._COMMAND", "gungye_wiki.adapters.vcs.git_facts._FACTS", "gungye_wiki.adapters.vcs.git_facts._PROVEN",
)


def needs_own_process(script: str) -> bool:
    """Also while another thread works: the output and the environment belong to the whole program."""
    return (
        os.environ.get(OWN_PROCESS) == "1"
        or script in ALWAYS_OWN_PROCESS
        or threading.current_thread() is not threading.main_thread()
        or any(thread is not threading.current_thread() and thread.name != TELLS_WHERE for thread in threading.enumerate())
    )


def start(
    script: str, args: list[str], env: dict[str, str] | None = None, *, cwd: Path | None = None, own_process: bool = False,
) -> subprocess.CompletedProcess[str]:
    """What `python scripts/<script>.py <args>` gives, with `env` added to the environment and started in `cwd`."""
    script = script.removesuffix(".py")
    command = [str(ROOT / "scripts" / f"{script}.py"), *args]
    if own_process or needs_own_process(script):
        program = ["-c", RECORD_BARE] if script == "record" else []
        return subprocess.run(
            [sys.executable, *program, *command], env={**os.environ, **(env or {})}, cwd=cwd,
            capture_output=True, text=True, encoding="utf-8",
        )
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with _output_into(out.fileno(), err.fileno()), _process_state(command, env or {}, cwd), _as_new_program():
            with warnings.catch_warnings():  # a warning is said again, as in a new process
                code = contextvars.Context().run(_exit_code_of, script)
        said = []
        for file in (out, err):
            file.seek(0)
            said.append(io.TextIOWrapper(io.BytesIO(file.read()), encoding="utf-8").read())
    return subprocess.CompletedProcess([sys.executable, *command], code, *said)


def _exit_code_of(script: str) -> int:
    try:
        try:
            raise SystemExit(importlib.import_module(f"scripts.{script}").main())
        except SystemExit as stop:
            if stop.code is None or isinstance(stop.code, int):
                return (stop.code or 0) & 0xFF
            print(stop.code, file=sys.stderr)
            return 1
    except Exception as exc:  # what ends a process: the hook of the program says it
        sys.excepthook(type(exc), exc, exc.__traceback__.tb_next)
        return 1


@contextlib.contextmanager
def _output_into(out: int, err: int) -> Iterator[None]:
    """Both outputs go into the two files, also what a program started by the command writes."""
    streams = sys.stdout, sys.stderr
    for stream in streams:
        stream.flush()
    kept = os.dup(1), os.dup(2)
    try:
        os.dup2(out, 1)
        os.dup2(err, 2)
        sys.stdout, sys.stderr = (open(fd, "w", encoding="utf-8", errors="replace", closefd=False) for fd in (1, 2))
        yield
    finally:
        for stream in (sys.stdout, sys.stderr):
            if stream not in streams:
                stream.close()
        sys.stdout, sys.stderr = streams
        for fd, before in zip((1, 2), kept):
            os.dup2(before, fd)
            os.close(before)


@contextlib.contextmanager
def _process_state(command: list[str], env: dict[str, str], cwd: Path | None) -> Iterator[None]:
    """What a command may change of its process is put back afterwards."""
    environment, folder, argv, path = dict(os.environ), os.getcwd(), sys.argv, list(sys.path)
    hook, temporary = sys.excepthook, tempfile.tempdir
    try:
        os.environ.update(env)
        if cwd:
            os.chdir(cwd)
        sys.argv, sys.excepthook, tempfile.tempdir = command, sys.__excepthook__, None
        yield
    finally:
        os.environ.clear()
        os.environ.update(environment)
        os.chdir(folder)
        sys.argv, sys.path[:], sys.excepthook, tempfile.tempdir = argv, path, hook, temporary


def _split(name: str) -> tuple[object, str]:
    module, _, attribute = name.rpartition(".")
    return importlib.import_module(module), attribute


def _clear_caches() -> None:
    for name, module in list(sys.modules.items()):
        if name.partition(".")[0] not in ("gungye_wiki", "scripts"):
            continue
        for value in list(vars(module).values()):
            members = vars(value).values() if isinstance(value, type) else (value,)
            for member in members:
                member = getattr(member, "__func__", member) if isinstance(member, staticmethod) else member
                if type(member).__name__ == "_lru_cache_wrapper":
                    member.cache_clear()


@contextlib.contextmanager
def _as_new_program() -> Iterator[None]:
    """Sets aside what the test program holds, and ends the command as the end of a process would."""
    _clear_caches()
    held = [getattr(*_split(name)) for name in CONTAINERS]
    aside = [kept.copy() for kept in held]
    for kept in held:
        kept.clear()
    values = {name: getattr(*_split(name)) for name in VALUES}
    for name, first in VALUES.items():
        setattr(*_split(name), first)
    local = [(made, dict(vars(made))) for made in (getattr(*_split(name)) for name in THREAD_LOCALS)]
    for made, _ in local:
        vars(made).clear()
    try:
        yield
    finally:
        try:
            _end_of_process()
        finally:
            for kept, before in zip(held, aside):
                kept.clear()
                (kept.extend if isinstance(kept, list) else kept.update)(before)
            for name, before in values.items():
                setattr(*_split(name), before)
            for made, before in local:
                vars(made).clear()
                vars(made).update(before)
            _clear_caches()


def _end_of_process() -> None:
    """What `atexit` and the system do: snapshots are removed, and files that are still locked are closed."""
    importlib.import_module("scripts._wiring").close_snapshots()
    for file, _ready in importlib.import_module("gungye_wiki.adapters.cache.passing_folder")._held.values():
        file.close()
