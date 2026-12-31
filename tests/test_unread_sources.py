"""An answer names a code source that no tool has read yet: what it holds cannot be in the answer."""

from __future__ import annotations

import os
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
from hosted import HOST, use_host  # noqa: E402
from scripts import add_source, answer, build, extract, fetch, ingest, init  # noqa: E402
from test_fresh_read import commit_push, git  # noqa: E402
from test_peers import run  # noqa: E402

SAID = "아직 도구로 읽지 않은 저장소"


class UnreadSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = Path(folder.name).resolve()
        environ = mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k"))
        environ.start()
        self.addCleanup(environ.stop)
        use_host(self, top)
        git(top, "init", "-q", "--bare", "-b", "main", str(top / "remote.git"))
        git(top, "clone", "-q", f"{HOST}remote.git", str(top / "author"))
        git(top / "author", "checkout", "-qB", "main")
        commit_push(top / "author", {"app.py": "def give_back(parcel):\n    return parcel\n"}, "v1")
        git(top, "clone", "-q", f"{HOST}remote.git", str(top / "shop"))
        self.kb = str(top / "kb")
        self.ok(init, "--pack", str(ROOT / "packs/code-repo"))
        self.ok(add_source, "shop", str(top / "shop"), "--kind", "code")
        for command in (fetch, ingest, build):
            self.ok(command)

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        code, out = run(command, *args, "--kb", self.kb)
        self.assertEqual(code, 0, out)
        return out

    def test_the_source_is_named_until_a_tool_has_read_it(self) -> None:
        before = self.ok(answer, "give_back")
        self.assertIn(f"{SAID}: shop", before)
        self.ok(extract)
        self.ok(build)
        self.assertNotIn(SAID, self.ok(answer, "give_back"))


if __name__ == "__main__":
    unittest.main()
