"""A submodule that is a source is read at the commit its outer repository pins."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
from hosted import HOST, hosted_at  # noqa: E402
from tests.living_codec import WikiCodec, read_dump_files  # noqa: E402
from test_fresh_read import GitKBCase, _first_commit, commit_push, git  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from gungye_wiki.domain.model import Source, SourceUnreachableError  # noqa: E402

FROM_A_FOLDER = ("-c", "protocol.file.allow=always")


def _with_a_submodule(tmp: Path) -> None:
    """`author` pins `part.git` at code/part and pushes; `user` has pulled it and cloned the submodule.
    `part.git` has a newer commit since."""
    _first_commit(tmp)
    with hosted_at(tmp):
        part = tmp / "part.git"
        git(tmp, "init", "-q", "-b", "main", str(part))
        (part / "a.py").write_text("a = 1\n", encoding="utf-8", newline="\n")
        git(part, "add", ".")
        git(part, "commit", "-qm", "part")
        git(tmp / "author", *FROM_A_FOLDER, "submodule", "--quiet", "add", f"{HOST}part.git", "code/part")
        commit_push(tmp / "author", {}, "with a part")
        git(tmp / "user", "pull", "-q")
        git(tmp / "user", *FROM_A_FOLDER, "submodule", "--quiet", "update", "--init")
        (part / "a.py").write_text("a = 2\n", encoding="utf-8", newline="\n")
        git(part, "commit", "-qam", "newer")


class TestWhichBranchOfTheOuterRepository(unittest.TestCase):
    def state(self, *named: str) -> tuple[str, str]:
        """What is pinned from, when the sources of an outer repository name these branches."""
        snapshotter, outer = GitWorktreeSnapshotter(lambda message: None), Path("outer")
        snapshotter._branches_of[outer] = set(named)
        with mock.patch.multiple(
            snapshotter, _outer_of=lambda name, repo: None, _has_origin=lambda repo: True,
            _default_branch=lambda name, repo: "main", _tip=lambda name, repo, branch: f"tip of {branch}",
        ):
            return snapshotter._state_of("part", outer)

    def test_the_branch_a_source_names_says_which_pin_is_meant(self) -> None:
        self.assertEqual(self.state("release"), ("tip of release", "origin/release"))
        self.assertEqual(self.state("", "main"), ("tip of main", "origin/main"))

    def test_two_branches_leave_the_pin_unsaid(self) -> None:
        with self.assertRaisesRegex(SourceUnreachableError, "different branches \\(main, release\\)"):
            self.state("", "release")


class TestSubmodules(GitKBCase):
    start = staticmethod(_with_a_submodule)

    def read(self, *names: str, branches: tuple[str | None, ...] = ()) -> tuple[dict[str, str], dict[str, str], list[str]]:
        """(source -> text of a.py, source -> commit read, warnings) of a command that has these sources."""
        folders = {"app": self.user / "code", "docs": self.user / "docs", "part": self.user / "code" / "part"}
        named = dict(zip(names, branches))
        warned: list[str] = []
        snapshotter = GitWorktreeSnapshotter(warned.append)
        texts: dict[str, str] = {}
        try:
            snapshotter.prepare(str(self.kb), [(str(folders[n]), named.get(n)) for n in names])
            for name in names:
                path = snapshotter.snapshot(name, str(folders[name]), named.get(name), kb_dir=str(self.kb), require_path=True)
                if name == "part":
                    vcs, source = GitVersionControl(), Source(name, "code", str(path))  # as the commands read it
                    texts[name] = vcs.show(source, vcs.head(source), "a.py")
            return texts, {n: at[0] for n, at in snapshotter.commits_read().items()}, warned
        finally:
            snapshotter.close()

    def test_the_pinned_commit_is_read_not_the_newest(self) -> None:
        pinned = git(self.author, "rev-parse", "HEAD:code/part")
        git(self.user / "code" / "part", "fetch", "-q", "origin")
        git(self.user / "code" / "part", "checkout", "-q", "origin/main")

        texts, commits, _ = self.read("app", "part")

        self.assertEqual(texts["part"], "a = 1\n")
        self.assertEqual(commits["part"], pinned)

    def test_a_new_pin_of_the_outer_repository_is_followed(self) -> None:
        git(self.author / "code" / "part", "pull", "-q", "origin", "main")
        commit_push(self.author, {}, "newer part")

        texts, commits, _ = self.read("part")  # this clone of the submodule has not fetched that commit yet

        self.assertEqual(texts["part"], "a = 2\n")
        self.assertEqual(commits["part"], git(self.author, "rev-parse", "HEAD:code/part"))

    def test_the_branches_of_the_outer_sources_are_noted(self) -> None:
        snapshotter = GitWorktreeSnapshotter(lambda message: None)
        places = [(self.user / "code", "release"), (self.user / "docs", None), (self.user / "code" / "part", "main")]
        with mock.patch.object(snapshotter, "_read_ahead"):  # nothing is asked of the server here
            snapshotter.prepare(str(self.kb), [(str(folder), branch) for folder, branch in places])

        self.assertEqual(snapshotter._branches_of, {self.user: {"release", ""}})

    def test_a_submodule_without_a_source_is_named_with_the_command(self) -> None:
        _, _, warned = self.read("app")
        _, _, registered = self.read("app", "part")

        said = "\n".join(warned)
        self.assertIn("submodule 'code/part'", said)
        self.assertIn("scripts/add_source.py app-code-part ", said)
        self.assertEqual([line for line in registered if "submodule" in line], [])

    def test_a_submodule_that_is_not_cloned_is_not_fetched(self) -> None:
        git(self.user, "submodule", "--quiet", "deinit", "-f", "code/part")

        with self.assertRaises(SourceUnreachableError) as refused:
            self.read("part")
        _, _, warned = self.read("app")

        self.assertIn("submodule update --init -- code/part", str(refused.exception))
        self.assertIn("submodule update --init -- code/part", "\n".join(warned))
        self.assertEqual(list((self.user / "code" / "part").iterdir()), [])

    def test_settings_of_the_outer_repository_are_judged_for_its_submodule(self) -> None:
        git(self.user, "config", "core.sshCommand", "something")

        with self.assertRaisesRegex(SourceUnreachableError, "core.sshcommand"):
            self.read("part")

    def test_add_source_keeps_where_the_submodule_lies(self) -> None:
        said = self.ok("add_source", "part", str(self.user / "code" / "part"), "--kind", "code")

        sources = read_dump_files({p.name: p.read_bytes() for p in (self.kb / "dumps").glob("*.sql")})["source"]
        self.assertEqual([json.loads(row["settings_json"]).get("submodule_path") for row in sources if row["name"] == "part"], ["code/part"])
        self.assertIn("submodule at 'code/part'", said)

    def test_the_folder_of_a_submodule_counts_from_the_folder_of_the_source(self) -> None:
        pinned, vcs = git(self.user, "rev-parse", "HEAD:code/part"), GitVersionControl()
        for folder, found in (("", {"code/part": pinned}), ("code", {"part": pinned}), ("docs", {})):
            self.assertEqual(vcs.submodules(Source("s", "code", str(self.user / folder)), "HEAD"), found)


FEES = {"fees.py": "def fee(amount):\n    return amount\n", "fees.ts": "export function fee(amount: number) { return amount; }\n"}
PAY = {"code/pay.py": "from part.fees import fee\n\n\ndef pay(amount):\n    return fee(amount)\n",
       "code/pay.ts": "import { fee } from './part/fees';\nexport function pay(amount: number) { return fee(amount); }\n"}


def _that_is_called(tmp: Path) -> None:
    """The code of the outer repository calls a function of the submodule."""
    _with_a_submodule(tmp)
    with hosted_at(tmp):
        for name, text in FEES.items():
            (tmp / "part.git" / name).write_text(text, encoding="utf-8", newline="\n")
        git(tmp / "part.git", "add", ".")
        git(tmp / "part.git", "commit", "-qm", "fees")
        git(tmp / "author" / "code" / "part", "pull", "-q", "origin", "main")
        commit_push(tmp / "author", PAY, "calls the part")
        git(tmp / "user", "pull", "-q")


@NEEDS_PARSERS
class TestCallsIntoASubmodule(GitKBCase):
    """From the commands of a person to the rows; the language servers are not asked."""

    start = staticmethod(_that_is_called)

    def setUp(self) -> None:
        super().setUp()
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\napp = "test"\npart = "test"\n')
        self.enterContext(mock.patch("scripts.map.LocalServers", lambda **_: None))
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code")

    def calls(self) -> set[tuple[str, str]]:
        return {(e["src"], e["dst"]) for e in WikiCodec().read(str(self.kb / "dumps")).table("edge") if e["rel"] == "calls"}

    def gaps(self) -> list[dict[str, str]]:
        return json.loads(self.ok("map", "--gaps", "--reason", "target-not-indexed", "--json"))

    def called(self, name: str) -> set[tuple[str, str]]:
        return {(f"fn.app/pay.{e}::pay", f"fn.part/fees.{e}::{name}") for e in ("py", "ts")}

    def test_the_gap_names_the_command(self) -> None:
        self.ok("map", "--servers", "off")
        (gap,) = self.gaps()
        self.assertEqual((gap["kind"], gap["raw"], gap["at"], self.calls()), ("submodule", "part", "app:pay.py:1", set()))
        self.assertIn("scripts/add_source.py app-part ", gap["to_read_it"])

        self.ok("add_source", "part", str(self.user / "code" / "part"), "--kind", "code")
        self.assertIn("part is its source, but it was not read", self.gaps()[0]["to_read_it"])

    def test_a_run_for_the_outer_source_alone_reads_its_submodule_too(self) -> None:
        self.ok("add_source", "part", str(self.user / "code" / "part"), "--kind", "code")
        self.ok("map", "--servers", "off", "--source", "app")
        self.assertEqual((self.calls(), self.gaps()), (self.called("fee"), []))

    def test_a_run_for_the_submodule_alone_keeps_the_functions_that_are_called_from_outside(self) -> None:
        self.ok("add_source", "part", str(self.user / "code" / "part"), "--kind", "code")
        self.ok("map", "--servers", "off")
        self.assertIn(" lowered=0 ", self.ok("map", "--servers", "off", "--full", "--source", "part"))
        self.assertEqual(self.calls(), self.called("fee"))

    def test_the_relations_follow_a_new_pin(self) -> None:
        self.ok("add_source", "part", str(self.user / "code" / "part"), "--kind", "code")
        self.ok("map", "--servers", "off")
        self.assertEqual(self.calls(), self.called("fee"))

        for name, text in FEES.items():
            (self.tmp / "part.git" / name).write_text(text.replace("fee(", "charge("), encoding="utf-8", newline="\n")
        git(self.tmp / "part.git", "commit", "-qam", "another name")
        git(self.author / "code" / "part", "pull", "-q", "origin", "main")
        commit_push(self.author, {name: text.replace("fee(", "charge(").replace("import fee", "import charge").replace("{ fee }", "{ charge }")
                                  for name, text in PAY.items()}, "newer part")
        self.cli("update")  # its checks say that nothing was reviewed yet
        self.assertEqual(self.calls(), self.called("charge"))


if __name__ == "__main__":
    unittest.main()
