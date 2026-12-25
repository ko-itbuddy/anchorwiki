"""`move_wiki.py`: a wiki goes into the repository of a project or out of it, and says the same there."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (settings of the test run)
from kagkit.adapters.peers import list_file, read_identity, write_list
from kagkit.domain.peers import ListedKB
from kagkit.domain.publicity import Seen
from scripts import add_source, delete, ingest, init, migrate, move_wiki, record, review
from scripts._wiring import load_kb_context
from scripts.move_wiki import new_place
from tests import sourced
from tests.test_map_kb import commit, git, run
from tests.living_codec import read_rows

PRIVATE_SERVER, PUBLIC_SERVER = Seen(status=401), Seen(status=200, kind="application/x-git-upload-pack-advertisement")


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".state" not in p.parts and p.name != "kb.db"}


class Places(unittest.TestCase):
    def test_a_source_keeps_its_folder_and_one_inside_the_wiki_moves_with_it(self) -> None:
        old, new = Path("/w/beside/kb").resolve(), Path("/w/shop/docs/wiki").resolve()
        for written, after in (("../../shop", "../.."), ("units", "units"), ("../kb/units", "units"),
                               ("https://example.invalid/a", "https://example.invalid/a"), (str(old.parent), str(old.parent)),
                               (str(old / "units"), (new / "units").as_posix()),
                               # the repository around the new folder: the clone of a teammate lies elsewhere
                               (str(Path("/w/shop").resolve()), "../..")):
            with self.subTest(written):
                self.assertEqual(new_place(written, old, new), after)


class Moving(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.old, self.project = self.tmp / "shop-wiki" / "kb", self.tmp / "shop"
        self.project.mkdir()
        git(self.project, "init", "-b", "main")
        commit(self.project, {"app.py": "A = 1\n"})
        self.ok(init, "--pack", "packs/code-repo", "--kb", str(self.old))

    def ok(self, script, *args: str) -> str:
        code, out, err = run(script.main, *args)
        self.assertEqual(code, 0, out + err)
        return out

    def move(self, to: Path, *more: str, server: Seen = PRIVATE_SERVER) -> tuple[int, str]:
        with mock.patch.object(move_wiki.AnonymousQuestion, "ask", return_value=server):
            code, out, err = run(move_wiki.main, "--kb", str(self.old), "--to", str(to), *more)
        return code, out + err

    def fill(self) -> None:
        """A source named from beside, one reviewed fact and one deleted fact."""
        self.ok(add_source, "shop", "../../shop", "--kind", "code", "--kb", str(self.old))
        for name in ("kept", "gone"):
            row = {"id": f"decision.{name}", "type": "decision", "label": name, "summary": "", "origin": "agent", "confidence": "heuristic",
                   "attrs_json": '{"state": "open", "question": "q", "owner": "lead", "default": "none"}'}
            self.ok(record, "node", "--json", json.dumps(row), *sourced.a_line(self.old), "--kb", str(self.old))
        self.ok(review, "add", "--row-key", "node:decision.kept", "--verdict", "unresolved", "--reason", "seen", "--kb", str(self.old))
        self.ok(delete, "node:decision.gone", "--reason", "wrong", "--apply", "--kb", str(self.old))

    def said(self, kb: Path) -> tuple:
        ctx = load_kb_context(str(kb), sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as look:
            rows = look.everything()
            return ([rows.table(t) for t in ("node", "evidence", "review")], sorted(look.deletions().entries), look.uids())

    def test_without_apply_it_shows_and_changes_nothing(self) -> None:
        self.ok(add_source, "shop", "../../shop", "--kind", "code", "--kb", str(self.old))
        before = files(self.tmp)
        code, out = self.move(self.project / "docs" / "kb")
        self.assertEqual(code, 0, out)
        self.assertIn("'../../shop' -> '../..'", out)
        self.assertIn("--apply", out)
        self.assertEqual(files(self.tmp), before)
        self.assertFalse((self.project / "docs").exists())

    def test_the_copy_says_the_same_and_the_old_one_stays(self) -> None:
        self.fill()
        write_list(lambda _: [ListedKB("shop", str(self.old), read_identity(self.old).id)])
        self.addCleanup(list_file().unlink)
        before, listed, new = files(self.old), list_file().read_bytes(), self.project / "docs" / "kb"
        code, out = self.move(new, "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(files(self.old), before)
        self.assertEqual(self.said(new), self.said(self.old))
        ctx = load_kb_context(str(new), sources="skip")
        places = {str(s["name"]): (new / str(s["location"])).resolve() for s in read_rows(ctx.codec, str(ctx.dump_dir)).table("source")}
        self.assertEqual(places, {"shop": self.project, "said": Path(f"{self.old}-said")})
        self.assertEqual(list_file().read_bytes(), listed)
        for told in ("your list", "peers.py add", str(self.old)):
            self.assertIn(told, out)

    def test_a_folder_below_the_home_may_be_written_with_its_sign(self) -> None:
        """`'~/x'` in quotes reaches the program as it is written, on Windows always."""
        with mock.patch.dict(os.environ, HOME=str(self.tmp), USERPROFILE=str(self.tmp)):
            self.ok(init, "--pack", "packs/code-repo", "--kb", "~/mine")
            self.ok(add_source, "app", "~/shop", "--kind", "code", "--branch", "main", "--kb", "~/mine")
            code, said = self.move(Path("~/shop/wiki"))
        self.assertEqual((code, (self.tmp / "mine" / "kb.toml").is_file()), (0, True), said)
        self.assertIn(str(self.project / "wiki"), said)

    def test_an_old_folder_that_is_a_repository_of_its_own_is_told_apart(self) -> None:
        self.fill()
        git(self.old, "init", "-b", "main")
        code, out = self.move(self.project / "docs" / "kb", "--apply")
        self.assertEqual(code, 0, out)
        self.assertNotIn(".git,", out.split("source ")[0])
        self.assertIn("its history is only there", out)

    def test_texts_that_no_file_holds_go_along(self) -> None:
        self.fill()
        self.ok(ingest, "--kb", str(self.old))
        self.ok(migrate, "--format", "--kb", str(self.old))
        new = self.project / "docs" / "kb"
        code, out = self.move(new, "--apply")
        self.assertEqual(code, 0, out)
        there, here = (read_rows(ctx.codec, str(ctx.dump_dir)).table("chunk")
                       for ctx in (load_kb_context(str(kb), sources="skip") for kb in (self.old, new)))
        self.assertTrue(there and all(r["text"] for r in there), there)
        self.assertEqual(here, there)

    def test_a_target_that_holds_something_is_refused(self) -> None:
        (self.project / "kb").mkdir()
        (self.project / "kb" / "note.txt").write_text("mine", encoding="utf-8")
        for to in (self.project / "kb", self.old / "inside", self.project / "app.py"):
            with self.subTest(to.name):
                code, out = self.move(to, "--apply")
                self.assertEqual(code, 1, out)
        self.assertEqual(files(self.project / "kb"), {"note.txt": b"mine"})

    def test_a_repository_that_is_public_or_cannot_be_told_is_refused(self) -> None:
        git(self.project, "remote", "add", "origin", "https://git.example.invalid/shop.git")
        for server, word in ((PUBLIC_SERVER, "public"), (Seen(trouble="no network"), "could not be told")):
            with self.subTest(word):
                code, out = self.move(self.project / "kb", "--apply", server=server)
                self.assertEqual(code, 1, out)
                self.assertIn(word, out)
                self.assertFalse((self.project / "kb").exists())
        code, out = self.move(self.project / "kb")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
