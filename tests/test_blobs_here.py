"""Many contents are read by one git process: one that is not here stops none of the others, and none is fetched. All values are invented."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from hosted import HOST, use_host  # noqa: E402
from test_fresh_read import commit_push, git  # noqa: E402

from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402

NOT_HERE = "1234567890" * 4
TEXTS = {"one.md": "The first text.\n", "two.md": "Two lines,\n\nand no line end", "empty.md": ""}


class BlobsHereTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        use_host(self, self.tmp)
        git(self.tmp, "init", "-q", "--bare", "-b", "main", "remote.git")
        git(self.tmp / "remote.git", "config", "uploadpack.allowFilter", "true")
        self.author = self.clone("author")
        git(self.author, "checkout", "-qB", "main")
        commit_push(self.author, TEXTS, "texts")
        self.ids = {name: git(self.author, "rev-parse", f"HEAD:{name}") for name in TEXTS}

    def clone(self, name: str, *how: str) -> Path:
        git(self.tmp, "clone", "-q", *how, f"{HOST}remote.git", name)
        return self.tmp / name

    def here(self, folder: Path, blobs: list[str]) -> tuple[dict[str, bytes], list[str]]:
        with redirect_stderr(io.StringIO()):  # the note about the first contact
            return GitVersionControl().contents_here(Source("docs", "doc", str(folder)), iter(blobs))

    def test_a_missing_blob_is_named_and_the_rest_is_read(self) -> None:
        one, two, empty = self.ids.values()
        found, missing = self.here(self.author, [one, NOT_HERE, two, one, empty])
        self.assertEqual(found, {self.ids[name]: text.encode() for name, text in TEXTS.items()})
        self.assertEqual(missing, [NOT_HERE])
        self.assertEqual(self.here(self.author, []), ({}, []))

    def test_only_the_whole_id_of_a_blob_is_asked_for(self) -> None:
        one, commit = self.ids["one.md"], git(self.author, "rev-parse", "HEAD")
        others = ["", "HEAD:two.md", one[:12], f"{NOT_HERE}\n{self.ids['two.md']}", commit]
        self.assertEqual(self.here(self.author, [*others, one]), ({one: TEXTS["one.md"].encode()}, others))

    def test_every_version_of_a_file_is_named_and_none_is_fetched(self) -> None:
        commit_push(self.author, {"one.md": "Another text.\n"}, "changed")
        now = git(self.author, "rev-parse", "HEAD:one.md")
        partial = self.clone("named", "--filter=blob:none", "--no-checkout")
        with redirect_stderr(io.StringIO()):  # the note about the first contact
            found = GitVersionControl().blobs_ever(Source("docs", "doc", str(partial)), ["one.md", "two.md", "nobody.md", "../out.md"])
        self.assertEqual(found, {"one.md": [now, self.ids["one.md"]], "two.md": [self.ids["two.md"]]})
        self.assertEqual(self.here(partial, [now])[1], [now])

    def test_a_partial_clone_fetches_nothing(self) -> None:
        partial = self.clone("partial", "--filter=blob:none", "--no-checkout")
        started = []
        real_run = subprocess.run

        def as_old(argv, *rest, env, **how):  # a git that does not know the first variable
            started.append(argv)
            return real_run(argv, *rest, env={k: v for k, v in env.items() if k != "GIT_NO_LAZY_FETCH"}, **how)

        blobs = [self.ids["one.md"], self.ids["two.md"]]
        with self.subTest("a git that reads nothing it does not have"):
            self.assertEqual(self.here(partial, blobs), ({}, blobs))
        (partial / "own.md").write_bytes(b"made here")
        own = git(partial, "hash-object", "-w", "own.md")
        with self.subTest("an older git"), mock.patch("subprocess.run", as_old):
            self.assertEqual(self.here(partial, [*blobs, own]), ({own: b"made here"}, blobs))
        self.assertTrue(started)
        offline = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
        for blob in blobs:
            asked = subprocess.run(["git", "cat-file", "-e", blob], cwd=partial, env=offline, capture_output=True, check=False)
            self.assertNotEqual(asked.returncode, 0)
        self.assertEqual(git(partial, "cat-file", "-p", blobs[0]), "The first text.")  # it could have been fetched all the time


if __name__ == "__main__":
    unittest.main()
