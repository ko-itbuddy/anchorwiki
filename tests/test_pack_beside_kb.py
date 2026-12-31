"""A pack of a team lies in the team's repository: the KB finds it there on every computer."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path

from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.domain.model import UntrustedRepositoryError
from scripts import _wiring, init, trust
from tests.test_peers import PeersCase

ROOT = Path(__file__).resolve().parents[1]


class TestPackBesideKB(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        self.wiki = self.tmp / "team-wiki"
        subprocess.run([on_path("git"), "init", "-q", str(self.wiki)], check=True)
        (self.tmp / "elsewhere").mkdir()

    def pack(self, *place: str) -> Path:
        folder = self.tmp.joinpath(*place)
        shutil.copytree(ROOT / "packs" / "code-repo", folder)
        return folder

    def names(self, kb: Path, ref: str) -> None:
        text = (kb / "kb.toml").read_text(encoding="utf-8")
        (kb / "kb.toml").write_text(re.sub(r'(?m)^pack = .*$', lambda _: f'pack = "{ref}"', text), encoding="utf-8")

    def said(self, kb: Path) -> str:
        return tomllib.loads((kb / "kb.toml").read_text(encoding="utf-8"))["pack"]

    def used(self, kb: Path) -> Path:
        """The pack that a command takes, wherever it is started."""
        found = set()
        for start in (ROOT, self.tmp / "elsewhere", kb):
            with contextlib.chdir(start):
                found.add(_wiring.load_kb_context(str(kb), sources="skip").pack_paths[0])
        self.assertEqual(len(found), 1, found)
        return found.pop()

    def test_in_the_folder_of_the_kb_or_the_one_above(self) -> None:
        kb = self.new_kb("team-wiki/kb")
        for ref, place in (("my-pack", ("my-pack",)), ("packs/two", ("packs", "two")), ("inside", ("kb", "inside")), ("../three", ("three",))):
            with self.subTest(ref=ref):
                folder = self.pack("team-wiki", *place)
                self.names(kb, ref)
                self.assertEqual(self.used(kb), folder)
                self.assertIn("nothing is open", self.ok(trust, "--kb", str(kb)))

    def test_the_packs_of_the_program_come_first(self) -> None:
        kb = self.new_kb("team-wiki/kb")
        self.pack("team-wiki", "packs", "code-repo")
        self.assertEqual(self.used(kb), ROOT / "packs" / "code-repo")

    def test_what_a_link_there_leads_to_is_asked_about(self) -> None:
        kb, away = self.new_kb("team-wiki/kb"), self.pack("elsewhere", "pack")
        try:
            (self.wiki / "my-pack").symlink_to(away, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        self.names(kb, "my-pack")
        with self.assertRaisesRegex(UntrustedRepositoryError, "places outside its own repository"):
            _wiring.load_kb_context(str(kb), sources="skip")

    def test_a_pack_that_is_nowhere(self) -> None:
        kb = self.new_kb("team-wiki/kb")
        self.names(kb, "my-pack\\u001b[2J")
        with contextlib.chdir(self.tmp / "elsewhere"), self.assertRaises(FileNotFoundError) as caught:
            _wiring.load_kb_context(str(kb), sources="skip")
        said = str(caught.exception)
        self.assertIn("pack directory not found: my-pack", said)
        self.assertNotIn("\x1b", said)
        for place in (ROOT, kb, self.wiki):
            self.assertIn(str(place), said)

    def test_init_writes_what_a_teammate_can_use(self) -> None:
        for place, kb, ref in (
            (("my-pack",), "kb", "my-pack"), (("packs", "two"), "kb-2", "packs/two"), (("kb-3", "inside"), "kb-3", "inside"),
            (("shared", "four"), "wikis/shop/kb", "../../../shared/four"),
        ):
            with self.subTest(ref=ref):
                folder = self.pack("team-wiki", *place)
                self.ok(init, "--pack", str(folder), "--kb", str(self.wiki / kb))
                self.assertEqual(self.said(self.wiki / kb), ref)
                self.assertEqual(self.used(self.wiki / kb), folder)
                theirs = self.tmp / f"theirs-{folder.name}"
                shutil.copytree(self.wiki, theirs)
                self.assertEqual(self.used(theirs / kb), theirs.joinpath(*place))

    def test_init_writes_the_whole_path_when_a_short_one_would_not_lead_there(self) -> None:
        for folder in (self.pack("elsewhere", "pack"), self.pack("team-wiki", "packs", "code-repo")):
            kb = self.wiki / f"kb-{folder.name}"
            self.ok(init, "--pack", str(folder), "--kb", str(kb))
            self.assertEqual(self.said(kb), folder.as_posix())

    def test_a_name_typed_for_init_is_seen_from_where_one_stands(self) -> None:
        self.pack("team-wiki", "my-pack")
        with contextlib.chdir(self.wiki):
            self.ok(init, "--pack", "my-pack", "--kb", str(self.wiki / "kb"))
        self.assertEqual(self.said(self.wiki / "kb"), "my-pack")
        with contextlib.chdir(self.tmp / "elsewhere"):
            self.assertIn("unknown pack: my-pack", self.refused(init, "--pack", "my-pack", "--kb", str(self.wiki / "kb-2")))
        self.assertFalse(os.path.lexists(self.wiki / "kb-2"))


if __name__ == "__main__":
    unittest.main()
