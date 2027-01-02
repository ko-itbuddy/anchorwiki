"""Every check of one commit on this computer, as CI would run them: `uv run python tests/verify.py [COMMIT]`.

Two fresh clones of the commit, so nothing uncommitted takes part: the tests run in one, the checks of
.github/actions/verify/action.yml in the other. Git sees no settings of the user. Every test file is a
process of its own and slow files are split. Nothing stops at the first failure; the last line sums up.
To stop it, press Ctrl-C or end the process id of its first line: it ends what it started itself.
`--all` runs every test file instead of only those for changes since `--base` (or when dependencies changed or `--load` is set).
`--load` runs load and scale tests with heavy datasets (for performance releases). `--load` and `--perf` start only on the system `perf_areas.LOAD_SYSTEM` names.
`--no-tests` leaves the tests out, for a change of text alone.
`--record DIR` writes down that this commit passed on this system, for tests/check_release.py.

`--files test_guard test_peers` runs only these test files and no checks. Without a COMMIT it takes the
work folder as it is now, with what is not committed, as a copy: you can go on editing meanwhile.
`--group systems` does the same with all files of a group: tests/list_tests.py shows the groups and what each file tests.

Clones, environments, caches and temporary files lie in one folder that is removed at the end, whatever
the result. Only the logs of failed jobs are kept, in one place that the next run clears.

For the jobs of ci.yml, on every system and in the checkout as it is, without clones:
`--part 2/8` runs the second of eight parts of all tests, several processes at a time. Slow files are cut,
and the seconds that each file took on Windows (test-seconds.json) make the parts even.
The last job of ci.yml adds up what all parts ran: every test, and none of them twice.
`--read-times LOG...` writes test-seconds.json anew from the logs of such a run (`gh run view ID --log`).

Exit codes: 0 all passed, 1 something failed, 2 it could not run. It does not start inside itself.
On Windows `COMMIT --record DIR` runs the selected tests and checks in the checkout itself, which has to be that commit without a change;
`--files` runs in a clone there, too.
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
import tomllib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import REPO_URL  # noqa: E402
from check_release import SYSTEMS, private_words, record_file, write_record  # noqa: E402
from check_release import CannotStart as CannotRun  # noqa: E402
from perf_areas import load_refusal, load_test_files_for_areas, normalize_perf_areas  # noqa: E402
from list_tests import groups  # noqa: E402

SECONDS = "test-seconds.json"  # what each file took on Windows; for a file that is not in it, its size stands in
BYTES_PER_SECOND = 373  # over all files of the run that the list comes from
SPLIT_OVER = 40.0  # seconds in test-seconds.json; a longer file becomes parts of about this length
TELL_AFTER = 300  # seconds; a job that still runs is named again and again, and a person decides whether to end it
MARKER = "gungye-wiki-verify.json"  # in the folder of a run: which folder, and the process it belongs to
KEPT = 200_000  # bytes of a failed log, from its end
RUNS = "GUNGYE_WIKI_SCRIPT_RUNS"  # set for all that a script of ours starts, see docs/maintainers/scripts.md
ENDINGS = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]  # Windows has no SIGHUP
SHOWN = "SHOWN "  # a line of a test that starts so is repeated beside its file
CHOSEN_JOBS = 3  # chosen tests run while others work on the same computer

_LIST = """
import json, sys, unittest
def ids(suite):
    for x in suite:
        yield from ids(x) if isinstance(x, unittest.TestSuite) else [x.id()]
print(json.dumps({f: sorted(ids(unittest.TestLoader().discover("tests", pattern=f))) for f in sys.argv[1:]}))
"""


def weight(path: Path, measured: dict[str, float]) -> float:
    if path.stem in measured:
        return measured[path.stem]
    # The same on a CRLF checkout.
    return len(path.read_bytes().replace(b"\r\n", b"\n")) / BYTES_PER_SECOND


def weights(tests: Path, files: list[str]) -> dict[str, float]:
    table = tests / SECONDS
    measured = json.loads(table.read_text(encoding="utf-8")) if table.is_file() else {}
    return {file: weight(tests / file, measured) for file in files}


def new_folder() -> Path:
    folder = Path(tempfile.mkdtemp(prefix="gungye-wiki-verify-")).resolve()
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
            for place, folders, files in os.walk(entry):
                for name in folders + (files if os.name == "nt" else []):  # git writes its objects read-only, and Windows deletes no such file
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
            mine = os.name == "nt" or folder.stat().st_uid == os.getuid()  # Windows has a temporary folder for each user
            ours = (not folder.is_symlink() and not marker.is_symlink() and mine
                    and said["folder"] == str(folder.resolve()) and not _runs(int(said["process"])))
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            continue
        if ours:
            remove(folder)
            cleared.append(folder)
    return cleared


def _runs(process: int) -> bool:
    if os.name == "nt":  # os.kill would end it there
        said = subprocess.run(["tasklist", "/NH", "/FO", "CSV", "/FI", f"PID eq {process}"], capture_output=True, check=False)
        return bool(said.returncode) or f'"{process}"'.encode() in said.stdout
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


def _end(process: subprocess.Popen[bytes]) -> None:
    """The process and what it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        os.killpg(process.pid, signal.SIGKILL)


# On Windows the last part has its temporary folders on C and the repository on D, as many people have them. C takes
# more than twice as long, so only the tests about folders, programs and repositories in other places run there.
TWO_DRIVES = frozenset({"test_on_path.py", "test_opened_folder.py", "test_pack_beside_kb.py", "test_public_push.py", "test_trust.py"})


class Processes:
    """The jobs that run now, so that they can be ended by their ids and nothing else is."""

    def __init__(self) -> None:
        self._lock, self._stopped = threading.Lock(), False
        self._running: set[subprocess.Popen[bytes]] = set()

    def run(self, command: list[str], cwd: Path, env: dict[str, str], log: Path, tell_after: float = TELL_AFTER) -> int:
        with log.open("ab") as out:
            with self._lock:
                if self._stopped:
                    return 130
                process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
                self._running.add(process)
            try:
                begun = time.monotonic()
                while True:
                    try:
                        return process.wait(tell_after)
                    except subprocess.TimeoutExpired:
                        print(f"still running after {time.monotonic() - begun:.0f} s: {log.stem}, process {process.pid}", flush=True)
            finally:
                with self._lock:
                    self._running.discard(process)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for process in self._running:
                if process.poll() is None:
                    _end(process)


def ci_checks(action: str) -> list[str]:
    """The commands of the check steps in action.yml, in their order."""
    return re.findall(r"^\s+uv run (scripts/\S+\.py.*?)\s*$", action, re.M)


def plan(names: dict[str, list[str]], seconds: dict[str, float], *, split: bool = True) -> list[tuple[float, str, list[str]]]:
    """(seconds, file, its tests) for each job, the longest first; no tests named means the whole file."""
    jobs: list[tuple[float, str, list[str]]] = []
    for file, tests in names.items():
        took = seconds[file]
        parts = min(math.ceil(took / SPLIT_OVER), len(tests)) if split else 1
        if parts < 2 or len(set(tests)) != len(tests):
            jobs.append((took, file, []))
        else:
            jobs += [(took / parts, file, tests[i::parts]) for i in range(parts)]
    return sorted(jobs, key=lambda job: (-job[0], job[1], job[2]))


def deal(jobs: list[tuple[float, str, list[str]]], total: int) -> list[list[tuple[str, list[str]]]]:
    """The jobs of each of `total` parts: the longest goes first, to the part with the least to do.

    The last of several parts gets the files of `TWO_DRIVES` and nothing else.
    """
    if total > 1 and (apart := [(file, tests) for _, file, tests in jobs if file in TWO_DRIVES]):
        return [*deal([job for job in jobs if job[1] not in TWO_DRIVES], total - 1), apart]
    parts: list[list[tuple[str, list[str]]]] = [[] for _ in range(total)]
    loads = [0.0] * total
    for took, file, tests in jobs:
        lightest = loads.index(min(loads))
        parts[lightest].append((file, tests))
        loads[lightest] += took
    return parts


def python_of(clone: Path) -> str:
    return str(clone / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"))


def command_for(python: str, file: str, chosen: list[str]) -> list[str]:
    return [python, "-m", "unittest", "discover", "-s", "tests", "-p", file, *(arg for name in chosen for arg in ("-k", f"*{name}"))]


def tests_in(log: Path) -> int:
    return sum(int(n) for n in re.findall(r"^Ran (\d+) tests? in ", log.read_text(encoding="utf-8", errors="replace"), re.M))


# --- A part of all tests, for a job of ci.yml ------------------------------------------------


def _dependencies_changed(changed: list[str], commit: str, head: str = "HEAD") -> bool:
    """True unless pyproject.toml and uv.lock only changed Gungye Wiki's own version."""
    import ready_for_pr

    touched = {"pyproject.toml", "uv.lock"} & set(changed)
    if not touched:
        return False
    try:
        if "pyproject.toml" in touched:
            old = tomllib.loads(ready_for_pr.git("show", f"{commit}:pyproject.toml"))
            new = tomllib.loads(ready_for_pr.git("show", f"{head}:pyproject.toml"))
            for data in (old, new):
                if isinstance(project := data.get("project"), dict):
                    project.pop("version", None)
            if old != new:
                return True
        if "uv.lock" in touched:
            old = tomllib.loads(ready_for_pr.git("show", f"{commit}:uv.lock"))
            new = tomllib.loads(ready_for_pr.git("show", f"{head}:uv.lock"))
            for data in (old, new):
                for pkg in data.get("package", []):
                    if isinstance(pkg, dict) and pkg.get("name") == "gungye-wiki":
                        pkg.pop("version", None)
            if old != new:
                return True
    except (ready_for_pr.CannotLook, tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):
        return True
    return False


def _resolved_base(base: str, sha: str, cwd: Path, env: dict[str, str]) -> str:
    """Full commit id of `base` when it exists, differs from `sha`, and shares history with it."""
    if not base:
        return ""
    try:
        base_sha = _ask(["git", "rev-parse", "--verify", f"{base}^{{commit}}"], cwd, env).strip()
        if not base_sha or base_sha == sha:
            return ""
        _ask(["git", "merge-base", base_sha, sha], cwd, env)
    except CannotRun:
        return ""
    return base_sha


def files_since(commit: str, head: str = "HEAD", *, direct_only: bool = False) -> list[str]:
    """The test files that belong to what changed since `commit`; all of them when a package of others changed."""
    import ready_for_pr  # it imports this file

    try:
        changed = ready_for_pr.git("diff", "--name-only", f"{commit}...{head}").split()
        if not _dependencies_changed(changed, commit, head):
            run, left = ready_for_pr.tests_between(commit, head, ROOT / "tests")
            names = {*run, *ready_for_pr.ALWAYS, *ready_for_pr.WHOLE_SOURCE} if direct_only else {*run, *left, *ready_for_pr.WHOLE_SOURCE}
            found = sorted(f"{name}.py" for name in names if not direct_only or (ROOT / "tests" / f"{name}.py").is_file())
            if found:
                return found
    except ready_for_pr.CannotLook as why:
        raise CannotRun(str(why)) from why
    return sorted(p.name for p in (ROOT / "tests").glob("test_*.py"))


def perf_files(folder: Path, areas: list[str] | None) -> set[str]:
    return {f"{n}.py" for n in load_test_files_for_areas(areas or []) if (folder / f"{n}.py").is_file()}


def job_env(env: dict[str, str], file: str, selected: set[str]) -> dict[str, str]:
    return env | {"GUNGYE_WIKI_LOAD_TESTS": "1"} if file in selected else env


def run_part(part: str, jobs: int, logs: Path, since: str = "", *, load: bool = False, direct_only: bool = False, perf_areas: list[str] | None = None) -> int:
    """The tests of one part in this checkout, with the settings of this computer."""
    numbers = re.fullmatch(r"(\d+)/(\d+)", part)
    index, total = (int(numbers[1]), int(numbers[2])) if numbers else (0, 0)
    if not 1 <= index <= total:
        raise CannotRun(f"{part!r} is no part; write 2/8 for the second of eight")
    start, env, processes = time.monotonic(), os.environ | {RUNS: "1"} | ({"GUNGYE_WIKI_LOAD_TESTS": "1"} if load else {}), Processes()
    files = files_since(since, direct_only=direct_only) if since else sorted(p.name for p in (ROOT / "tests").glob("test_*.py"))
    perf_load_files = perf_files(ROOT / "tests", perf_areas)
    if perf_areas and not load:
        env.pop("GUNGYE_WIKI_LOAD_TESTS", None)
        files = sorted(set(files) | perf_load_files)
    names = json.loads(_ask([sys.executable, "-c", _LIST, *files], ROOT, env).splitlines()[-1])
    parts = deal(plan(names, weights(ROOT / "tests", files), split=total > 1), total)
    mark = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12]  # the same in all parts, or they were not cut from one plan
    known, mine = sum(len(tests) for tests in names.values()), parts[index - 1]
    print(f"part {part}: {len(mine)} jobs, {jobs} at a time on {os.cpu_count()} cores, temporary files in {tempfile.gettempdir()}", flush=True)

    def run(number: int, file: str, chosen: list[str]) -> tuple[int, int, float]:
        log, begun = logs / f"{number:03}-{file}.log", time.monotonic()
        code = processes.run(command_for(sys.executable, file, chosen), ROOT, job_env(env, file, perf_load_files), log)
        took, ran, wanted = time.monotonic() - begun, tests_in(log), len(chosen or names[file])
        good = code == 0 and ran == wanted
        # The last two numbers are for --read-times: how many of the tests of the file these are.
        said = f"{'ok  ' if good else 'FAIL'} {took:.1f}s {Path(file).stem} {wanted}/{len(names[file])}"
        if not good:
            said += f"\nexit={code}, {ran} of {wanted} tests ran\n{log.read_bytes()[-KEPT:].decode('utf-8', 'replace')}"
        else:  # what a test wants seen in the log of a green run too
            said += "".join(f"\n{line}" for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.startswith(SHOWN))
        print(said, flush=True)
        return good, ran, took

    with ThreadPoolExecutor(jobs) as pool:
        try:
            done = [result.result() for result in [pool.submit(run, n, *job) for n, job in enumerate(mine)]]
        except BaseException:
            processes.stop()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    bad, ran = sum(not good for good, _, _ in done), sum(n for _, n, _ in done)
    print(f"{'FAILED' if bad else 'ok'} part={part} tests={ran} of {known} failed-jobs={bad} "
          f"seconds={time.monotonic() - start:.0f} seconds-of-all-jobs={sum(took for _, _, took in done):.0f}", flush=True)
    red = sorted({Path(file).stem for (file, _), (good, _, _) in zip(mine, done, strict=True) if not good})
    if red and (page := os.environ.get("GITHUB_STEP_SUMMARY")):
        with open(page, "a", encoding="utf-8") as file:
            file.write(f"Red here. To run it on your computer:\n\n```bash\nuv run python tests/verify.py --files {' '.join(red)}\n```\n")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as file:
            file.write(f"part={part} {ran} {known} {mark}\n")
    return 1 if bad else 0


def run_checkout(commit: str, jobs: int, work: Path, record: Path, *, base: str = "origin/next", all_tests: bool = False, load: bool = False, perf_areas: list[str] | None = None) -> int:
    """Selected tests (or every test with --all/--load) and every check in this checkout as it is."""
    env = os.environ | {RUNS: "1", "GUNGYE_WIKI_CACHE_DIR": str(work / "cache"), "GUNGYE_WIKI_CONFIG_DIR": str(work / "settings")} | ({"GUNGYE_WIKI_LOAD_TESTS": "1"} if load else {})
    if perf_areas and not load:
        env.pop("GUNGYE_WIKI_LOAD_TESTS", None)
    sha = _ask(["git", "rev-parse", "--verify", f"{commit}^{{commit}}"], ROOT, env).strip()
    if _ask(["git", "rev-parse", "HEAD"], ROOT, env).strip() != sha or _ask(["git", "status", "--porcelain"], ROOT, env).strip():
        raise CannotRun(f"this folder is not {sha} without a change; check that commit out in a folder of its own")
    if load:
        perf_areas = list(normalize_perf_areas(["all"]))
    system = SYSTEMS[platform.system()]
    record_file(record, sha, system).unlink(missing_ok=True)  # what counts is the last run
    commands = ci_checks((ROOT / ".github/actions/verify/action.yml").read_text(encoding="utf-8"))
    if not commands:
        raise CannotRun("the commit holds no checks")
    since = "" if (all_tests or load) else _resolved_base(base, sha, ROOT, env)
    bad = run_part("1/1", jobs, work, since, load=load, direct_only=True, perf_areas=perf_areas)
    for command in commands:
        code = subprocess.run([sys.executable, *command.split()], cwd=ROOT, env=env).returncode
        print(f"{'FAIL' if code else 'ok  '} {command} exit={code}", flush=True)
        bad += bool(code)
    last = f"{'FAILED' if bad else 'ok'} commit={sha[:12]} on {system}, checks={len(commands)}"
    if not bad:
        print(f"recorded in {write_record(record, sha, system, last, perf_areas=perf_areas)}")
    print(last)
    return 1 if bad else 0


def read_times(logs: list[Path], table: Path) -> int:
    """Only files whose tests all stand in the logs are taken, so that a log that is missing makes no file fast."""
    took: dict[str, float] = {}
    seen: dict[str, list[int]] = {}
    for log in logs:
        for seconds, file, some, all_of in re.findall(r"\b(\d+\.\d)s (test_\w+) (\d+)/(\d+)\s*$", log.read_text(encoding="utf-8", errors="replace"), re.M):
            took[file] = took.get(file, 0.0) + float(seconds)
            seen.setdefault(file, []).extend((int(some), int(all_of)))
    whole = {file: round(took[file], 1) for file in sorted(took) if sum(seen[file][::2]) == seen[file][1]}
    if not whole:
        raise CannotRun("no times of whole files in these logs")
    table.write_text(json.dumps(whole, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"ok {len(whole)} files, {sum(whole.values()):.0f} s; left out, as not all of their tests were there: {', '.join(sorted(set(took) - set(whole))) or 'none'}")
    return 0


# --- A whole run -----------------------------------------------------------------------------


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


def git_itself(folder: Path, env: dict[str, str]) -> dict[str, str]:
    """PATH with the git that /usr/bin/git of macOS starts, ahead of that wrapper, which takes as long as git again.

    It is the same program. Empty where git is no such wrapper, or where the wrapper does not say what it starts.
    """
    if platform.system() != "Darwin" or shutil.which("git", path=env.get("PATH")) != "/usr/bin/git":
        return {}
    said = subprocess.run(["/usr/bin/xcrun", "--find", "git"], capture_output=True, text=True, env=env)
    found = Path(said.stdout.strip())
    if said.returncode or not found.is_absolute() or not found.is_file():
        return {}
    folder.mkdir()
    (folder / "git").symlink_to(found)
    return {"PATH": f"{folder}{os.pathsep}{env['PATH']}"}


def _environment(work: Path, load: bool, chosen: bool, all_tests: bool, perf_areas: list[str] | None
                 ) -> tuple[Path, dict[str, str], dict[str, str], dict[str, str]]:
    settings, logs, temporary = work / "gitconfig", work / "log", work / "tmp"
    logs.mkdir()
    temporary.mkdir()
    settings.write_text("[user]\n\tuseConfigOnly = true\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GUNGYE_WIKI_", "ANCHORWIKI_", "KAG_")) and k not in ("CLAUDE_PROJECT_DIR", "VIRTUAL_ENV")}
    env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(settings), "UV_PYTHON": "3.11"}
    if os.name != "nt":  # there the tests meet the code page that users have
        env["PYTHONUTF8"] = "1"
    env |= dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(temporary))
    env |= git_itself(work / "git-itself", env)
    # Each test process makes settings and a cache of its own (tests/__init__.py). What stands in these two
    # at the end was written by a test that did not, and without them it would be the user's.
    nobodys = {"GUNGYE_WIKI_CACHE_DIR": str(work / "nobodys-cache"), "GUNGYE_WIKI_CONFIG_DIR": str(work / "nobodys-settings")}
    env |= {**nobodys, RUNS: "1"}
    if perf_areas:
        env.pop("GUNGYE_WIKI_LOAD_TESTS", None)
    if load:
        env["GUNGYE_WIKI_LOAD_TESTS"] = "1"
    if not chosen and (all_tests or load):  # full/load runs start every command of a test as a process of its own (tests/in_program.py)
        env["GUNGYE_WIKI_TESTS_OWN_PROCESS"] = "1"
    env_of_checks = env | {"GUNGYE_WIKI_CACHE_DIR": str(work / "cache"), "GUNGYE_WIKI_CONFIG_DIR": str(work / "settings")}
    return logs, env, env_of_checks, nobodys


def _selection(tests: Path, chosen: list[str] | None, with_tests: bool, all_tests: bool, load: bool, base: str,
               sha: str, env: dict[str, str], perf_areas: list[str] | None) -> tuple[list[str], set[str]]:
    files = sorted(p.name for p in (tests / "tests").glob("test_*.py"))
    if chosen:
        if unknown := [name for name in file_names(chosen) if name not in files]:
            raise CannotRun(f"no such test file: {', '.join(unknown)}")
        files = file_names(chosen)
    elif with_tests and not (all_tests or load):
        if base_sha := _resolved_base(base, sha, ROOT, env):
            scoped = [name for name in files_since(base_sha, sha, direct_only=True) if (tests / "tests" / name).is_file()]
            if scoped:
                files = scoped
    perf_load_files = perf_files(tests / "tests", perf_areas)
    if perf_areas and not load:
        files = sorted(set(files) | perf_load_files)
    return files, perf_load_files


def verify(commit: str, base: str, words_file: Path | None, jobs: int, work: Path, with_tests: bool = True, chosen: list[str] | None = None,
           record: Path | None = None, *, all_tests: bool = False, load: bool = False, perf_areas: list[str] | None = None) -> int:
    """An empty `commit` is the work folder as it is, for `chosen` files only."""
    start, processes = time.monotonic(), Processes()
    if load:
        perf_areas = list(normalize_perf_areas(["all"]))
    logs, env, env_of_checks, nobodys = _environment(work, load, bool(chosen), all_tests, perf_areas)

    sha = _ask(["git", "rev-parse", "--verify", f"{commit or 'HEAD'}^{{commit}}"], ROOT, env).strip()
    if record:
        record_file(record, sha, SYSTEMS[platform.system()]).unlink(missing_ok=True)  # what counts is the last run
    words = private_words(words_file, ROOT) if words_file else []
    tests, checks = work / "tests", work / "checks"
    changes = 0
    for clone in (tests,) if chosen else (tests, checks) if with_tests else (checks,):
        _ask(["git", "clone", "--quiet", "--no-checkout", str(ROOT), str(clone)], work, env)
        _ask(["git", "checkout", "--quiet", "-B", "main", sha], clone, env)
        _ask(["git", "remote", "set-url", "origin", f"{REPO_URL}.git"], clone, env)
        if not commit:
            changes = copy_changes(clone)
        _ask(["uv", "sync", "--quiet", "--extra", "map", "--extra", "ddl", "--group", "dev"], clone, env)
    what = f"commit={sha[:12]}" if commit else f"work-folder={sha[:12]}+{changes}-changed-files"
    print(f"{what} in {work}, process {os.getpid()}", flush=True)

    files, perf_load_files = _selection(tests, chosen, with_tests, all_tests, load, base, sha, env, perf_areas)
    commands = [] if chosen else ci_checks((checks / ".github/actions/verify/action.yml").read_text(encoding="utf-8"))
    if not chosen and not commands or with_tests and not files:
        raise CannotRun("the commit holds no tests or no checks")
    names = json.loads(_ask([python_of(tests), "-c", _LIST, *files], tests, env).splitlines()[-1]) if with_tests else {}
    seconds = weights(tests / "tests", files)

    def test_job(number: int, file: str, chosen: list[str]) -> tuple[str, int, Path]:
        log = logs / f"{number:03}-{file}.log"
        return file, processes.run(command_for(python_of(tests), file, chosen), tests, job_env(env, file, perf_load_files), log), log

    def all_checks() -> list[tuple[str, int, Path]]:
        done = []
        for number, command in enumerate(commands):
            log = logs / f"check-{number:02}.log"
            done.append((command, processes.run([python_of(checks), *command.split()], checks, env_of_checks, log), log))
        return done

    with ThreadPoolExecutor(jobs + bool(commands)) as pool:
        try:
            beside = pool.submit(all_checks)
            running = [pool.submit(test_job, n, name, selection) for n, (_, name, selection) in enumerate(plan(names, seconds, split=False))]
            test_results = [r.result() for r in running]
            results = test_results + beside.result()
        except BaseException:
            processes.stop()
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    ran_in, skipped = dict.fromkeys(names, 0), 0
    for file, _, log in test_results:
        text = log.read_text(encoding="utf-8", errors="replace")
        ran_in[file] += tests_in(log)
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
        for path in astray[:20]:
            print(f"     {path.relative_to(work)}: {path.read_bytes()[:200]!r}")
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
        print(f"recorded in {write_record(record, sha, SYSTEMS[platform.system()], last, perf_areas=perf_areas)}")
    print(last)
    return 1 if bad else 0


def default_jobs() -> int:
    cores = os.cpu_count() or 2
    jobs = max(1, min(6, cores // 2))
    busy = hasattr(os, "getloadavg") and os.getloadavg()[0] > 2 * cores  # Windows does not say
    return max(1, jobs // 2) if busy else jobs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run every test and check of one commit in fresh clones.")
    parser.add_argument("commit", nargs="?", help="default: HEAD; with --files the work folder as it is")
    parser.add_argument("--files", nargs="+", metavar="NAME", help="only these test files, such as test_guard, and no checks")
    parser.add_argument("--group", metavar="NAME", help="only the test files of this group of tests/groups.toml, and no checks")
    parser.add_argument("--private-words", type=Path, metavar="FILE", help="regular expressions, one on each line, in a file outside the repository")
    parser.add_argument("--base", default="origin/next", help="what is already public, for --private-words (default: origin/next)")
    parser.add_argument("--jobs", type=int, help=f"test processes at a time (with --files at most {CHOSEN_JOBS} unless you say so)")
    parser.add_argument("--no-tests", action="store_true", help="only the checks, for a change of text alone")
    parser.add_argument("--all", dest="all_tests", action="store_true", help="run every test file (default: tests for changes since --base, or all when dependencies changed or --load is set)")
    parser.add_argument("--load", action="store_true", help="run load and scale tests with full heavy datasets (for performance releases)")
    parser.add_argument("--record", type=Path, metavar="DIR", help="write down there that the whole run passed; a folder outside the repository")
    parser.add_argument("--part", metavar="N/TOTAL", help="run this part of all tests in the checkout as it is; for ci.yml")
    parser.add_argument("--since", metavar="COMMIT", help="with --part: only the tests that belong to what changed since then")
    parser.add_argument("--read-times", nargs="+", type=Path, metavar="LOG", help=f"write tests/{SECONDS} anew from the logs of a run on Windows")
    parser.add_argument("--perf", nargs="+", metavar="AREA", help="include full load data for these areas only")
    args = parser.parse_args(argv)
    if args.perf and (args.no_tests or args.read_times):
        parser.error("--perf needs a test run")
    # The variable left in a shell would start the same load runs without a word.
    if (args.load or args.perf or os.environ.get("GUNGYE_WIKI_LOAD_TESTS")) and (why := load_refusal()):
        parser.error(why)
    try:
        perf_areas = list(normalize_perf_areas(args.perf or []))
        if args.load:
            perf_areas = list(normalize_perf_areas(["all"]))
    except ValueError as exc:
        parser.error(str(exc))
    if args.group:
        if args.files:
            parser.error("--group and --files both choose the test files: give one")
        if args.group not in (known := groups()):
            parser.error(f"no group {args.group}; there are: {', '.join(known)}")
        args.files = known[args.group].files
    alone = [given for given in (args.part, args.read_times) if given is not None]
    if alone and (len(alone) > 1 or args.commit or args.files or args.no_tests or args.private_words):
        parser.error("--part and --read-times stand alone")
    if args.since and not args.part:
        parser.error("--since goes with --part")
    if args.record and (args.files or args.no_tests or not args.commit):
        parser.error("--record is for a whole run of a COMMIT that you name")
    if args.files and (args.no_tests or args.private_words):
        parser.error("--files runs chosen tests only: leave --no-tests and --private-words out")
    if args.all_tests and (args.files or args.no_tests or args.read_times):
        parser.error("--all cannot be combined with --files, --group, --no-tests or --read-times")
    if os.environ.get(RUNS):
        print("FAILED could not run: verify.py was started by a script or test that is running already", file=sys.stderr)
        return 2
    if alone:
        try:
            if args.read_times:
                return read_times(args.read_times, ROOT / "tests" / SECONDS)
            with tempfile.TemporaryDirectory(prefix="gungye-wiki-part-", ignore_cleanup_errors=True) as logs:
                return run_part(args.part, max(1, args.jobs or (os.cpu_count() or 2) - 1), Path(logs), args.since or "", load=args.load, perf_areas=perf_areas)
        except CannotRun as why:
            print(f"FAILED could not run: {why}", file=sys.stderr)
            return 2
    if os.name == "nt" and not args.files:
        if not args.record:
            print("on Windows a whole run needs COMMIT and --record DIR; --files runs chosen tests, --part a part as in ci.yml", file=sys.stderr)
            return 2
        try:
            with tempfile.TemporaryDirectory(prefix="gungye-wiki-whole-", ignore_cleanup_errors=True) as folder:
                return run_checkout(args.commit, max(1, args.jobs or default_jobs()), Path(folder), args.record, base=args.base, all_tests=args.all_tests, load=args.load, perf_areas=perf_areas)
        except CannotRun as why:
            print(f"FAILED could not run: {why}", file=sys.stderr)
            return 2
    jobs = args.jobs or (min(CHOSEN_JOBS, default_jobs()) if args.files else default_jobs())
    if hasattr(os, "nice"):
        os.nice(5)
    for ending in ENDINGS:
        signal.signal(ending, signal.default_int_handler)
    clear_left_behind(Path(tempfile.gettempdir()))
    work = new_folder()
    code = 2
    try:
        code = verify(args.commit or ("" if args.files else "HEAD"), args.base, args.private_words, max(1, jobs), work, not args.no_tests, args.files, args.record, all_tests=args.all_tests, load=args.load, perf_areas=perf_areas)
    except CannotRun as why:
        print(f"FAILED could not run: {why}", file=sys.stderr)
    except KeyboardInterrupt:
        print("FAILED stopped before the end; what it had started is ended", file=sys.stderr)
    finally:
        remove(work)
    return code


if __name__ == "__main__":
    sys.exit(main())
