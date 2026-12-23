"""Every check of one commit on this computer, as CI would run them: `uv run python tests/verify.py [COMMIT]`.

Two fresh clones of the commit, so nothing uncommitted takes part: the tests run in one, the checks of
.github/actions/verify/action.yml in the other. Git sees no settings of the user. Every test file is a
process of its own and slow files are split. Nothing stops at the first failure; the last line sums up.
To stop it, press Ctrl-C or end the process id of its first line: it ends what it started itself.

Exit codes: 0 all passed, 1 something failed (the clones and logs stay), 2 it could not run.
It does not run on Windows: there the four jobs of ci.yml do this work.
"""
from __future__ import annotations

import argparse
import json
import math
import os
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

from kagkit.adapters.projection.plugin_proj import REPO_URL  # noqa: E402
from shard import SECONDS, weight  # noqa: E402

SPLIT_OVER = 40.0  # seconds in shard_seconds.json; a longer file becomes parts of about this length
LIMIT = 1800  # seconds for one job, so that a hanging one ends too

_LIST = """
import json, sys, unittest
def ids(suite):
    for x in suite:
        yield from ids(x) if isinstance(x, unittest.TestSuite) else [x.id()]
print(json.dumps({f: sorted(ids(unittest.TestLoader().discover("tests", pattern=f))) for f in sys.argv[1:]}))
"""


class CannotRun(Exception):
    pass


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
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise CannotRun(f"{' '.join(command[:3])} ended with {done.returncode}: {done.stderr.strip()[-600:]}")
    return done.stdout


def verify(commit: str, base: str, words_file: Path | None, jobs: int, work: Path) -> int:
    start, processes = time.monotonic(), Processes()
    settings, logs = work / "gitconfig", work / "log"
    logs.mkdir()
    settings.write_text("[user]\n\tuseConfigOnly = true\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KAG_")) and k not in ("CLAUDE_PROJECT_DIR", "VIRTUAL_ENV")}
    env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(settings), "PYTHONUTF8": "1", "UV_PYTHON": "3.11"}

    sha = _ask(["git", "rev-parse", "--verify", f"{commit}^{{commit}}"], ROOT, env).strip()
    words = private_words(words_file, ROOT) if words_file else []
    tests, checks = work / "tests", work / "checks"
    for clone in (tests, checks):
        _ask(["git", "clone", "--quiet", "--no-checkout", str(ROOT), str(clone)], work, env)
        _ask(["git", "checkout", "--quiet", "-B", "main", sha], clone, env)
        _ask(["git", "remote", "set-url", "origin", f"{REPO_URL}.git"], clone, env)
        _ask(["uv", "sync", "--quiet", "--extra", "map", "--extra", "ddl"], clone, env)
    print(f"commit {sha[:12]} in {work}, process {os.getpid()}", flush=True)

    files = sorted(p.name for p in (tests / "tests").glob("test_*.py"))
    commands = ci_checks((checks / ".github/actions/verify/action.yml").read_text(encoding="utf-8"))
    if not files or not commands:
        raise CannotRun("the commit holds no tests or no checks")
    python = str(Path(".venv/bin/python"))
    names = json.loads(_ask([python, "-c", _LIST, *files], tests, env).splitlines()[-1])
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
            done.append((command, processes.run([python, *command.split()], checks, env, log), log))
        return done

    with ThreadPoolExecutor(jobs + 1) as pool:
        try:
            beside = pool.submit(all_checks)
            running = [pool.submit(test_job, n, *job) for n, job in enumerate(plan(names, seconds))]
            test_results = [r.result() for r in running]
            results = test_results + beside.result()
        except BaseException:
            processes.stop()
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    ran = skipped = 0
    for _, _, log in test_results:
        text = log.read_text(encoding="utf-8", errors="replace")
        ran += sum(int(n) for n in re.findall(r"^Ran (\d+) tests? in ", text, re.M))
        skipped += sum(int(n) for n in re.findall(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", text, re.M))
    known = sum(len(tests) for tests in names.values())
    bad = 0
    for name, code, log in results:
        if code:
            bad += 1
            print(f"FAIL {name} exit={code} log={log}")
            for line in re.findall(r"^(?:FAIL|ERROR)\b.*$", log.read_text(encoding="utf-8", errors="replace"), re.M)[:10]:
                print(f"     {line[:300]}")
    if ran != known:
        bad += 1
        print(f"FAIL {known} tests are known and {ran} ran")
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
    print(f"{'FAILED' if bad else 'ok'} commit={sha[:12]} files={len(files)} tests={ran}/{known} skipped={skipped} "
          f"checks={len(commands)} failed={bad} {private} seconds={time.monotonic() - start:.0f}")
    return 1 if bad else 0


def default_jobs() -> int:
    cores = os.cpu_count() or 2
    jobs = max(1, min(6, cores // 2))
    return max(1, jobs // 2) if os.getloadavg()[0] > 2 * cores else jobs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run every test and check of one commit in fresh clones.")
    parser.add_argument("commit", nargs="?", default="HEAD")
    parser.add_argument("--private-words", type=Path, metavar="FILE", help="regular expressions, one on each line, in a file outside the repository")
    parser.add_argument("--base", default="origin/main", help="what is already public, for --private-words (default: origin/main)")
    parser.add_argument("--jobs", type=int, help="test processes at a time")
    args = parser.parse_args(argv)
    if os.name == "nt":
        print("verify.py does not run on Windows; the jobs of ci.yml do this work there", file=sys.stderr)
        return 2
    jobs = args.jobs or default_jobs()
    os.nice(5)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    work = Path(tempfile.mkdtemp(prefix="anchorwiki-verify-")).resolve()
    code = 2
    try:
        code = verify(args.commit, args.base, args.private_words, max(1, jobs), work)
    except CannotRun as why:
        print(f"FAILED could not run: {why}", file=sys.stderr)
    except KeyboardInterrupt:
        print("FAILED stopped before the end; what it had started is ended", file=sys.stderr)
    finally:
        if code != 1:
            shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
