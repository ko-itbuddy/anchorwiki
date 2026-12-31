"""A clone that a wiki of this user reads already is watched by the work log without a question; every other one is asked about."""

from __future__ import annotations

import unittest

from gungye_wiki.adapters.own_log import read_own_log
from scripts import add_source, init, peers
from tests.test_log_repos import RepoCase


class TestAKnownRepository(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.wiki = self.tmp / "wiki"
        self.run_as(0, "--pack", "packs/code-repo", "--kb", str(self.wiki), "--name", "team", command=init)
        self.run_as(0, "shop", str(self.shop), "--kind", "code", "--kb", str(self.wiki), command=add_source)

    def test_one_that_a_listed_wiki_reads_is_not_asked_about(self) -> None:
        self.assertIn("log.py repos add", self.run_as(4, "repos", "add", str(self.shop)))  # the wiki is not on the list
        self.run_as(0, "add", str(self.wiki), command=peers)
        self.assertIn("team", self.run_as(0, "repos", "add", str(self.shop), "--ticket", "SHOP"))
        self.assertEqual([(r.name, r.folder, r.tickets) for r in read_own_log().repos], [("shop", str(self.shop), ("SHOP",))])

    def test_what_nobody_accepted_is_still_asked_about(self) -> None:
        self.run_as(0, "add", str(self.wiki), command=peers)
        self.run_as(4, "repos", "add", str(self.clone("library")))  # no wiki has it
        self.run_as(4, "repos", "add", str(self.shop), "--email", "other@example.invalid")  # whose commits count was never said
        self.assertEqual(read_own_log().repos, ())


del RepoCase

if __name__ == "__main__":
    unittest.main()
