"""Every option and setting that git is given for a date: losing one without a word must be noticed.

The repositories below hold a trap for each of them, and the user's own settings are as unhelpful
as they can be. One option at a time is taken away, and a date has to change.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.vcs import git_env  # noqa: E402
from gungye_wiki.adapters.vcs.dump_history import GitDumpHistory  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.source_files import sha256_text  # noqa: E402
from gungye_wiki.domain.model import Anchor, Locator, Rows, Source, UntrustedRepositoryError  # noqa: E402
from test_record_dates import node, proof  # noqa: E402
from test_source_dates import git  # noqa: E402

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
USER = """[blame]
 showRoot = true
 ignoreRevsFile = {skipped}
[diff]
 noprefix = true
 mnemonicPrefix = true
 external = false
 renames = copies
 context = 9
 interHunkContext = 9
 relative = true
 algorithm = {algorithm}
 indentHeuristic = false
 wsErrorHighlight = all
[color]
 ui = always
 diff = always
[log]
 follow = true
 showSignature = true
 date = relative
 showRoot = false
 diffMerges = off
[gpg]
 program = {python}
[diff "up"]
 textconv = "sed s/[0-9]//g"
 command = true
 binary = true
"""
# Two edits whose new lines git can place in two ways.
INDENT = ("    x\n    return\ndef a():\ndef a():\n    x\n\n", "    x\n    return\n  }\n\n    return\ndef a():\ndef a():\n    x\n\n")
PATIENCE = tuple("".join(f"{c}\n" for c in text) for text in ("bacdbde", "ddceabb"))

# (command, option): the question whose answer changes without it.
DECIDES = {
    ("blame", "--ignore-revs-file="): "lines",
    ("blame", "--no-textconv"): "lines",
    ("blame", "--porcelain"): "lines",
    ("diff-tree", "--format=%x01%H"): "records",
    ("diff-tree", "--relative"): "records",
    ("diff-tree", "--root"): "records",
    ("diff-tree", "--stdin"): "records",
    ("diff-tree", "--text"): "records",
    ("diff-tree", "-U0"): "records",
    ("log", "--first-parent"): "outdated",
    ("log", "--format=%H %cI"): "outdated",
    ("log", "--format=%x01%H"): "records",
    ("log", "--format=%x01%H %cI %P"): "records",
    ("log", "--full-history"): "records",
    ("log", "--name-only"): "records",
    ("log", "--parents"): "records",
    ("log", "--reverse"): "records",
    ("log", "--topo-order"): "records",
    ("log", "-m"): "records",
    ("setting", "blame.showRoot=false"): "lines",
    ("setting", "diff.algorithm=default"): "lines",
    ("setting", "diff.indentHeuristic=true"): "lines",
    ("setting", "log.diffMerges=separate"): "records",
    ("setting", "log.follow=false"): "outdated",
    ("setting", "log.showSignature=false"): "records",
    ("variable", "GIT_GRAFT_FILE"): "lines",
    ("variable", "GIT_NO_REPLACE_OBJECTS"): "lines",
}
_BY_ITSELF = "diff-tree does not follow these settings of the user; given in case that changes"
_NO_PATCH = "the logs read here show no patch"
_NOT_READ = "it decides what git starts or where it looks, not what it says"
# Those that change no date in these repositories, and why.
SAFE_WITHOUT = {
    ("diff-tree", "--dst-prefix=b/"): _BY_ITSELF,
    ("diff-tree", "--src-prefix=a/"): _BY_ITSELF,
    ("diff-tree", "--no-color"): _BY_ITSELF,
    ("diff-tree", "--no-ext-diff"): _BY_ITSELF,
    ("diff-tree", "--no-renames"): _BY_ITSELF,
    ("diff-tree", "--no-textconv"): _BY_ITSELF,
    ("log", "--no-ext-diff"): _NO_PATCH,
    ("log", "--no-textconv"): _NO_PATCH,
    ("log", "--no-renames"): "only names are read, and a renamed file is shown by its new name",
    ("setting", "color.diff=false"): "nothing coloured is read for a date",
    ("setting", "color.ui=false"): "nothing coloured is read for a date",
    ("setting", "core.fsmonitor=false"): _NOT_READ,
    ("setting", f"core.hooksPath={os.devnull}"): _NOT_READ,
    ("setting", "core.longpaths=true"): _NOT_READ,
    ("setting", "core.sparseCheckout=false"): _NOT_READ,
    ("setting", "fetch.recurseSubmodules=false"): _NOT_READ,
    ("setting", "filter.annex.clean="): _NOT_READ,
    ("setting", "filter.annex.process="): _NOT_READ,
    ("setting", "filter.annex.required=false"): _NOT_READ,
    ("setting", "filter.annex.smudge="): _NOT_READ,
    ("setting", "gc.auto=0"): _NOT_READ,
    ("setting", "maintenance.auto=false"): _NOT_READ,
    ("setting", "safe.bareRepository=explicit"): _NOT_READ,
    ("setting", "submodule.recurse=false"): _NOT_READ,
}

# Two branches that write the same rows must write the same bytes, however slow the machine is.
WRITTEN = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Repositories:
    def __init__(self, top: Path) -> None:
        # The history tells the dates of a KB that did not store them: one whose files hold each row whole on a line.
        self.src, self.kb, self.codec = top / "src", top / "kb repo" / "my 위키", WikiCodec(clock=FixedClock(WRITTEN), dump_format="sqldump-5")
        self.source = Source("s", "code", str(self.src), "main")
        self._sources()
        self._records()
        for name, algorithm in (("user", "patience"), ("other", "histogram")):
            (top / name).write_text(USER.format(skipped=(top / "skipped").as_posix(), algorithm=algorithm, python=Path(sys.executable).as_posix()), encoding="utf-8")
        (top / "skipped").write_text(self.skipped + "\n", encoding="utf-8")
        self.settings = {"GIT_CONFIG_GLOBAL": str(top / "user"), "GIT_CONFIG_NOSYSTEM": "1"}

    def commit(self, repo: Path, day: str, files: dict[str, str | None] | None = None) -> str:
        for name, text in (files or {}).items():
            (repo / name).unlink() if text is None else (repo / name).write_bytes(text.encode())
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", day, "--allow-empty", at=f"{day}T12:00:00Z")
        return git(repo, "rev-parse", "HEAD")

    def _sources(self) -> None:
        repo = self.src
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        self.commit(repo, "2020-01-01", {
            ".gitattributes": "*.py diff=up\n", "a.py": "first\nx=1\n", "merged.py": "m1\n", "old.py": "moved\nkeep\nkeep2\nkeep3\n",
            "p[1].py": "p1\n", "p1.py": "q1\n", "indent.py": INDENT[0], "patience.py": PATIENCE[0]})
        self.skipped = self.commit(repo, "2021-01-01", {"a.py": "first\nx=2\n"})
        self.commit(repo, "2021-06-01", {"indent.py": INDENT[1], "patience.py": PATIENCE[1], "p[1].py": "p2\n"})
        self.commit(repo, "2022-06-01", {"old.py": None, "new.py": "moved now\nkeep\nkeep2\nkeep3\n"})
        git(repo, "checkout", "-qb", "side")
        self.commit(repo, "2022-07-01", {"merged.py": "m2\n"})
        git(repo, "checkout", "-q", "main")
        self.commit(repo, "2022-08-01", {"p1.py": "q2\n"})
        git(repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2023-01-01T12:00:00Z")

    def write(self, day: str, nodes: list[dict], *proofs: dict) -> None:
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", nodes)
        rows.set_table("evidence", list(proofs))
        self.codec.write(str(self.kb / "dumps"), rows)
        self.commit(self.kb.parent, day)

    def _records(self) -> None:
        repo = self.kb.parent
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / ".gitattributes").write_text("*.sql binary diff=up\n", encoding="utf-8")
        a, b, c, d, z = node(), node("b"), node("c"), node("d"), node("z")
        self.write("2020-01-01", [z])
        self.write("2021-01-01", [a, z], proof())
        git(repo, "checkout", "-qb", "side")
        self.write("2021-02-01", [a, b, z], proof(), proof("b"))
        git(repo, "checkout", "-q", "main")
        self.commit(repo, "2021-03-01")  # says nothing about the dumps
        self.write("2021-04-01", [a, b, z], proof(), proof("b"))  # the same as on the other branch, but later
        git(repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2021-05-01T12:00:00Z")
        self.write("2020-06-01", [a, b, c, z], proof(), proof("b"))  # by a clock that was slow
        git(repo, "checkout", "-qb", "side2")
        self.commit(repo, "2022-06-01", {"notes.txt": "x\n"})
        git(repo, "checkout", "-q", "main")
        self.commit(repo, "2022-07-01", {"more.txt": "x\n"})
        git(repo, "merge", "-q", "--no-ff", "--no-commit", "side2")
        (self.kb / "id-migration-1.json").write_text("{}", encoding="utf-8")
        self.write("2023-01-01", [a, b, c, d, z], proof(), proof("b"))  # ids that moved while merging
        self.write("2024-01-01", [a, b, c, d, z], proof(), proof("b", "t2"))
        self.sign(repo)
        self.sign(self.src)
        # An old way to give a commit other parents, here none.
        (self.src / ".git" / "info").mkdir(exist_ok=True)
        (self.src / ".git" / "info" / "grafts").write_text(self.skipped + "\n", encoding="utf-8")

    def sign(self, repo: Path) -> None:
        """A signature that cannot be checked: git would print what the checking program says."""
        head, _, message = git(repo, "cat-file", "commit", "HEAD").partition("\n\n")
        text = f"{head}\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n eA==\n -----END PGP SIGNATURE-----\n\n{message}\n"
        (repo.parent / "signed").write_bytes(text.encode())
        git(repo, "reset", "-q", "--soft", git(repo, "hash-object", "-t", "commit", "-w", str(repo.parent / "signed")))
        # And a replacement for the first commit, with another date.
        first = git(repo, "rev-list", "--max-parents=0", "HEAD")
        body = git(repo, "cat-file", "commit", first)
        (repo.parent / "signed").write_bytes((body.replace(" 1577", " 1477") + "\n").encode())
        git(repo, "replace", first, git(repo, "hash-object", "-t", "commit", "-w", str(repo.parent / "signed")))

    def lines(self) -> dict[str, tuple[str, str]]:
        found = {}
        for path, last in (("a.py", 2), ("merged.py", 1), ("new.py", 2), ("indent.py", 9), ("patience.py", 7)):
            dates = GitVersionControl().line_dates(self.source, "main", path, [(n, n) for n in range(1, last + 1)])
            found |= {f"{path}:{n}": (when.at[:10], when.precision) for (n, _), when in dates.items()}
        return found

    def outdated(self) -> dict[str, str]:
        found = {}
        for path, text in (("a.py", "x=1"), ("merged.py", "m1"), ("p[1].py", "p1")):
            try:
                found[path] = CodeEvidenceAdapter(GitVersionControl()).outdated_since(
                    self.source, Locator("code", {"path": path, "line": 1}), Anchor("code", {"sha256": sha256_text(text)}))[:10]
            except RuntimeError as exc:
                found[path] = str(exc)
        return found

    def records(self) -> list[tuple[object, ...]]:
        """Each change of the files in the history: its day, its parents, and what it added and took out."""
        try:
            return [(change.at[:10], len(change.parents), len(change.not_needed_later), len(change.added), len(change.removed),
                     sum(line.or_earlier for line in change.added)) for change in GitDumpHistory(self.kb / "dumps").changes()]
        except (RuntimeError, ValueError, KeyError) as exc:
            return [("failed", str(exc))]  # the command stops and says so


def without(command: str, option: str, seen: set[tuple[str, str]] | None = None):
    """Git as the helper starts it, but for one option, setting or variable. `seen` collects what is given."""
    real = git_env._prepared

    def prepared(cwd: Path | str, args: list[str]) -> tuple[list[str], dict[str, str]]:
        line, env = real(cwd, args)
        kept, at = line[:1], 1
        while at < len(line):
            part = line[at : at + 2] if line[at] == "-c" else line[at : at + 1]
            at += len(part)
            what = ("setting" if len(part) == 2 else args[0], part[-1])
            if seen is not None and (len(part) == 2 or args[0] in ("blame", "diff-tree", "log", "rev-list") and part[0].startswith("-")
                                     and part[0] not in ("--", "--end-of-options", "--no-pager") and not part[0].startswith("-L")):
                seen.add(what)
            if what != (command, option):
                kept += part
        return kept, {name: value for name, value in env.items() if (command, option) != ("variable", name)}

    return mock.patch.object(git_env, "_prepared", prepared)


def blame_follows_the_algorithm() -> bool:
    """Git learned the setting and the option of `blame` together; 2.43 has neither."""
    said = subprocess.run(["git", "blame", "-h"], capture_output=True, text=True, check=False, cwd=ROOT)
    return "--diff-algorithm" in said.stdout + said.stderr


class DateOptionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.all = Repositories(cls.top)

    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, self.all.settings))

    def test_the_dates_are_right_whatever_the_user_has_set(self) -> None:
        old, new = ("2020-01-01", "or_earlier"), ("2021-06-01", "exact")
        (self.top / "none").write_text("", encoding="utf-8")
        for settings in ("user", "other", "none"):
            with self.subTest(settings), mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(self.top / settings)):
                lines = self.all.lines()
                self.assertEqual({k: v for k, v in lines.items() if k[:6] not in ("indent", "patien")}, {
                    "a.py:1": old, "a.py:2": ("2021-01-01", "exact"), "merged.py:1": ("2022-07-01", "exact"),
                    "new.py:1": ("2022-06-01", "exact"), "new.py:2": old})
                self.assertEqual([lines[f"indent.py:{n}"] for n in range(1, 10)], [old, new, new, new, old, old, old, old, old])
                self.assertEqual([lines[f"patience.py:{n}"] for n in range(1, 8)], [old, old, new, old, new, new, new])
                self.assertEqual(self.all.outdated(), {"a.py": "2021-01-01", "merged.py": "2023-01-01", "p[1].py": "2021-06-01"})
                self.assertEqual(self.all.records(), [
                    ("2020-01-01", 0, 0, 5, 0, 5),
                    ("2021-01-01", 1, 1, 3, 0, 0),
                    ("2021-04-01", 1, 0, 3, 0, 0),
                    ("2021-02-01", 1, 1, 3, 0, 0),
                    ("2021-05-01", 2, 2, 0, 0, 0),
                    ("2020-06-01", 1, 1, 2, 0, 0),
                    ("2023-01-01", 1, 1, 2, 0, 2),
                    ("2024-01-01", 1, 1, 2, 2, 0),
                ])

    def test_a_lost_option_changes_a_date(self) -> None:
        right = {question: getattr(self.all, question)() for question in ("lines", "outdated", "records")}
        for (command, option), question in DECIDES.items():
            with self.subTest(f"{command} {option}"), without(command, option):
                if option.startswith("diff.algorithm=") and not blame_follows_the_algorithm():
                    self.skipTest("`blame` of this git does not follow diff.algorithm, so there is nothing to lose")
                self.assertNotEqual(getattr(self.all, question)(), right[question])

    def test_every_option_was_looked_at(self) -> None:
        """A new option belongs in one of the two tables, with a trap or with a reason."""
        seen: set[tuple[str, str]] = set()
        with without("", "", seen):
            self.all.lines(), self.all.outdated(), self.all.records()
        self.assertEqual(seen, {k for k in {**DECIDES, **SAFE_WITHOUT} if k[0] != "variable"})

    @unittest.skipIf(os.name == "nt", "no file can have this name there")
    def test_a_name_is_never_a_pattern(self) -> None:
        repo = self.top / "names"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        self.all.commit(repo, "2020-01-01", {":x.py": "1\n", "x.py": "a\n"})
        self.all.commit(repo, "2021-01-01", {":x.py": "2\n"})
        self.all.commit(repo, "2022-01-01", {"x.py": "b\n"})
        place = Locator("code", {"path": ":x.py", "line": 1}), Anchor("code", {"sha256": sha256_text("1")})

        def since() -> str:
            return CodeEvidenceAdapter(GitVersionControl()).outdated_since(Source("n", "code", str(repo), "main"), *place)[:10]

        self.assertEqual(since(), "2021-01-01")
        with without("variable", "GIT_LITERAL_PATHSPECS"):
            self.assertNotEqual(since(), "2021-01-01")

    def test_settings_inside_the_repository_are_refused_not_followed(self) -> None:
        for repo, question in ((self.all.src, "lines"), (self.all.src, "outdated"), (self.all.kb.parent, "records")):
            git(repo, "config", "diff.external", "false")
            try:
                with self.subTest(question), self.assertRaises(UntrustedRepositoryError):  # the command ends with 4
                    getattr(self.all, question)()
            finally:
                git(repo, "config", "--unset", "diff.external")


if __name__ == "__main__":
    unittest.main()
