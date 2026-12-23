"""Every check of one commit on this computer, as CI would run them: `uv run python tests/verify.py [COMMIT]`.

Two fresh clones of the commit, so nothing uncommitted takes part: the tests run in one, the checks of
.github/actions/verify/action.yml in the other. Git sees no settings of the user. Every test file is a
process of its own and slow files are split. Nothing stops at the first failure; the last line sums up.
To stop it, press Ctrl-C or end the process id of its first line: it ends what it started itself.
`--no-tests` leaves the tests out, for a change of text alone.
`--record DIR` writes down that this commit passed whole on this system, for scripts/check_release.py.

`--files test_guard test_peers` runs only these test files and no checks. Without a COMMIT it takes the
work folder as it is now, with what is not committed, as a copy: you can go on editing meanwhile.

Clones, environments, caches and temporary files lie in one folder that is removed at the end, whatever
the result. Only the logs of failed jobs are kept, in one place that the next run clears.

Exit codes: 0 all passed, 1 something failed, 2 it could not run. It does not start inside itself.
It does not run on Windows: there the jobs of ci.yml do this work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from kagkit.adapters.cache._paths import default_cache_dir  # noqa: E402
from kagkit.adapters.projection.plugin_proj import REPO_URL  # noqa: E402
from scripts.check_release import SYSTEMS, CannotStart, record_file, write_record  # noqa: E402
from shard import SECONDS, weight  # noqa: E402

SPLIT_OVER = 40.0  # seconds in shard_seconds.json; a longer file becomes parts of about this length
LIMIT = 1800  # seconds for one job, so that a hanging one ends too
MARKER = "anchorwiki-verify.json"  # in the folder of a run: which folder, and the process it belongs to
KEPT = 200_000  # bytes of a failed log, from its end
RUNS = "ANCHORWIKI_SCRIPT_RUNS"  # set for all that a script of ours starts, see docs/maintainers/scripts.md
CHOSEN_JOBS = 3  # chosen tests run while others work on the same computer

_LIST = """
import json, sys, unittest
def ids(suite):
    for x in suite:
        yield from ids(x) if isinstance(x, unittest.TestSuite) else [x.id()]
print(json.dumps({f: sorted(ids(unittest.TestLoader().discover("tests", pattern=f))) for f in sys.argv[1:]}))
"""


class CannotRun(Exception):
    pass


def new_folder() -> Path:
    folder = Path(tempfile.mkdtemp(prefix="anchorwiki-verify-")).resolve()
    (folder / MARKER).write_text(json.dumps({"folder": str(folder), "process": os.getpid()}), encoding="utf-8")
    return folder


def remove(folder: Path) -> None:
    """The marker goes last: what cannot be removed now is still known to the next run."""
    for entry in folder.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            if entry.name != MARKER:
                entry.unlink(missing_ok=True)
            continue
        shutil.rmtree(entry, ignore_errors=True)
        if entry.exists():  # a test took the rights from a folder and was ended before it gave them back
            for place, folders, _ in os.walk(entry):
                for name in folders:
                    if not os.path.islink(os.path.join(place, name)):
                        os.chmod(os.path.join(place, name), 0o700)
            shutil.rmtree(entry, ignore_errors=True)
    if [entry.name for entry in folder.iterdir()] == [MARKER]:
        shutil.rmtree(folder, ignore_errors=True)


def clear_left_behind(place: Path) -> list[Path]:
    """Remove the folders of runs that were ended by force: those whose marker names the folder itself
    and a process that is gone. A name alone says nothing about whose a folder is."""
    cleared = []
    for marker in sorted(place.glob(f"*/{MARKER}")):
        folder = marker.parent
        try:
            said = json.loads(marker.read_text(encoding="utf-8"))
            ours = (not folder.is_symlink() and not marker.is_symlink() and folder.stat().st_uid == os.getuid()
                    and said["folder"] == str(folder.resolve()) and not _runs(int(said["process"])))
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            continue
        if ours:
            remove(folder)
            cleared.append(folder)
    return cleared


def _runs(process: int) -> bool:
    try:
        os.kill(process, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def keep_logs(failed: list[Path], chosen: bool = False) -> Path:
    """The end of each failed log, in the place where those of the run before were.

    Runs of chosen files have a place for each work folder: several people or agents start them side by side."""
    place = default_cache_dir() / "verify-logs"
    if chosen:
        place = default_cache_dir() / "verify-chosen-logs" / hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    for old in place.glob("*.log"):
        old.unlink(missing_ok=True)
    for log in failed:
        place.mkdir(parents=True, exist_ok=True)
        with log.open("rb") as whole:
            whole.seek(max(0, log.stat().st_size - KEPT))
            (place / log.name).write_bytes(whole.read())
    return place


class Processes:
    """The jobs that run now, so that they can be ended by their ids and nothing else is."""

    def __init__(self) -> None:
        self._lock, self._running, self._stopped = threading.Lock(), set(), False

    def run(self, command: list[str], cwd: Path, env: dict[str, str], log: Path, limit: float = LIMIT) -> int:
        with log.open("ab") as out:
            with self._lock:
                if self._stopped:
                    return 130
                process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
                self._running.add(process)
            try:
                return process.wait(limit)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                out.write(f"\nstopped after {limit:.0f} s\n".encode())
                return 124
            finally:
                with self._lock:
                    self._running.discard(process)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for process in self._running:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)


def ci_checks(action: str) -> list[str]:
    """The commands of the check steps in action.yml, in their order."""
    return re.findall(r"^\s+uv run (scripts/\S+\.py.*?)\s*$", action, re.M)


def plan(names: dict[str, list[str]], seconds: dict[str, float]) -> list[tuple[str, list[str]]]:
    """(file, its tests) for each job, the longest first; no tests named means the whole file."""
    jobs: list[tuple[float, str, list[str]]] = []
    for file, tests in names.items():
        took = seconds[file]
        parts = min(math.ceil(took / SPLIT_OVER), len(tests))
        if parts < 2 or len(set(tests)) != len(tests):
            jobs.append((took, file, []))
        else:
            jobs += [(took / parts, file, tests[i::parts]) for i in range(parts)]
    return [(file, tests) for _, file, tests in sorted(jobs, key=lambda j: -j[0])]


def private_words(path: Path, repository: Path) -> list[re.Pattern[str]]:
    if path.resolve().is_relative_to(repository.resolve()):
        raise CannotRun("the list of private words lies in the repository; keep it outside")
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
        found = [re.compile(line, re.I) for line in lines if line and not line.startswith("#")]
    except (OSError, UnicodeDecodeError, re.error):
        raise CannotRun("the list of private words cannot be read (one regular expression on each line)") from None
    if not found:
        raise CannotRun("the list of private words is empty")
    return found


def places_with(words: list[re.Pattern[str]], diff: str, commits: str, messages: str) -> tuple[list[str], int]:
    """Where such a word stands, never the word; and how many added lines the whole change has.

    `diff` is the whole change, `commits` the diff of each commit: a line that a later commit took
    away again is published with the history all the same.
    """
    def found(text: str) -> bool:
        return any(w.search(text) for w in words)

    now = list(_added(diff))
    where = [place for _, place, text in now if found(text)]
    where += [f"{place} in commit {commit}" for commit, place, text in _added(commits) if found(text) and place not in where]
    commit = "?"
    for text in messages.split("\n"):
        if text.startswith("\x1e"):
            commit = text[1:]
        elif found(text):
            where.append(f"message of {commit}")
    return list(dict.fromkeys(where)), sum(place != "a file name" for _, place, _ in now)


def _added(diff: str) -> Iterator[tuple[str, str, str]]:
    """(commit, place, text) of each added line and each new name of a file.

    In the diff of a merge (`git log -c`) every line begins with one sign for each parent. A line that
    is new against all of them was written while merging and stands in no other commit.
    """
    commit, name, line, parents = "", "?", 0, 0
    for text in diff.split("\n"):
        if text.startswith("\x1e"):
            commit, parents = text[1:], 0
        elif text.startswith("diff --"):
            parents = 0
        elif not parents and (named := re.match(r"(?:\+\+\+ (?:b/)?|rename to |Binary files .* and b/)(.*)", text)):
            name = named.group(1)
            yield commit, "a file name", name
        elif hunk := re.match(r"(@@+) .*?\+(\d+)", text):
            parents, line = len(hunk.group(1)) - 1, int(hunk.group(2)) - 1
        elif parents and text[:1] in ("+", "-", " ") and "-" not in text[:parents]:
            line += 1
            if text[:parents] == "+" * parents:
                yield commit, f"{name}:{line}", text[parents:]


def _ask(command: list[str], cwd: Path, env: dict[str, str]) -> str:
    try:
        done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, encoding="utf-8", errors="replace")
    except OSError as why:
        raise CannotRun(f"{command[0]} did not start: {why}") from None
    if done.returncode:
        raise CannotRun(f"{' '.join(command[:3])} ended with {done.returncode}: {done.stderr.strip()[-600:]}")
    return done.stdout


def file_names(chosen: list[str]) -> list[str]:
    """test_guard, test_guard.py and tests/test_guard.py are the same file."""
    return sorted({f"{Path(name).name.removesuffix('.py')}.py" for name in chosen})


def copy_changes(clone: Path) -> int:
    """Bring what is not committed in the work folder into its clone; how many files that are."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # what the user ignores everywhere stays out
    changed = _ask(["git", "diff", "--name-only", "--no-renames", "--no-ext-diff", "-z", "HEAD"], ROOT, env)
    new = _ask(["git", "ls-files", "--others", "--exclude-standard", "-z"], ROOT, env)
    names = [name for name in (changed + new).split("\0") if name and not name.endswith("/")]  # "/": another repository
    for name in names:
        source, target = ROOT / name, clone / name
        if target.is_symlink() or target.is_file():
            target.unlink()
        if source.is_symlink() or source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
    return len(names)


def written_astray(places: list[Path]) -> list[Path]:
    return sorted(file for place in places for file in place.rglob("*") if file.is_file())


def verify(commit: str, base: str, words_file: Path | None, jobs: int, work: Path, with_tests: bool = True, chosen: list[str] | None = None,
           record: Path | None = None) -> int:
    """An empty `commit` is the work folder as it is, for `chosen` files only."""
    start, processes = time.monotonic(), Processes()
    settings, logs, temporary = work / "gitconfig", work / "log", work / "tmp"
    logs.mkdir()
    temporary.mkdir()
    settings.write_text("[user]\n\tuseConfigOnly = true\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KAG_")) and k not in ("CLAUDE_PROJECT_DIR", "VIRTUAL_ENV")}
    env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(settings), "PYTHONUTF8": "1", "UV_PYTHON": "3.11"}
    env |= dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(temporary))
    # Each test process makes settings and a cache of its own (tests/__init__.py). What stands in these two
    # at the end was written by a test that did not, and without them it would be the user's.
    nobodys = {"KAG_CACHE_DIR": str(work / "nobodys-cache"), "KAG_CONFIG_DIR": str(work / "nobodys-settings")}
    env |= {**nobodys, RUNS: "1"}
    env_of_checks = env | {"KAG_CACHE_DIR": str(work / "cache"), "KAG_CONFIG_DIR": str(work / "settings")}

    sha = _ask(["git", "rev-parse", "--verify", f"{commit or 'HEAD'}^{{commit}}"], ROOT, env).strip()
    if record:
        try:
            record_file(record, sha, SYSTEMS[platform.system()]).unlink(missing_ok=True)  # what counts is the last run
        except CannotStart as why:
            raise CannotRun(why) from why
    words = private_words(words_file, ROOT) if words_file else []
    tests, checks = work / "tests", work / "checks"
    changes = 0
    for clone in (tests,) if chosen else (tests, checks) if with_tests else (checks,):
        _ask(["git", "clone", "--quiet", "--no-checkout", str(ROOT), str(clone)], work, env)
        _ask(["git", "checkout", "--quiet", "-B", "main", sha], clone, env)
        _ask(["git", "remote", "set-url", "origin", f"{REPO_URL}.git"], clone, env)
        if not commit:
            changes = copy_changes(clone)
        _ask(["uv", "sync", "--quiet", "--extra", "map", "--extra", "ddl"], clone, env)
    what = f"commit={sha[:12]}" if commit else f"work-folder={sha[:12]}+{changes}-changed-files"
    print(f"{what} in {work}, process {os.getpid()}", flush=True)

    files = sorted(p.name for p in (tests / "tests").glob("test_*.py"))
    if chosen:
        if unknown := [name for name in file_names(chosen) if name not in files]:
            raise CannotRun(f"no such test file: {', '.join(unknown)}")
        files = file_names(chosen)
    commands = [] if chosen else ci_checks((checks / ".github/actions/verify/action.yml").read_text(encoding="utf-8"))
    if not chosen and not commands or with_tests and not files:
        raise CannotRun("the commit holds no tests or no checks")
    python = str(Path(".venv/bin/python"))
    names = json.loads(_ask([python, "-c", _LIST, *files], tests, env).splitlines()[-1]) if with_tests else {}
    measured = json.loads((tests / "tests" / SECONDS).read_text(encoding="utf-8")) if (tests / "tests" / SECONDS).is_file() else {}
    seconds = {f: weight(tests / "tests" / f, measured) for f in files}

    def test_job(number: int, file: str, chosen: list[str]) -> tuple[str, int, Path]:
        log = logs / f"{number:03}-{file}.log"
        picks = [arg for name in chosen for arg in ("-k", f"*{name}")]
        return file, processes.run([python, "-m", "unittest", "discover", "-s", "tests", "-p", file, *picks], tests, env, log), log

    def all_checks() -> list[tuple[str, int, Path]]:
        done = []
        for number, command in enumerate(commands):
            log = logs / f"check-{number:02}.log"
            done.append((command, processes.run([python, *command.split()], checks, env_of_checks, log), log))
        return done

    with ThreadPoolExecutor(jobs + bool(commands)) as pool:
        try:
            beside = pool.submit(all_checks)
            running = [pool.submit(test_job, n, *job) for n, job in enumerate(plan(names, seconds))]
            test_results = [r.result() for r in running]
            results = test_results + beside.result()
        except BaseException:
            processes.stop()
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    ran_in, skipped = dict.fromkeys(names, 0), 0
    for file, _, log in test_results:
        text = log.read_text(encoding="utf-8", errors="replace")
        ran_in[file] += sum(int(n) for n in re.findall(r"^Ran (\d+) tests? in ", text, re.M))
        skipped += sum(int(n) for n in re.findall(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", text, re.M))
    known, ran = sum(len(tests) for tests in names.values()), sum(ran_in.values())
    miscounted = [file for file, tests in names.items() if ran_in[file] != len(tests)]
    bad = 0
    kept = keep_logs([log for name, code, log in results if code or name in miscounted], bool(chosen))
    for name, code, log in results:
        if code:
            bad += 1
            print(f"FAIL {name} exit={code} log={kept / log.name}")
            for line in re.findall(r"^(?:FAIL|ERROR)\b.*$", log.read_text(encoding="utf-8", errors="replace"), re.M)[:10]:
                print(f"     {line[:300]}")
    if miscounted:
        bad += 1
        print(f"FAIL {known} tests are known and {ran} ran; the logs of these files are in {kept}")
        for file in miscounted:
            print(f"     {file}: {len(names[file])} known, {ran_in[file]} ran")
    if astray := written_astray([Path(place) for place in nobodys.values()]):
        bad += 1
        print("FAIL a test wrote into the settings or the cache of whoever runs it; each test file begins with `import tests`")
        for file in astray[:20]:
            print(f"     {file.relative_to(work)}: {file.read_bytes()[:200]!r}")
    private = "private=not-compared"
    if words:
        plain = ["git", "-c", "core.quotePath=false"]  # a Korean file name as it is
        diff = _ask([*plain, "diff", "--no-color", "--no-ext-diff", f"{base}...{sha}"], ROOT, env)
        messages = _ask(["git", "log", "--format=%x1e%h%n%B", f"{base}..{sha}"], ROOT, env)
        commits = _ask([*plain, "log", "-p", "-c", "--no-color", "--no-ext-diff", "--format=%x1e%h", f"{base}..{sha}"], ROOT, env)
        where, read = places_with(words, diff, commits, messages)
        private = f"private={len(where)} in {read} added lines since {base}"
        for place in where[:20]:
            print(f"FAIL private word in {place}")
        if not read:
            print(f"FAIL no added line since {base}: nothing was compared")
        bad += bool(where) + (not read)
    tested = f"files={len(files)} tests={ran}/{known} skipped={skipped}" if with_tests else "tests=not-run"
    if chosen:
        tested = f"only-chosen-{tested}"
    last = f"{'FAILED' if bad else 'ok'} {what} {tested} checks={'not-run' if chosen else len(commands)} failed={bad} {private} seconds={time.monotonic() - start:.0f}"
    if record and not bad:
        print(f"recorded in {write_record(record, sha, SYSTEMS[platform.system()], last)}")
    print(last)
    return 1 if bad else 0


def default_jobs() -> int:
    cores = os.cpu_count() or 2
    jobs = max(1, min(6, cores // 2))
    return max(1, jobs // 2) if os.getloadavg()[0] > 2 * cores else jobs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run every test and check of one commit in fresh clones.")
    parser.add_argument("commit", nargs="?", help="default: HEAD; with --files the work folder as it is")
    parser.add_argument("--files", nargs="+", metavar="NAME", help="only these test files, such as test_guard, and no checks")
    parser.add_argument("--private-words", type=Path, metavar="FILE", help="regular expressions, one on each line, in a file outside the repository")
    parser.add_argument("--base", default="origin/next", help="what is already public, for --private-words (default: origin/next)")
    parser.add_argument("--jobs", type=int, help=f"test processes at a time (with --files at most {CHOSEN_JOBS} unless you say so)")
    parser.add_argument("--no-tests", action="store_true", help="only the checks, for a change of text alone")
    parser.add_argument("--record", type=Path, metavar="DIR", help="write down there that the whole run passed; a folder outside the repository")
    args = parser.parse_args(argv)
    if args.record and (args.files or args.no_tests or not args.commit):
        parser.error("--record is for a whole run of a COMMIT that you name")
    if args.files and (args.no_tests or args.private_words):
        parser.error("--files runs chosen tests only: leave --no-tests and --private-words out")
    if os.environ.get(RUNS):
        print("FAILED could not run: verify.py was started by a script or test that is running already", file=sys.stderr)
        return 2
    if os.name == "nt":
        print("verify.py does not run on Windows; the jobs of ci.yml do this work there", file=sys.stderr)
        return 2
    jobs = args.jobs or (min(CHOSEN_JOBS, default_jobs()) if args.files else default_jobs())
    os.nice(5)
    for ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, signal.default_int_handler)
    clear_left_behind(Path(tempfile.gettempdir()))
    work = new_folder()
    code = 2
    try:
        code = verify(args.commit or ("" if args.files else "HEAD"), args.base, args.private_words, max(1, jobs), work, not args.no_tests, args.files, args.record)
    except CannotRun as why:
        print(f"FAILED could not run: {why}", file=sys.stderr)
    except KeyboardInterrupt:
        print("FAILED stopped before the end; what it had started is ended", file=sys.stderr)
    finally:
        remove(work)
    return code


if __name__ == "__main__":
    sys.exit(main())
