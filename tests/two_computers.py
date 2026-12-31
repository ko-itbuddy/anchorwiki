"""A wiki on several computers, each a folder with its own settings, cache and clones: for the tests of a whole way."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import forget  # noqa: E402
from gungye_wiki.adapters.vcs.trust import settings_dir  # noqa: E402
from scripts import _wiring, add_source, answer, build, init, record, update  # noqa: E402
from tests.hosted import outside_fact, remember  # noqa: E402
from tests.test_fresh_read import git  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.test_view_reuse import timeless  # noqa: E402

WORD = "zirkonquark"
RULES = f"# Loans\n\n## Period\n\n{'A book may stay with a reader for twenty one days. ' * 5}The {WORD} shelf is for seven days only.\n"
SHELF = {"id": "obligation.shelf", "type": "obligation", "label": "Short loan", "summary": "One place has a shorter loan.",
         "attrs_json": {}, "origin": "agent", "confidence": "heuristic"}


class TwoComputers(unittest.TestCase):
    """`one` makes the wiki in a repository beside that of the rules. `two` clones both, `three` the wiki alone."""

    FOLDER = ""  # below the temporary folder: what the folder of a person may be called

    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / self.FOLDER
        rules, wiki = self.home / "one" / "rules", self.home / "one" / "wiki"
        for folder in (rules, wiki):
            folder.mkdir(parents=True)
            git(folder, "init", "-q", "-b", "main")
        (rules / "loans.md").write_text(RULES, encoding="utf-8", newline="\n")
        git(rules, "add", "-A")
        git(rules, "commit", "-qm", "rules")
        self.assert_separate_directories()
        self.does("one", init, "--pack", "policy-docs")
        self.does("one", add_source, "rules", "../../rules", "--kind", "doc")
        self.does("one", update)
        self.assertIn(WORD, self.does("one", answer, WORD))
        self.does("one", record, "node", "--json", json.dumps(SHELF), "--evidence", "rules:loans.md:Period")
        self.does("one", build)
        git(wiki, "add", "-A")
        git(wiki, "commit", "-qm", "wiki")

    def assert_separate_directories(self) -> None:
        with self.on("one"):
            one_config, one_cache = settings_dir(), default_cache_dir()
        with self.on("two"):
            self.assertNotEqual(one_config, settings_dir())
            self.assertNotEqual(one_cache, default_cache_dir())

    @contextmanager
    def on(self, computer: str) -> Iterator[Path]:
        """The settings, the cache and the wiki of this computer."""
        forget()
        own = {f"GUNGYE_WIKI_{name}_DIR": str(self.home / computer / name.lower()) for name in ("CONFIG", "CACHE")}
        with mock.patch.dict(os.environ, own):
            yield self.home / computer / "wiki" / "kb"
            _wiring.close_snapshots()

    def does(self, computer: str, command: object, *args: str, code: int = 0) -> str:
        with self.on(computer) as kb:
            done = run(command.main, *args, "--kb", str(kb))  # type: ignore[attr-defined]
        self.assertEqual(done[0], code, done[1:])
        return timeless(done[1]).replace(str(self.home / computer), "")

    def clone(self, computer: str, *names: str, settings: tuple[str, ...] = ()) -> None:
        for name in names:
            git(self.home, "clone", "-q", *settings, str(self.home / "one" / name), str(self.home / computer / name))
            git(self.home / computer / name, "remote", "remove", "origin")  # a folder of this computer as an address would have to be accepted
        with self.on(computer) as kb:  # the person says yes to the folder beside the wiki
            remember(self.home / computer / "rules", outside_fact(kb))
