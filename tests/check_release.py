"""CLI: uv run python tests/check_release.py apple-git COMMIT --records DIR
        uv run python tests/check_release.py ready X.Y.Z COMMIT --notes FILE --records DIR --private-words FILE
        uv run python tests/check_release.py tag   X.Y.Z COMMIT --notes FILE --records DIR --private-words FILE
        uv run python tests/check_release.py push  X.Y.Z COMMIT --private-words FILE [--author ADDRESS]

`ready` names all that is still missing before exactly this commit may become version X.Y.Z. `tag` does the
same and makes the tag on this computer only when nothing is missing; it pushes nothing. What cannot be
looked up counts as missing. `push` brings merged work to release/X.Y.Z on GitHub, only forward, and only after it has looked at
who wrote the new commits, at private words in them and at the security look: a pushed commit cannot be taken back. An author or
committer needs an address that GitHub gives out (`...@users.noreply.github.com`); --author names another one that may be seen by all.
For the maintainers of Gungye Wiki; the whole order is in docs/releasing.md. It lies beside
verify.py and not in scripts/, because it is no part of the program and starts git as it is on this computer.

DIR lies outside the repository and holds a folder for each commit, named by its full id:
- macos.json, linux.json and windows.json: `tests/verify.py COMMIT --record DIR` writes them when all has passed.
  Those of the other computers are copied here.
  Load areas and bench.json are asked of the system `perf_areas.LOAD_SYSTEM` names alone; the records of the others stand for functional tests.
- apple-git.json: `apple-git` writes it, on a Mac.
- security-look.txt: written by whoever looked at the commit and did not make it. First line `PASS <who>`, then
  one line `OPEN <words>` for each finding that stays open, and the release text has to hold these words.
  With nothing open the second line is `OPEN none`.
0.8.0 and all versions from 1.0.0 on need all three systems. For the others a run on Linux or Windows that is not there is told in
a line with NOTE and stops nothing. For Windows a green run at GitHub counts as well as windows.json. The private words are the list that verify.py takes too, one regular expression on each
line of a file outside the repository; a line of the release text that holds one is named by its number only. The records keep an honest maintainer from forgetting a step. They prove nothing
against one who writes them by hand, and nobody but you can tell whether the look was independent.

Exit codes: 0 nothing is missing, 1 something is, 2 it could not start.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.projection.plugin_proj import REPO_URL  # noqa: E402
from perf_areas import LOAD_SYSTEM, bench_names_for_areas, perf_labels_from_github  # noqa: E402
from scripts.release_notes import MAX_CHARS  # noqa: E402

RUNS = "GUNGYE_WIKI_SCRIPT_RUNS"  # see docs/maintainers/scripts.md
SYSTEMS = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}
ON_EVERY_SYSTEM = {"0.8.0"}  # and every version from 1.0.0 on
APPLE_GIT = "apple-git"
_REPO = REPO_URL.removeprefix("https://github.com/")
_APPLE_TESTS = ("tests.test_untrusted_folders", "tests.test_trust", "tests.test_origin_check")


class CannotStart(Exception):
    pass


def _run(command: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None, limit: float = 120) -> tuple[int, str]:
    """The exit code and what was printed; a program that is not there or does not end is a failure."""
    try:
        done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=limit, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)
    return done.returncode, done.stdout if done.returncode == 0 else done.stdout + done.stderr


def full_id(commit: str) -> str:
    code, out = _run(["git", "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}"])
    if code:
        raise CannotStart(f"there is no commit {commit} in {ROOT}")
    return out.strip()


def private_words(path: Path, repository: Path) -> list[re.Pattern[str]]:
    if path.resolve().is_relative_to(repository.resolve()):
        raise CannotStart("the list of private words lies in the repository; keep it outside")
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
        found = [re.compile(line, re.I) for line in lines if line and not line.startswith("#")]
    except (OSError, UnicodeDecodeError, re.error):
        raise CannotStart("the list of private words cannot be read (one regular expression on each line)") from None
    if not found:
        raise CannotStart("the list of private words is empty")
    return found


# --- The records -----------------------------------------------------------------------------


def record_file(records: Path, commit: str, check: str) -> Path:
    """`commit` is the full id."""
    if records.resolve().is_relative_to(ROOT):
        raise CannotStart(f"{records} lies in the repository; take a folder outside of it")
    return records / commit / f"{check}.json"


def write_record(records: Path, commit: str, check: str, said: str, *, perf_areas: list[str] | None = None) -> Path:
    file = record_file(records, commit, check)
    file.parent.mkdir(parents=True, exist_ok=True)
    told = {"commit": commit, "check": check, "passed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "said": said, "perf_areas": list(perf_areas or [])}
    file.write_text(json.dumps(told, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return file


def _has_record(records: Path, commit: str, check: str) -> bool:
    try:
        told = json.loads(record_file(records, commit, check).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(told, dict) and (told.get("commit"), told.get("check")) == (commit, check)


def _security(records: Path, commit: str, notes: str) -> Iterator[str]:
    file = records / commit / "security-look.txt"
    try:
        lines = [line.strip() for line in file.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError):
        lines = []
    if not lines or not re.fullmatch(r"PASS\s+\S.*", lines[0]):
        yield f"an independent security look at this commit: {file} with PASS and who looked in its first line"
        return
    unread = [line for line in lines[1:] if not re.fullmatch(r"OPEN\s+\S.*", line)]
    found = [line[4:].strip() for line in lines[1:] if line not in unread]
    if unread or not found or "none" in found and len(found) > 1:
        yield f"what the security look left open: after the first line {file} holds only lines with OPEN <words>, or the one line OPEN none"
    for words in found:
        if words != "none" and words not in notes:
            yield f"in the release text the open finding of the security look: {words}"


# --- What GitHub and git say -----------------------------------------------------------------


def _windows(commit: str, records: Path) -> Iterator[str]:
    """A whole run on a computer of ours, or the newest run of ci.yml by hand on this commit, with every part of it."""
    if _has_record(records, commit, "windows"):
        return
    missing = f"Windows: run `uv run python tests/verify.py {commit} --record DIR` there, or a green run of `gh workflow run ci.yml` on this commit"
    fields = "databaseId,event,headSha,status,conclusion"
    code, out = _run(["gh", "run", "list", "-R", _REPO, "--workflow", "ci.yml", "--commit", commit, "--event", "workflow_dispatch", "--json", fields])
    try:
        runs = [run for run in json.loads(out) if run["headSha"] == commit and run["event"] == "workflow_dispatch"] if code == 0 else []
        newest = max(runs, key=lambda run: run["databaseId"], default=None)
        if code:
            yield f"{missing} (gh could not be asked: {' '.join(out.split())[:200]})"
            return
        if newest is None or (newest["status"], newest["conclusion"]) != ("completed", "success"):
            yield missing
            return
        code, out = _run(["gh", "run", "view", str(newest["databaseId"]), "-R", _REPO, "--json", "jobs"])
        passed = {job["name"] for job in json.loads(out)["jobs"] if job["conclusion"] == "success"} if code == 0 else set()
    except (ValueError, KeyError, TypeError):
        yield f"{missing} (the answer of gh could not be read)"
        return
    # A job that was skipped does not turn a run red.
    parts = {(int(m[1]), int(m[2])) for name in passed if (m := re.fullmatch(r"tests \(windows-latest, (\d+)/(\d+)\)", name))}
    total = max((of for _, of in parts), default=0)
    if not total or parts != {(n, total) for n in range(1, total + 1)} or not {"checks (windows-latest)", "every test once (windows-latest)"} <= passed:
        yield "Windows: all parts of the tests, the job that adds them up, and the checks; some were left out of the run"


def _git(version: str, commit: str) -> Iterator[str]:
    code, out = _run(["git", "show", f"{commit}:gungye_wiki/__init__.py"])
    said = re.search(r'^__version__ = "([^"]*)"', out, re.M) if code == 0 else None
    if not said or said[1] != version:
        yield f"the version {version} in the program: this commit calls itself {said[1] if said else 'nothing that can be read'}"
    code, out = _run(["git", "remote", "get-url", "origin"])
    if code or not re.search(rf"[/:]{re.escape(_REPO)}(?:\.git)?/?$", out.strip()):
        yield f"origin has to be {REPO_URL}"
        return
    code, out = _run(["git", "fetch", "--quiet", "origin"])
    if code:
        yield f"a look at origin: {' '.join(out.split())[:200]}"
        return
    code, out = _run(["git", "branch", "--remotes", "--list", "origin/*", "--contains", commit])
    if code or not out.strip():
        yield "the commit on GitHub: no branch there holds it"
    if _run(["git", "merge-base", "--is-ancestor", "origin/main", commit])[0] and _run(["git", "merge-base", "--is-ancestor", commit, "origin/main"])[0]:
        yield "a commit that main can move to: main holds commits that this one does not"
    code, out = _run(["git", "ls-remote", "origin", f"refs/tags/v{version}"])
    if code or out.strip():
        yield f"a number that is still free: v{version} is on GitHub, or GitHub could not be asked"
    if _run(["git", "show-ref", "--verify", "--quiet", f"refs/tags/v{version}"])[0] == 0:
        yield f"a number that is still free: the tag v{version} is on this computer"


_PLACES = """query($owner: String!, $name: String!, $version: String!) { repository(owner: $owner, name: $name) {
  milestones(first: 100, query: $version) { nodes {
    title issues(first: 100) { nodes { labels(first: 20) { nodes { name } } } }
  } }
  pinnedIssues(first: 10) { nodes { issue { title labels(first: 20) { nodes { name } } } } }
} }"""


def _branch(version: str) -> tuple[str, str]:
    """The commit of release/X.Y.Z on GitHub, or nothing and why."""
    ref = f"refs/heads/release/{version}"
    code, out = _run(["git", "ls-remote", "origin", ref])
    if code:
        return "", f"GitHub could not be asked: {' '.join(out.split())[:200]}"
    there = [line.split("\t")[0] for line in out.splitlines() if line.endswith(f"\t{ref}")]
    return (there[0], "") if there else ("", "it is not there")


def _performance(records: Path, commit: str, required: tuple[str, ...]) -> Iterator[str]:
    folder = records / commit
    record = record_file(records, commit, LOAD_SYSTEM.lower())
    areas = json.loads(record.read_text(encoding="utf-8")).get("perf_areas", []) if _has_record(records, commit, LOAD_SYSTEM.lower()) else []
    if not isinstance(areas, list) or not set(required).issubset(a for a in areas if isinstance(a, str)):
        yield f"{record.name}: run verify.py with --perf {' '.join(required)} on {LOAD_SYSTEM}"
    try:
        bench = json.loads((folder / "bench.json").read_text(encoding="utf-8"))
        against = bench["against"]
        rows = bench["measured"]
        if not str(bench["machine"]).startswith(f"{LOAD_SYSTEM} "):
            yield f"bench.json: measure on {LOAD_SYSTEM}"
        if not isinstance(against, str) or not against.strip() or against.strip() == commit:
            yield "bench.json: compare against a different commit"
        if not isinstance(rows, list):
            raise ValueError
        missing_names = set(bench_names_for_areas(required))
        for row in rows:
            missing_names.discard(row["name"])
            for side in ("new", "old"):
                if row[side].get("wrong"):
                    yield f"bench.json: wrong result for {row['name']} ({side})"
        if missing_names:
            yield f"bench.json: missing {', '.join(sorted(missing_names))}"
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        yield f"bench.json: supply a comparison for {' '.join(required)} in {folder}"


def _in_public(version: str, commit: str, records: Path) -> Iterator[str]:
    """What everybody has to be able to see while a version is made."""
    there, why = _branch(version)
    if there != commit:
        yield f"release/{version} on GitHub at this commit: {why or f'it is at {there}'}"
    owner, name = _REPO.split("/")
    code, out = _run(["gh", "api", "graphql", "-f", f"query={_PLACES}", "-f", f"owner={owner}", "-f", f"name={name}", "-f", f"version=v{version}"])
    milestones: list[str] = []
    pinned: list[str] = []
    try:
        told = json.loads(out)["data"]["repository"] if code == 0 else None
        milestones = [one["title"] for one in told["milestones"]["nodes"]] if told else []
        pinned = [one["issue"]["title"] for one in told["pinnedIssues"]["nodes"]] if told else []
    except (ValueError, KeyError, TypeError):
        told, out = None, "the answer of gh could not be read"
    if told is None:
        yield f"the milestone and the pinned issue: GitHub could not be asked: {' '.join(out.split())[:200]}"
        return
    if f"v{version}" not in milestones:
        yield f"the milestone v{version} on GitHub"
    matches = re.compile(rf"(?<![\d.]){re.escape(version)}(?!\.?\d)")
    if not any(matches.search(title) for title in pinned):
        yield f"a pinned issue with {version} in its title"
    issues = [node["issue"] for node in told["pinnedIssues"]["nodes"] if matches.search(node["issue"]["title"])]
    for milestone in told["milestones"]["nodes"]:
        if milestone["title"] == f"v{version}":
            issues.extend((milestone.get("issues") or {}).get("nodes") or [])
    try:
        required_perf = perf_labels_from_github(
            label.get("name", "") for issue in issues for label in ((issue.get("labels") or {}).get("nodes") or [])
        )
    except ValueError as exc:
        yield str(exc)
        return
    if required_perf:
        yield from _performance(records, commit, required_perf)



def _every_system(version: str) -> bool:
    return version in ON_EVERY_SYSTEM or int(version.split(".")[0]) >= 1


def not_run(version: str, commit: str, records: Path) -> Iterator[str]:
    """The systems that this version does without."""
    if _every_system(version):
        return
    if not _has_record(records, commit, "linux"):
        yield "Linux: no whole run on this commit; the release text has to say so"
    for why in _windows(commit, records):
        yield f"not run, and the release text has to say so: {why}"


def missing(version: str, commit: str, notes: Path, records: Path, words: list[re.Pattern[str]]) -> list[str]:
    """`commit` is the full id. Everything is looked at, so that one call names all there is to do."""
    found = []
    try:
        text = notes.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    if not text.strip():
        found.append(f"the release text: {notes} is not there or empty")
    elif commit not in text:
        found.append(f"the full commit in the release text: {commit}")
    if len(text) > MAX_CHARS:
        found.append(f"a release text that GitHub takes: this one has {len(text)} characters, {MAX_CHARS} are allowed")
    private = [str(n) for n, line in enumerate(text.splitlines(), 1) if any(word.search(line) for word in words)]
    if private:
        found.append(f"a release text without private words: look at line {', '.join(private)}")
    every_system = _every_system(version)
    found += [f"{name}: run {command}" for check, name, command in (
        ("macos", "macOS", f"`uv run python tests/verify.py {commit} --record DIR` on a Mac"),
        ("linux", "Linux", f"`uv run python tests/verify.py {commit} --record DIR` on Linux and copy the record here"),
        (APPLE_GIT, "Apple's git", f"`uv run python tests/check_release.py apple-git {commit} --records DIR` on a Mac"),
    ) if (every_system or check != "linux") and not _has_record(records, commit, check)]
    return [*found, *_security(records, commit, text), *(_windows(commit, records) if every_system else ()), *_git(version, commit), *_in_public(version, commit, records), *_examples(commit)]


def _examples(commit: str) -> Iterator[str]:
    """The public example repository, as a fresh shallow clone shows it, has to hold the examples of this commit."""
    import publish_examples

    what = f"the examples of this commit in {publish_examples.URL}"
    with tempfile.TemporaryDirectory(prefix="anchorwiki-examples-", ignore_cleanup_errors=True) as made:
        folder = Path(made) / "examples"
        code, out = _run(["git", "clone", "--quiet", "--depth", "1", f"{publish_examples.URL}.git", str(folder)], limit=300)
        if code:
            yield f"{what}: it could not be cloned: {' '.join(out.split())[:200]}"
            return
        try:
            found = publish_examples.differences(folder, commit, ROOT)
        except (publish_examples.Stop, OSError, ValueError) as why:
            yield f"{what}: they could not be compared: {why}"
            return
    if found:
        yield f"{what}: {len(found)} differ ({'; '.join(found[:3])}); `uv run python tests/publish_examples.py FOLDER` with a clone of it, then push there"


# --- Bringing merged work to GitHub ------------------------------------------------------------


def _unfit(version: str, commit: str, there: str, words: list[re.Pattern[str]], authors: list[str]) -> Iterator[str]:
    """Why the commits that GitHub does not have yet must not go there. An address or a word is never printed."""
    if _run(["git", "merge-base", "--is-ancestor", there, commit])[0]:
        yield f"a commit that release/{version} can move to: it is at {there} on GitHub; merge that in first"
        return
    new = f"{there}..{commit}"
    code, out = _run(["git", "log", "--format=%h%x09%ae%x09%ce", new])
    people = [line.split("\t") for line in out.splitlines()]
    if code or not people or any(len(one) != 3 for one in people):
        yield "the authors of the new commits: git could not be asked"
    else:
        known = {"noreply@github.com", *(one.lower() for one in authors)}
        for short, *addresses in people:
            if any(one.lower() not in known and not one.lower().endswith("@users.noreply.github.com") for one in addresses):
                yield f"an address that all may see, as author and committer of {short} (one that may be seen: --author ADDRESS)"
    from verify import places_with  # it imports this file

    plain = ["git", "-c", "core.quotePath=false"]
    asked = [_run(command) for command in (
        [*plain, "log", "-p", "-c", "--text", "--no-color", "--no-ext-diff", "--no-textconv", "--format=%x1e%h", new],
        ["git", "log", "--format=%x1e%h%n%an%n%cn%n%B", new],
    )]
    if any(code for code, _ in asked):
        yield "a comparison with the private words: git could not be asked"
    else:
        for place in places_with(words, "", asked[0][1], asked[1][1])[0]:
            yield f"new commits without private words: look at {place}"
    if _run(["git", "branch", "--all", "--contains", commit])[1].strip() == "":
        yield "a branch here that holds this commit: the security look reads branches"
    code, out = _run([sys.executable, "scripts/security_audit.py", "--include-git-history"], limit=600)
    if code:
        yield f"a security look that passes (exit {code}): uv run scripts/security_audit.py --include-git-history"


def push(version: str, commit: str, words: list[re.Pattern[str]], authors: list[str]) -> int:
    for which in ([], ["--push"]):
        code, out = _run(["git", "remote", "get-url", *which, "origin"])
        if code or not re.search(rf"[/:]{re.escape(_REPO)}(?:\.git)?/?$", out.strip()):
            raise CannotStart(f"origin has to be {REPO_URL}")
    code, out = _run(["git", "fetch", "--quiet", "origin"])
    there, why = _branch(version) if code == 0 else ("", f"GitHub could not be asked: {' '.join(out.split())[:200]}")
    if there == commit:
        print(f"ok release/{version} is at {commit} already")
        return 0
    found = list(_unfit(version, commit, there, words, authors)) if there else [f"release/{version} on GitHub: {why}"]
    for problem in found:
        print(f"MISSING {problem}")
    if found:
        print(f"nothing was pushed: {len(found)} missing for {commit}")
        return 1
    # No tag goes along, whatever the settings of git say: `tag` and the owner decide about those.
    code, out = _run(["git", "push", "--no-follow-tags", "origin", f"{commit}:refs/heads/release/{version}"], limit=600)
    if code or _branch(version)[0] != commit:
        print(f"FAIL git push: {out.strip()[-1000:]}", file=sys.stderr)
        return 1
    print(f"ok release/{version} is at {commit}")
    return 0


# --- Apple's git -----------------------------------------------------------------------------


def apple_git(commit: str, records: Path) -> int:
    """A Mac without Homebrew has only this git, and its own settings file once stopped the first question there."""
    if platform.system() != "Darwin":
        raise CannotStart("Apple's git is on a Mac only")
    file = record_file(records, commit, APPLE_GIT)
    file.unlink(missing_ok=True)  # what counts is the last run
    with tempfile.TemporaryDirectory(prefix="gungye-wiki-apple-git-") as made:
        place = Path(made).resolve()
        clone = place / "gungye-wiki"
        # The settings of git stay those of this computer: they are what is tried. Those of Gungye Wiki are new, as on a first day.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GUNGYE_WIKI_")) and k not in ("VIRTUAL_ENV", "CLAUDE_PROJECT_DIR")}
        env |= {"PATH": f"/usr/bin{os.pathsep}{env.get('PATH', '')}", "GUNGYE_WIKI_CONFIG_DIR": str(place / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(place / "cache"), "PYTHONUTF8": "1", RUNS: "1"}
        code, git = _run(["git", "--version"], place, env)
        if code or "Apple Git" not in git:
            raise CannotStart(f"/usr/bin/git is not Apple's: {git.strip()}")
        steps = (
            (["git", "clone", "--quiet", f"{REPO_URL}.git", str(clone)], place),
            (["git", "fetch", "--quiet", str(ROOT), commit], clone),
            (["git", "checkout", "--quiet", "-B", "main", commit], clone),
            (["uv", "run", "python", "-m", "unittest", *_APPLE_TESTS], clone),
            (["uv", "run", "scripts/install.py", "--verify"], clone),
            (["uv", "run", "scripts/answer.py", "--kb", "examples/shop/kb", "환불 가능 기간은 어디서 검사해?"], clone),
        )
        for command, folder in steps:
            code, out = _run(command, folder, env, limit=900)
            print(f"{'ok' if code == 0 else f'FAIL exit={code}'} {' '.join(command[:4])}", flush=True)
            if code:
                print(out[-3000:], file=sys.stderr)
                return 1
    print(f"ok {write_record(records, commit, APPLE_GIT, git.strip())}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Say what is missing before a commit of Gungye Wiki may get its version tag.")
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb, about in (("apple-git", "do the steps with the git that comes with macOS, and record it"),
                        ("ready", "name all that is missing; changes nothing"), ("tag", "make the tag here when nothing is missing; pushes nothing"),
                        ("push", "bring merged work to release/X.Y.Z on GitHub when nothing speaks against it")):
        one = verbs.add_parser(verb, help=about)
        if verb != "apple-git":
            one.add_argument("version", help="X.Y.Z, without v")
        one.add_argument("commit")
        if verb in ("ready", "tag"):
            one.add_argument("--notes", required=True, type=Path, metavar="FILE", help="the text of the release")
        if verb != "apple-git":
            one.add_argument("--private-words", required=True, type=Path, metavar="FILE", help="regular expressions, one on each line, in a file outside the repository")
        if verb == "push":
            one.add_argument("--author", action="append", default=[], metavar="ADDRESS", help="an address of an author that may be seen by all; may be given again")
            continue
        one.add_argument("--records", required=True, type=Path, metavar="DIR", help="a folder outside the repository")
    args = parser.parse_args(argv)
    if os.environ.get(RUNS):
        print("FAILED could not start: another script of ours that is running started this one", file=sys.stderr)
        return 2
    try:
        commit = full_id(args.commit)
        if args.verb != "push":
            record_file(args.records, commit, APPLE_GIT)
        if args.verb == "apple-git":
            return apple_git(commit, args.records)
        if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
            raise CannotStart(f"{args.version} is no X.Y.Z")
        if args.verb == "push":
            return push(args.version, commit, private_words(args.private_words, ROOT), args.author)
        found = missing(args.version, commit, args.notes, args.records, private_words(args.private_words, ROOT))
    except CannotStart as why:
        print(f"FAILED could not start: {why}", file=sys.stderr)
        return 2
    for note in not_run(args.version, commit, args.records):
        print(f"NOTE {note}")
    for problem in found:
        print(f"MISSING {problem}")
    if found:
        print(f"no tag: {len(found)} missing for {commit}")
        return 1
    print(f"ok nothing is missing for {commit} as {args.version}")
    if args.verb == "tag":
        code, out = _run(["git", "tag", "-a", f"v{args.version}", commit, "-m", f"Gungye Wiki {args.version}"])
        if code:
            print(f"FAIL git tag: {out.strip()}", file=sys.stderr)
            return 1
        print(f"tag v{args.version} is made on this computer only; to publish it: git push origin refs/tags/v{args.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
