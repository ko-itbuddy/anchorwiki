"""Places that an AI found in the originals: the text comes from the state that answers read, and what is not there is left out with a reason."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.domain.redaction import MASK
from scripts import add_source, answer, build, ingest, init
from tests.test_peers import run

KEY = "password = 'Violet7731Canary'"
LAMP = "def lamp(day):\n    return day > 3\n"
HIDDEN = "the lamp stands in the blue shed"  # no key by its look; only the name of the file says that nobody may read it
CLOSED = (
    "deep/.env", ".env.local", ".ENV.Production", "id_rsa", "ID_RSA.old", "id_ed25519", "shed.pem", "BIG.PEM", "shed.key", "my_credentials.txt",
    "secret_santa.py", ".env/lamp.txt", "id_ed25519.d/lamp.txt",
)
OPEN = ("deep/.env.example", "keyboard.txt", "environment.txt", "secrets/lamp.txt", "credentials/lamp.txt")


class TestPlaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, {"KAG_CACHE_DIR": str(cls.tmp / "cache")}))
        cls.kb, cls.code = cls.tmp / "kb", cls.tmp / "code"
        cls.code.mkdir()
        (cls.tmp / "docs").mkdir()
        (cls.code / "lamp.py").write_text(LAMP, encoding="utf-8")
        (cls.code / "keys.py").write_text(f"{KEY}\n", encoding="utf-8")
        (cls.tmp / "docs" / "shed.md").write_text("# Shed\n\nThe lamp of the shed is blue.\n", encoding="utf-8")
        for folder in (cls.code, cls.tmp / "docs"):
            for name in (*CLOSED, *OPEN):
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(f"{HIDDEN}\n", encoding="utf-8")
        if os.name != "nt":  # a link needs a right of its own there
            (cls.tmp / "docs" / "plain.txt").symlink_to("id_rsa")
        (cls.tmp / "outside.txt").write_text("not a part of any source\n", encoding="utf-8")
        cls.git("init", "-q", "-b", "main")
        cls.commit()
        for script, *args in (
            (init, "--pack", "packs/code-repo", "--name", "try", "--visibility", "private"),
            (add_source, "code", "../code", "--kind", "code"), (add_source, "docs", "../docs", "--kind", "doc"), (ingest,), (build,),
        ):
            code, said = run(script, *args, "--kb", str(cls.kb))
            assert code == int(script is ingest), said  # the file with the key is refused, as it has to be

    @classmethod
    def git(cls, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cls.code, check=True, capture_output=True, text=True).stdout.strip()

    @classmethod
    def commit(cls) -> None:
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", "x")

    def look(self, *places: str, code: int = 0, form: str = "markdown") -> str:
        got, said = run(answer, "--kb", str(self.kb), "--format", form, *(word for place in places for word in ("--place", place)))
        self.assertEqual(got, code, said)
        return said

    def test_the_lines_come_with_their_commit_and_no_review(self) -> None:
        said = self.look("code:lamp.py:1-2", "docs:shed.md:3")
        self.assertIn("return day > 3", said)
        self.assertIn("The lamp of the shed is blue.", said)
        self.assertIn(f"git:{self.git('rev-parse', 'HEAD')[:12]}", said)
        self.assertEqual(said.count("[heuristic:미확인]"), 2)
        self.assertIn("위키에 적힌 사실이 아닙니다", said)

    def test_what_stands_only_in_the_folder_is_left_out(self) -> None:
        self.addCleanup((self.code / "lamp.py").write_text, LAMP, encoding="utf-8")
        self.addCleanup((self.code / "new.py").unlink)
        (self.code / "lamp.py").write_text(LAMP.replace("3", "9"), encoding="utf-8")
        (self.code / "new.py").write_text("x = 1\n", encoding="utf-8")
        said = self.look("code:lamp.py:2", "code:new.py:1", code=1)
        self.assertNotIn("return day", said)
        self.assertIn("these lines stand only in the folder", said)
        self.assertIn("the original has no such file", said)
        self.assertIn("2개 중 0개", said)

    def test_lines_that_only_moved_in_the_folder_are_found_again(self) -> None:
        self.addCleanup((self.code / "lamp.py").write_text, LAMP, encoding="utf-8")
        (self.code / "lamp.py").write_text("# a note\n\n" + LAMP, encoding="utf-8")
        said = self.look("code:lamp.py:3-4")
        self.assertIn("lamp.py:1-2", said)
        self.assertIn("다른 줄에 있음", said)

    def test_nothing_outside_a_source_and_no_key_is_shown(self) -> None:
        said = self.look("code:../outside.txt:1", f"code:{self.tmp}/outside.txt:1", "code:keys.py:1", "code:.git/config:1", code=1)
        self.assertNotIn("not a part", said)
        self.assertNotIn("Violet7731", said)
        self.assertNotIn(MASK, said)  # it is left out, not shown with a mask
        self.assertIn("looks like a key or a password", said)

    def test_a_file_that_is_closed_by_its_name_is_not_opened(self) -> None:
        for source in ("code", "docs"):
            said = self.look(*(f"{source}:{name}:1" for name in CLOSED), code=1)
            self.assertNotIn(HIDDEN, said)
            self.assertEqual(said.count("a file of this name is not opened"), len(CLOSED), said)

    def test_a_file_beside_a_closed_one_is_still_found(self) -> None:
        for source in ("code", "docs"):
            said = json.loads(self.look(*(f"{source}:{name}:1" for name in (*CLOSED, *OPEN)), form="json"))
            self.assertEqual([p["path"] for p in said["places"]], list(OPEN), said["dropped"])
            self.assertEqual([d["place"] for d in said["dropped"]], [f"{source}:{name}:1" for name in CLOSED])
            self.assertNotIn(HIDDEN, json.dumps(said["dropped"]))

    @unittest.skipIf(os.name == "nt", "a link needs a right of its own there")
    def test_a_link_to_a_closed_file_is_not_followed(self) -> None:
        self.assertNotIn(HIDDEN, self.look("docs:plain.txt:1", code=1))

    def test_what_is_no_place_says_so(self) -> None:
        said = self.look("lamp.py", "other:lamp.py:1", "code:lamp.py:2-1", "code:lamp.py:1-900", "code:lamp.py:50", code=1)
        for why in ("no place", "no such source", "1 to 60 lines", "no text at these lines"):
            self.assertIn(why, said)

    def test_json_and_nothing_is_written(self) -> None:
        before = {p: p.read_bytes() for p in (self.kb / "dumps").iterdir()}
        said = json.loads(self.look("code:lamp.py:1", "code:no.py:1", form="json"))
        self.assertEqual([(p["path"], p["badge"], p["found_by"]) for p in said["places"]], [("lamp.py", "heuristic:미확인", "model")])
        self.assertEqual(len(said["dropped"]), 1)
        self.assertEqual({p: p.read_bytes() for p in (self.kb / "dumps").iterdir()}, before)

    def test_an_answer_says_when_to_look_there_and_where(self) -> None:
        for question, looks in (("who feeds the hedgehog", True), ("lamp", False)):
            with self.subTest(question=question):
                said = run(answer, "--kb", str(self.kb), question)[1]
                self.assertEqual(answer.LOOK in said, looks, said)
                self.assertEqual(f"code={self.code}" in said, looks)


if __name__ == "__main__":
    unittest.main()
