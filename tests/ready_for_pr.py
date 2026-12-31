"""Is this branch ready for a pull request? `uv run --extra map --extra ddl python tests/ready_for_pr.py`

It looks at what is committed: the name of the branch, the newest `release/X.Y.Z`, the sign-off of every commit, files that
are generated or belong to the maintainers, new comments that tell history, the size of what an AI program reads at each start,
tokens and keys, and the tests that belong to the changed files. A new file brings the tests that walk over its folder, and a
function that takes other arguments the tests that put something in its place. Each line
says `ok` or `MISSING`, and below it stands the command that repairs it. It changes nothing in your folder and sends
nothing; the only thing it asks the network for is the newest `release/X.Y.Z`.

Which version? The one whose branch yours was made from; git remembers it, and the first line says it. When git does not
know, it stops and asks for `--base release/X.Y.Z`. The milestone of the issue names it: v0.4.0 is release/0.4.0.

The tests run in a copy of your commit, on macOS, Linux and Windows alike. When they would take much longer than a
minute, the rest is named and left to the pull request, where every test runs.

`--no-tests` leaves the tests out. `--base-commit REF` compares with a commit that is here already, without the network.
In CI the job `ready` runs the same with `--no-tests`, because every test runs beside it.

Exit codes: 0 ready, 1 something is missing, 2 it could not look.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tokenize
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import verify  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import REPO_URL  # noqa: E402

NAME = re.compile(r"(?:feat|fix|perf|docs)/(?!.*\b(?:second|third|next|tip)\b)[a-z]+(?:-[a-z]+){1,3}")
RELEASE = r"release/\d+\.\d+\.\d+"
SECONDS = 150.0  # of the slowest system, for all chosen tests together; three run at a time
ALWAYS = ("test_layers", "test_own_settings", "test_projection", "test_workflows", "test_untrusted_folders")  # they read the whole source
# These read the whole source too. They need the packages of the group dev or half a minute, so the pull request runs them.
WHOLE_SOURCE = ("test_every_output_is_masked", "test_fewer_regular_expressions", "test_index_number", "test_mypy_errors", "test_printed_commands", "test_reserved_links")
MAINTAINERS = ("CHANGELOG.md", "gungye_wiki/__init__.py")  # the sentence for the first goes into the text of the pull request
# What starts by itself, or before anybody has read it, when a reviewer opens the branch with an AI program, runs a test or lets CI run.
STARTS = re.compile(r"\.github/.*|(?:.*/)?hooks/.*|(?:.*/)?hooks\.json|(?:.*/)?\.?mcp\.json|\.[a-z]+/(?:settings(?:\.local)?\.json|config\.toml)|\.[a-z]+-plugin/.*|gemini-extension\.json"
                    r"|(?:.*/)?(?:pyproject\.toml|uv\.(?:lock|toml)|\.python-version|sitecustomize\.py)|lsp-servers\.toml|tests/(?:__init__|ready_for_pr|verify)\.py")
ELSEWHERE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")  # a hook of git sets them; the rest is how the user reaches the network
PARSERS = ("tree_sitter", "tree_sitter_html", "yaml", "sqlglot")  # of the extras map and ddl; without them tests fail that have nothing to do with the change
HISTORY = re.compile(r"(?<![\w&])#\d{1,5}(?![0-9A-Za-z])|\bGH-\d+|(?:\b(?:issues?|PR)|이슈)[ /#]*\d+|\bpull/\d+|(?<![\w.])v?\d+\.\d+\.\d+(?!\.?\d)", re.I)  # the number of an issue or of a version; an address such as 127.0.0.1 and a color of six digits are neither
SAID = {"ok": "ok     ", "missing": "MISSING", "note": "note   "}


class CannotLook(Exception):
    pass


def git(*args: str, cwd: Path | None = None, may_fail: bool = False) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ELSEWHERE} | {"GIT_TERMINAL_PROMPT": "0"}
    try:
        done = subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=cwd or ROOT, env=env, capture_output=True, encoding="utf-8", errors="replace")
    except OSError as why:
        raise CannotLook(f"git did not start: {why}") from None
    if done.returncode and not may_fail:
        raise CannotLook(f"git {args[0]} ended with {done.returncode}: {done.stderr.strip()[-400:]}")
    return "" if done.returncode else done.stdout


class Look:
    """What was seen, line by line, with the command that repairs it."""

    def __init__(self, commit: str, base: str, base_commit: str, branch: str, open_already: bool = False) -> None:
        self.commit, self.base, self.base_commit, self.branch, self.open_already = commit, base, base_commit, branch, open_already
        self.lines: list[tuple[str, str, str]] = []
        self.start = git("merge-base", base_commit, commit, may_fail=True).strip()
        if not self.start and git("rev-parse", "--is-shallow-repository").strip() == "true":
            raise CannotLook(f"this clone holds only a part of the history. Run: git fetch --unshallow {REPO_URL}.git {base}")
        if not self.start:
            raise CannotLook(f"this branch and {base} have no commit in common; make a new branch from {base}, as docs/contributing/first-contribution.md says")
        # What the branch brings. A commit of the base that was merged into it is not among them.
        self.changed = [name for name in git("diff", "--name-only", "--no-renames", "-z", f"{base_commit}...{commit}").split("\0") if name]

    def say(self, how: str, what: str, repair: str = "") -> None:
        self.lines.append((how, what, repair))

    def goes_to(self, how: str) -> None:
        if re.fullmatch(RELEASE, self.base):
            self.say("ok", f"compared with {self.base}, {how}")
        else:
            self.say("missing", f"the pull request goes to {self.base}; work goes to the branch that the milestone of its issue names, v0.4.0 is release/0.4.0",
                     "press Edit beside the title of the pull request and change the base; not open yet? then run this again with --base release/X.Y.Z")

    def name(self) -> None:
        if NAME.fullmatch(self.branch):
            self.say("ok", f"the branch is called {self.branch}")
        elif self.open_already:  # GitHub itself calls an edit on the web page patch-1, and nobody can rename the branch of an open pull request
            self.say("note", f"the branch is called {self.branch}, which does not follow the rule. Leave it: whoever merges writes a name that does into the message")
        elif self.branch in ("", "main", "next") or re.fullmatch(RELEASE, self.branch):
            self.say("missing", f"the work is on {self.branch or 'no branch'}; it needs a branch of its own", "git switch -c feat/say-what-changes")
        else:
            self.say("missing", f"the branch is called {self.branch}; wanted: feat/, fix/, perf/ or docs/ and two to four English words in small letters that say what changes, no numbers",
                     "git branch -m feat/say-what-changes   (is a pull request open already? then leave the name)")

    def newest(self) -> None:
        behind = int(git("rev-list", "--count", f"{self.commit}..{self.base_commit}").strip())
        if not behind:
            self.say("ok", f"it stands on the newest {self.base}")
            return
        merge = f"git fetch {REPO_URL} {self.base}, then: git merge --signoff FETCH_HEAD"
        clash = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", "--no-messages", self.commit, self.base_commit], cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace")
        if clash.returncode == 1:
            files = ", ".join(clash.stdout.split("\n")[1:6]).strip(", ")
            self.say("missing", f"{self.base} has moved by {behind} and both changed: {files}", merge + ", repair the files, git add, git commit -s")
        else:
            self.say("note", f"{self.base} has moved by {behind}; nothing collides" + ("" if clash.returncode == 0 else " as far as this git can tell"), merge)

    def committed(self) -> None:
        count = int(git("rev-list", "--count", "--no-merges", f"{self.base_commit}..{self.commit}").strip())
        if not count:
            self.say("missing", "there is no commit on this branch yet", "git add <your files>, then: git commit -s")
            return
        unsigned = [one for one in git("rev-list", "--no-merges", f"{self.base_commit}..{self.commit}").split()
                    if not git("log", "-1", "--format=%(trailers:key=Signed-off-by)", one).strip()]
        if unsigned:
            self.say("missing", f"no Signed-off-by in {', '.join(one[:9] for one in unsigned[:5])}" + (", ..." if len(unsigned) > 5 else ""),
                     f"git rebase --signoff {self.start[:12]}   (pushed already? then: git push --force-with-lease, to your own branch only)")
        else:
            self.say("ok", f"Signed-off-by in {count} commit(s)")

    def left_behind(self) -> None:
        """What lies in the folder and is in no commit: the pull request would not hold it."""
        names = [line[3:] for line in git("status", "--porcelain", "-z", "--untracked-files=all").split("\0") if len(line) > 3]
        if names:
            self.say("missing", f"{len(names)} file(s) are not committed: {', '.join(names[:5])}" + (", ..." if len(names) > 5 else ""), "git add <the files that belong to it>, then: git commit -s")

    def others(self) -> None:
        """Files that a pull request from outside leaves to the maintainers, or that a program writes."""
        for name in (name for name in MAINTAINERS if name in self.changed):
            if name == "gungye_wiki/__init__.py" and self.version_moved_unchanged(name):
                continue
            why = "write the sentence into the text of the pull request; a maintainer brings it here" if name == "CHANGELOG.md" else "the number of the version changes with a release"
            self.say("missing", f"{name} is changed: {why}", f"git checkout {self.start[:12]} -- {name}, then: git commit -s")

    def version_moved_unchanged(self, name: str) -> bool:
        """Allow the package move while keeping version edits reserved for maintainers."""
        previous = "kagkit/__init__.py"
        if previous not in self.changed:
            return False
        old = git("rev-parse", "--verify", f"{self.start}:{previous}", may_fail=True)
        return bool(
            old
            and not git("rev-parse", "--verify", f"{self.start}:{name}", may_fail=True)
            and not git("rev-parse", "--verify", f"{self.commit}:{previous}", may_fail=True)
            and old == git("rev-parse", "--verify", f"{self.commit}:{name}", may_fail=True)
        )

    def starts(self) -> None:
        """Nothing is wrong with such a change; whoever fetches the branch reads these files first."""
        names = [name for name in self.changed if STARTS.fullmatch(name)]
        if names:
            self.say("note", f"this branch changes files that run on other computers: {', '.join(names)}", "a reviewer reads them on GitHub before fetching the branch; say in the pull request why they change")

    def ran(self, *command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, *command], cwd=self.folder, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=self.env())

    def size(self) -> None:
        """An AI program reads the rules and the line of each skill at every start, whatever it is asked."""
        done = self.ran("scripts/skill_share.py", "budget")
        try:
            told = json.loads(done.stdout)
            what = f"what an AI program reads at each start has {told['always_total_bytes']} bytes, {told['max_always_bytes']} are allowed"
        except (ValueError, KeyError, TypeError):
            what = "the size of what an AI program reads at each start could not be measured: " + " | ".join((done.stdout + done.stderr).split("\n")[-4:]).strip(" |")[-600:]
            self.say("missing", what, "uv run scripts/skill_share.py budget")
            return
        self.say("missing" if done.returncode else "ok", what, "shorten agent-src/instructions.md or a description in agent-src/skills/, then: uv run scripts/project.py" if done.returncode else "")

    def comments(self) -> None:
        """Comments and docstrings say what the code does now. A number can be right there, so this only names the lines."""
        found = []
        for name, added in added_lines(git("diff", "--unified=0", "--no-renames", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", f"{self.base_commit}...{self.commit}", "--", "*.py")).items():
            found += [f"{name}:{line} ({number})" for line, number in history_in(git("show", f"{self.commit}:{name}")) if line in added]
        if found:
            self.say("note", f"{len(found)} new comment line(s) name an issue or a version: {', '.join(found[:10])}" + (", ..." if len(found) > 10 else ""),
                     "say what the code does now and why; what was before goes into the text of the pull request. Only a deprecated mark keeps its version")
        else:
            self.say("ok", "no new comment names an issue or a version")

    def checked(self, good: str, bad: str, repair: str, *command: str) -> None:
        done = self.ran(*command)
        if done.returncode:
            said = [line.strip() for line in (done.stdout + done.stderr).splitlines() if line.strip()]
            self.say("missing", f"{bad}: " + " | ".join(said[-6:])[-600:], repair)
        else:
            self.say("ok", good)

    def env(self) -> dict[str, str]:
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GUNGYE_WIKI_", "ANCHORWIKI_", "KAG_")) and k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}
        own = {"GUNGYE_WIKI_CONFIG_DIR": str(self.folder.parent / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.folder.parent / "cache")}
        own |= {"GIT_CONFIG_GLOBAL": str(self.folder.parent / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}  # a user who signs every commit is asked nothing
        return clean | own | {"PYTHONUTF8": "1", verify.RUNS: "1"}

    def copy(self, place: Path) -> None:
        """A clone of the commit. The examples read a branch main, and the address says whose repository it is."""
        self.folder = place / "copy"
        git("clone", "--quiet", "--no-checkout", "--no-tags", str(ROOT), str(self.folder), cwd=place)
        git("checkout", "--quiet", "-B", "main", self.commit, cwd=self.folder)
        git("remote", "remove", "origin", cwd=self.folder)  # and with it the other branches: what lies there is not in this pull request
        git("remote", "add", "origin", f"{REPO_URL}.git", cwd=self.folder)
        (place / "gitconfig").touch()

    def tests(self, place: Path) -> None:
        run, left = tests_between(self.base_commit, self.commit, self.folder / "tests")
        logs, processes, begun = place / "logs", verify.Processes(), time.monotonic()
        logs.mkdir()

        def one(name: str) -> tuple[str, int, Path]:
            log = logs / f"{name}.log"
            return name, processes.run(verify.command_for(sys.executable, f"{name}.py", []), self.folder, self.env(), log), log

        with ThreadPoolExecutor(min(3, os.cpu_count() or 1)) as pool:
            try:
                done = [result.result() for result in [pool.submit(one, name) for name in run]]
            except BaseException:
                processes.stop()
                pool.shutdown(wait=False, cancel_futures=True)
                raise
        for name, code, log in done:
            if code:
                text = log.read_text(encoding="utf-8", errors="replace")
                failed = re.findall(r"^(?:FAIL|ERROR): .*$|^\w*(?:Error|Exception)\b.*$", text, re.M)[:4] or text.splitlines()[-3:]
                self.say("missing", f"{name} fails: " + " | ".join(line[:200] for line in failed), f"uv run python -m unittest discover -s tests -p {name}.py")
        good = sum(not code for _, code, _ in done)
        self.say("ok" if good == len(done) else "note", f"{good} of {len(done)} test files pass that belong to your change ({time.monotonic() - begun:.0f} s): {', '.join(run)}")
        if left:
            self.say("note", f"{len(left)} more test files name what you changed and run in the pull request only: {', '.join(left[:8])}" + (", ..." if len(left) > 8 else ""))
        if any(name.startswith(("gungye_wiki/", "scripts/")) for name in self.changed) and not any(name.startswith("tests/test_") for name in self.changed):
            self.say("note", "the code changed and no test did; a reviewer asks for one, unless only a comment or a text changed", "add a test that fails without your change: tests/test_<what it is about>.py")


def added_lines(diff: str) -> dict[str, set[int]]:
    """The numbers of the lines that a diff without context adds, for each file."""
    lines: dict[str, set[int]] = {}
    name, header = "", False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            name, header = "", True
        elif header and line.startswith("+++ b/"):
            name = line[6:].rstrip("\t")  # git ends a name with a space in it so
        elif part := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line):
            header = False
            if name:
                first = int(part[1])
                lines.setdefault(name, set()).update(range(first, first + int(part[2] or 1)))
    return lines


def history_in(source: str) -> list[tuple[int, str]]:
    """The lines of comments and docstrings that name an issue or a version, with what they name. A mark `deprecated` may, with all of its paragraph."""
    try:
        tree = ast.parse(source)
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, ValueError, tokenize.TokenError):
        return []  # its tests say what is wrong with it
    paragraphs: list[list[tuple[int, str]]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node, clean=False) is not None:
            text = ast.get_source_segment(source, node.body[0]) or ""
            paragraphs.append([])
            for number, line in enumerate(text.split("\n"), node.body[0].lineno):
                if line.strip():
                    paragraphs[-1].append((number, line))
                else:
                    paragraphs.append([])
    lines = source.split("\n")
    above = 0  # the line of the comment before, when it has a line to itself
    for token in (token for token in tokens if token.type == tokenize.COMMENT):
        number, column = token.start
        alone = not lines[number - 1][:column].strip()
        if not alone or not above or above != number - 1:
            paragraphs.append([])
        paragraphs[-1].append((number, token.string))
        above = number if alone and token.string.strip("# \t") else 0
    return sorted((number, found[0]) for part in paragraphs if not any("deprecated" in line.lower() for _, line in part)
                  for number, line in part if (found := HISTORY.search(line)))


def _parsed(source: str) -> ast.Module:
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return ast.Module([], [])  # its tests say what is wrong with it


def walks(source: str) -> set[tuple[str, str, str]]:
    """(folder of the repository, how, pattern) for each place where a test lists files: `(ROOT / "gungye_wiki").rglob("*.py")`
    is ("gungye_wiki", "rglob", "*.py"). Folders from a loop, `for top in ("gungye_wiki", "scripts")`, count each. A folder that
    is a parameter or an attribute of a class is not followed."""
    tree = _parsed(source)
    values: dict[str, list[ast.expr]] = {}
    loops: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in (target for target in node.targets if isinstance(target, ast.Name)):
                values.setdefault(target.id, []).append(node.value)
        elif isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.target, ast.Name):
            loops.setdefault(node.target.id, []).append(node.iter)

    def paths(node: ast.expr, seen: frozenset[str]) -> set[str | PurePosixPath]:
        """What it can be: a path from the top of the repository, or a word."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return {PurePosixPath("tests/this.py")}
            if node.id == "ROOT" and node.id not in values:  # from another test file
                return {PurePosixPath(".")}
            if node.id in seen:
                return set()
            seen |= {node.id}
            return {one for value in values.get(node.id, []) for one in paths(value, seen)} | {one for value in loops.get(node.id, []) for one in items(value, seen)}
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return {left / right for left in paths(node.left, seen) if isinstance(left, PurePosixPath) for right in paths(node.right, seen)}
        if isinstance(node, ast.IfExp):
            return paths(node.body, seen) | paths(node.orelse, seen)
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return {one.parent for one in paths(node.value, seen) if isinstance(one, PurePosixPath)}
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents" and isinstance(node.slice, ast.Constant):
            above = [list(one.parents) for one in paths(node.value.value, seen) if isinstance(one, PurePosixPath)]
            return {one[node.slice.value] for one in above if isinstance(node.slice.value, int) and 0 <= node.slice.value < len(one)}
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in ("Path", "str") and len(node.args) == 1:
                return paths(node.args[0], seen)
            if name in ("resolve", "absolute") and isinstance(node.func, ast.Attribute):
                return paths(node.func.value, seen)
        return set()

    def items(node: ast.expr, seen: frozenset[str]) -> set[str | PurePosixPath]:
        """What a loop over it gives; for a listed folder the folder itself stands for all that is in it."""
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return {one for part in node.elts for one in paths(part, seen)}
        if isinstance(node, ast.Name) and node.id not in seen:
            return {one for value in values.get(node.id, []) for one in items(value, seen | {node.id})}
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in ("sorted", "list", "set", "tuple") and node.args:
                return items(node.args[0], seen)
            return {folder for folder, _, _ in listed(node, seen)}
        return set()

    def listed(node: ast.Call, seen: frozenset[str]) -> set[tuple[PurePosixPath, str, str]]:
        if not isinstance(node.func, ast.Attribute):
            return set()
        how = node.func.attr
        if how in ("glob", "rglob", "iterdir"):
            place = node.func.value
            pattern = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) else "*"
            how = how if how != "iterdir" and node.args and isinstance(node.args[0], ast.Constant) else "all"
        elif how in ("walk", "scandir", "listdir") and isinstance(node.func.value, ast.Name) and node.func.value.id == "os" and node.args:
            place, how, pattern = node.args[0], "all", "*"
        else:
            return set()
        return {(folder, how, pattern) for folder in paths(place, seen) if isinstance(folder, PurePosixPath)}

    return {(folder.as_posix(), how, pattern) for node in ast.walk(tree) if isinstance(node, ast.Call) for folder, how, pattern in listed(node, frozenset())}


def lists(walk: tuple[str, str, str], name: str) -> bool:
    """Whether such a walk comes to this file."""
    folder, how, pattern = walk
    path = PurePosixPath(name)
    if folder != "." and PurePosixPath(folder) not in path.parents:
        return False
    if how == "all":
        return True
    if how == "rglob" or "**" in pattern:
        return fnmatch.fnmatchcase(path.name, pattern.rpartition("/")[2])
    inside, parts = path.relative_to(folder).parts, pattern.split("/")
    return len(inside) == len(parts) and all(map(fnmatch.fnmatchcase, inside, parts))


def altered(old: str, new: str) -> set[str]:
    """The functions that take other arguments than before or are gone. A class stands for its `__init__`."""
    def arguments(node: ast.AST, inside: str = "") -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.setdefault(inside.rstrip(".") if child.name == "__init__" else inside + child.name, []).append(ast.dump(child.args))
            elif isinstance(child, (ast.ClassDef, ast.If, ast.Try, ast.With)):
                for name, had in arguments(child, f"{inside}{child.name}." if isinstance(child, ast.ClassDef) else inside).items():
                    found.setdefault(name, []).extend(had)
        return found

    tree = _parsed(new)
    if new.strip() and not tree.body:
        return set()
    now = arguments(tree)
    return {name.rpartition(".")[2] for name, had in arguments(_parsed(old)).items() if now.get(name) != had}


def stand_ins(source: str) -> set[str]:
    """The names in whose place a test puts something, with `mock.patch` or `module.name = ...`. What it puts in the
    place of a part of Python itself is left out; so is a class of the test that only looks like one of ours."""
    tree, modules = _parsed(source), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {one.asname or one.name.partition(".")[0]: one.name for one in node.names}
        elif isinstance(node, ast.ImportFrom):
            modules |= {one.asname or one.name: node.module or "" for one in node.names}

    def foreign(name: str) -> bool:
        return name.partition(".")[0] in sys.stdlib_module_names

    def root(node: ast.expr) -> str:
        while isinstance(node, ast.Attribute):
            node = node.value
        return node.id if isinstance(node, ast.Name) else ""

    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in (target for target in node.targets if isinstance(target, ast.Attribute)):
                if (module := modules.get(root(target))) and not foreign(module):
                    found.add(target.attr)
        elif isinstance(node, ast.Call) and node.args:
            called, first = ast.unparse(node.func), node.args[0]
            if re.search(r"(?:^|\.)patch$", called) and isinstance(first, ast.Constant) and isinstance(first.value, str) and not foreign(first.value):
                found.add(first.value.rpartition(".")[2])
            elif re.search(r"(?:^|\.)patch\.(?:object|multiple)$", called) and not foreign(modules.get(root(first), "")):
                if called.endswith("multiple"):
                    found |= {one.arg for one in node.keywords if one.arg}
                elif len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    found.add(node.args[1].value)
    return found


def tests_for(changed: list[str], tests: Path, added: Iterable[str] = (), altered: Iterable[str] = ()) -> tuple[list[str], list[str]]:
    """(those to run now, those left to the pull request): changed tests, the ones that read the whole source, those that walk
    over the folder of an `added` file or put something in the place of an `altered` function, then the ones
    that name a changed file, the most special first. Seconds were measured on Windows, the slowest system."""
    files = {path.stem: path.read_text(encoding="utf-8") for path in sorted(tests.glob("test_*.py"))}
    points = dict.fromkeys(files, 0)
    for name in changed:
        path = Path(name)
        if path.parts[0] == "tests" and path.stem in points:
            points[path.stem] += 1000
            continue
        module = ".".join(path.with_suffix("").parts)
        package, _, last = module.rpartition(".")
        exact = [name, module, f"from {package} import {last}"] + ([path.name] if path.suffix != ".py" or path.parts[0] == "scripts" else [])
        # A test may use the test of the file, and a hook is loaded from its folder.
        exact += [f"tests.test_{path.stem} import"] + ([f"import {path.stem}"] if path.parts[0] == "agent-src" else [])
        near = [f"{path.parent.as_posix()}/", f"{package}."] if len(path.parts) > 2 else []
        for test, text in files.items():
            points[test] += 100 * any(word in text for word in exact) + any(word in text for word in near)
    for test in ALWAYS:
        if test in points:
            points[test] += 500
    added, altered = list(added), set(altered)
    for test, text in files.items():
        if altered and altered & stand_ins(text) or added and any(lists(walk, name) for walk in walks(text) for name in added):
            points[test] += 500
    seconds = verify.weights(tests, [f"{name}.py" for name in files])
    run, left, total = [], [], 0.0
    for test in sorted((name for name in files if points[name]), key=lambda name: (-points[name], seconds[f"{name}.py"], name)):
        took = seconds[f"{test}.py"]
        if points[test] >= 500 or total + took <= SECONDS:
            run.append(test)
            total += took
        else:
            left.append(test)
    return run, left


def tests_between(base: str, commit: str, tests: Path) -> tuple[list[str], list[str]]:
    """What `tests_for` says of all that `commit` changed since it left `base`."""
    def names(*options: str) -> list[str]:
        return [name for name in git("diff", "--name-only", "--no-renames", *options, "-z", f"{base}...{commit}").split("\0") if name]

    changed, start = names(), git("merge-base", base, commit).strip()
    others = {function for name in changed if name.endswith(".py") and not name.startswith("tests/")
              for function in altered(git("show", f"{start}:{name}", may_fail=True), git("show", f"{commit}:{name}", may_fail=True))}
    return tests_for(changed, tests, names("--diff-filter=A"), others)


def _repo_urls() -> tuple[str, ...]:
    primary = f"{REPO_URL}.git"
    owner_prefix = primary.rsplit("/", 1)[0] + "/"
    origin = git("remote", "get-url", "origin", may_fail=True).strip()
    if origin.startswith(owner_prefix):
        fallback = origin if origin.endswith(".git") else f"{origin}.git"
        if fallback != primary:
            return (primary, fallback)
    return (primary,)


def open_releases() -> list[str]:
    """The release branches of the repository itself; none when it cannot be asked."""
    for url in _repo_urls():
        said = git("ls-remote", "--heads", url, "refs/heads/release/*", may_fail=True)
        names = [name for line in said.splitlines() if re.fullmatch(RELEASE, name := line.split("refs/heads/")[-1])]
        if names:
            return names
    return []


def where_it_goes(asked: str | None, branch: str) -> tuple[str, str]:
    """(the branch that the pull request goes to, how that is known). It is never guessed."""
    if asked:
        if not re.fullmatch(rf"{RELEASE}|main|next", asked):
            raise CannotLook("--base takes release/X.Y.Z; the milestone of the issue names it: v0.4.0 is release/0.4.0")
        return asked, "as asked for"
    if re.fullmatch(RELEASE, branch):
        return branch, "on which this folder stands"
    # Git keeps this line on this computer, also after a push has made the branch follow the one of the fork.
    for line in git("reflog", "show", "--format=%gs", f"refs/heads/{branch}", "--", may_fail=True).splitlines() if branch else ():
        if made := re.match(r"branch: (?:Created from|Reset to) (.*)", line):
            if found := re.fullmatch(rf"(?:\S+/)?({RELEASE})", made[1]):
                return found[1], "from which this branch was made"
            break
    now = ", ".join(open_releases())
    raise CannotLook("git does not know for which version this branch is. The milestone of your issue names it: v0.4.0 is release/0.4.0. Run it again with --base release/X.Y.Z" + (f". Open now: {now}" if now else ""))


def newest(base: str) -> str:
    """The id of the newest commit of this branch of the repository itself, whatever the remotes of this clone are called."""
    failures = []
    for url in _repo_urls():
        try:
            git("fetch", "--quiet", "--no-tags", url, f"refs/heads/{base}")
            return git("rev-parse", "--verify", "FETCH_HEAD^{commit}").strip()
        except CannotLook as why:
            failures.append(str(why))
    now = open_releases()
    if now and base not in now:
        raise CannotLook(f"{base} is not on GitHub; that version may be out already. Look at the milestone of your issue, merge the branch that it names and run it again with --base. Open now: {', '.join(now)}")
    raise CannotLook(f"the newest {base} could not be fetched ({'; '.join(failures)}). Without the network: --base-commit REF, such as upstream/{base}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Look whether this branch is ready for a pull request.")
    parser.add_argument("--no-tests", action="store_true", help="look at everything but the tests")
    parser.add_argument("--base", metavar="release/X.Y.Z", help="the branch that the pull request goes to (default: the one that yours was made from)")
    parser.add_argument("--base-commit", metavar="REF", help="compare with this commit instead of fetching the newest one of the base")
    parser.add_argument("--commit", default="HEAD", help="the last commit of the branch (default: HEAD)")
    parser.add_argument("--branch", help="the name of the branch of a pull request that is open already, as in CI")
    args = parser.parse_args(argv)
    if os.environ.get(verify.RUNS):
        print("could not look: a script or test of this repository is running already and started this one", file=sys.stderr)
        return 2
    if not args.no_tests and not all(importlib.util.find_spec(name) for name in PARSERS):
        print("could not look: the tests need the parsers. Run: uv run --extra map --extra ddl python tests/ready_for_pr.py", file=sys.stderr)
        return 2
    try:
        branch = args.branch if args.branch is not None else git("branch", "--show-current").strip()
        base, how = where_it_goes(args.base, branch)
        base_commit = git("rev-parse", "--verify", f"{args.base_commit}^{{commit}}").strip() if args.base_commit else newest(base)
        commit = git("rev-parse", "--verify", f"{args.commit}^{{commit}}").strip()
        look = Look(commit, base, base_commit, branch, args.branch is not None)
        look.goes_to(how)
        look.name()
        look.newest()
        look.committed()
        if args.commit == "HEAD":
            look.left_behind()
        look.others()
        look.starts()
        look.comments()
        with tempfile.TemporaryDirectory(prefix="gungye-wiki-ready-", ignore_cleanup_errors=True) as folder:
            look.copy(Path(folder).resolve())
            look.checked("the files for the AI programs are the generated ones", "files for the AI programs differ from what agent-src/ gives", "change agent-src/ and not the copies, then: uv run scripts/project.py", "scripts/project.py", "--check")
            look.size()
            look.checked("no token, key or file of secrets was found. Names of companies and customers and internal addresses only you can see: git diff " + look.start[:12] + "...HEAD", "a token, a key or a file of secrets is in this branch", "take it out of every commit, not only out of the last one; ask in the issue when you are not sure", "scripts/security_audit.py", "--include-git-history")
            if not args.no_tests:
                look.tests(Path(folder).resolve())
    except CannotLook as why:
        print(f"could not look: {why}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("could not look: stopped before the end", file=sys.stderr)
        return 2
    missing = sum(how == "missing" for how, _, _ in look.lines)
    text = "\n".join(f"{SAID[how]} {what}" + (f"\n        -> {repair}" if repair else "") for how, what, repair in look.lines)
    text += f"\n\n{f'READY for a pull request to {base}' if not missing else f'NOT READY: {missing} thing(s) are missing'}"
    print(text)
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(page, "a", encoding="utf-8") as file:
            file.write("```text\n" + text.replace("```", "'''") + "\n```\n")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
