"""An answer names the branch that was read, and marks a source that is not the running one or whose service has ended."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from scripts import add_source, answer, build, fetch, ingest, init  # noqa: E402
from hosted import HOST, use_host  # noqa: E402
from test_peers import run  # noqa: E402


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=a", "-c", "user.email=a@example.invalid", *args], check=True, capture_output=True)


class SourceStateTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = Path(folder.name).resolve()
        environ = mock.patch.dict(os.environ, KAG_CONFIG_DIR=str(top / "c"), KAG_CACHE_DIR=str(top / "k"))
        environ.start()
        self.addCleanup(environ.stop)
        use_host(self, top)
        origin, self.clone = top / "origin", top / "clone"
        git(top, "init", "-q", "--bare", "-b", "main", str(top / "remote.git"))
        git(top, "clone", "-q", f"{HOST}remote.git", str(origin))
        git(origin, "checkout", "-qB", "main")
        (origin / "a.md").write_text("# A\n\n## Part\n\nThe parcel desk opens early.\n", encoding="utf-8")
        git(origin, "add", "a.md")
        git(origin, "commit", "-qm", "a")
        git(origin, "push", "-q", "origin", "main", "main:develop")
        git(top, "clone", "-q", f"{HOST}remote.git", str(self.clone))
        self.kb = str(top / "kb")
        self.ok(init, "--pack", str(ROOT / "packs/policy-docs"))

    def ok(self, command, *args: str, code: int = 0) -> str:  # noqa: ANN001
        got, out = run(command, *args, "--kb", self.kb)
        self.assertEqual(got, code, out)
        return out

    def register(self, *args: str, code: int = 0) -> str:
        return self.ok(add_source, "handbook", str(self.clone), "--kind", "doc", *args, code=code)

    def asked(self) -> str:
        for command in (fetch, ingest, build):
            self.ok(command)
        return self.ok(answer, "parcel")

    def test_the_branch_that_was_read_is_named_and_nothing_is_said_of_running_when_nothing_is_recorded(self) -> None:
        self.register()
        out = self.asked()
        self.assertIn("(branch main)", out)
        self.assertNotIn("running branch", out)
        self.assertNotIn("운영", out)

    def test_another_branch_than_the_running_one_is_marked(self) -> None:
        self.register("--branch", "develop", "--running-branch", "main")
        out = self.asked()
        self.assertIn("(branch develop, not the running branch main: it may hold what is not released)", out)

    def test_the_running_branch_itself_is_not_marked(self) -> None:
        self.register("--branch", "main", "--running-branch", "main")
        self.assertIn("(branch main)", self.asked())

    def test_an_ended_service_is_marked_on_the_source_and_on_each_of_its_rows(self) -> None:
        self.register("--ended", "2025-12-01")
        out = self.asked()
        self.assertIn("(branch main) (운영 종료 2025-12-01)", out)
        self.assertIn("`handbook` (운영 종료 2025-12-01) |", out)

    def test_registering_again_keeps_what_was_recorded_until_it_is_taken_out(self) -> None:
        self.register("--ended", "2025-12-01", "--running-branch", "main")
        self.register("--branch", "develop")
        out = self.asked()
        self.assertIn("운영 종료 2025-12-01", out)
        self.assertIn("not the running branch main", out)
        self.register("--ended", "")
        self.assertNotIn("운영 종료", self.asked())

    def test_a_day_that_is_none_is_refused(self) -> None:
        self.assertIn("--ended", self.register("--ended", "last spring", code=2))


if __name__ == "__main__":
    unittest.main()
