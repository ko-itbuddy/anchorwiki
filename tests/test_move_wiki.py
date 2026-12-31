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
from gungye_wiki.adapters.moved_mark import MovedAway, put_mark
from gungye_wiki.adapters.peers import list_file, read_identity, write_list
from gungye_wiki.domain.peers import ListedKB
from gungye_wiki.application.move_wiki_uc import differences
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.publicity import Seen
from scripts import add_source, build, check, delete, ingest, init, log, migrate, move_wiki, peers, query, record, review, update
from scripts._wiring import load_kb_context
from scripts.move_wiki import new_place
from tests import sourced
from tests.test_map_kb import commit, git, run
from tests.living_codec import read_rows

PRIVATE_SERVER, PUBLIC_SERVER = Seen(status=401), Seen(status=200, kind="application/x-git-upload-pack-advertisement")


class _FakeLook:
    def __init__(self, rows: Rows, times: dict[str, list[dict[str, str]]]) -> None:
        self._rows = rows
        self._times = times

    def everything(self) -> Rows:
        return self._rows

    def deletions(self) -> Deletions:
        return Deletions([])

    def uids(self) -> dict:
        return {}

    def times(self) -> dict[str, list[dict[str, str]]]:
        return self._times

    def format_errors(self) -> list[str]:
        return []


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

    def _with_external_pack(self) -> Path:
        """Create a custom pack beside the old KB so the old KB may read it, then point kb.toml at it."""
        pack = self.old.parent / "packs" / "custom-pack"
        shutil.copytree(Path(move_wiki.ROOT) / "packs" / "code-repo", pack)
        pack_toml = pack / "pack.toml"
        pack_toml.write_text(pack_toml.read_text(encoding="utf-8").replace('name = "code-repo"', 'name = "custom-pack"', 1), encoding="utf-8")
        kb_toml = self.old / "kb.toml"
        kb_toml.write_text(kb_toml.read_text(encoding="utf-8").replace("packs/code-repo", "../packs/custom-pack"), encoding="utf-8")
        return pack

    def test_missing_source_row_time_is_tolerated_when_rewritten(self) -> None:
        old_rows = Rows()
        old_rows.upsert("source", {"name": "shop", "location": "../../shop", "kind": "code", "main_branch": "main", "settings_json": "{}"})
        new_rows = Rows()
        new_rows.upsert("source", {"name": "shop", "location": "../..", "kind": "code", "main_branch": "main", "settings_json": "{}"})
        old = _FakeLook(old_rows, {})
        new = _FakeLook(new_rows, {"source:shop": [{"created_at": "2026-01-01", "updated_at": "2026-01-01", "said": ""}]})
        self.assertEqual(differences(old, new, {"shop": "../.."}), [])  # type: ignore[arg-type]

        # Real time changes and added non-rewritten keys must still fail.
        old_with_time = _FakeLook(old_rows, {"source:shop": [{"created_at": "2026-01-01", "updated_at": "2026-01-01", "said": ""}]})
        changed_created = _FakeLook(new_rows, {"source:shop": [{"created_at": "2026-01-02", "updated_at": "2026-01-02", "said": ""}]})
        self.assertEqual(differences(old_with_time, changed_created, {"shop": "../.."}), ["the times"])  # type: ignore[arg-type]
        added_node = _FakeLook(new_rows, {"node:a": [{"created_at": "2026-01-01", "updated_at": "2026-01-01", "said": ""}]})
        self.assertEqual(differences(old, added_node, {"shop": "../.."}), ["the times"])  # type: ignore[arg-type]
        added_other_source = _FakeLook(new_rows, {"source:other": [{"created_at": "2026-01-01", "updated_at": "2026-01-01", "said": ""}]})
        self.assertEqual(differences(old, added_other_source, {"shop": "../.."}), ["the times"])  # type: ignore[arg-type]

    def test_external_pack_refused_before_copy_without_with_pack(self) -> None:
        self._with_external_pack()
        new = self.project / "docs" / "kb"
        code, out = self.move(new, "--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("outside its own repository", out)
        self.assertIn("--with-pack", out)
        self.assertFalse(new.exists())

    def test_with_pack_dry_run_and_apply_copy_pack_relatively(self) -> None:
        pack = self._with_external_pack()
        new = self.project / "docs" / "kb"
        before = files(self.tmp)
        code, out = self.move(new, "--with-pack")
        self.assertEqual(code, 0, out)
        self.assertIn("pack custom-pack:", out)
        self.assertIn("--with-pack --apply", out)
        self.assertEqual(files(self.tmp), before)
        self.assertFalse(new.exists())

        old_files = files(self.old)
        code, out = self.move(new, "--with-pack", "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(files(self.old), old_files)
        copied_pack = new.parent / "packs" / "custom-pack"
        self.assertTrue((copied_pack / "pack.toml").is_file())
        self.assertIn("../packs/custom-pack", (new / "kb.toml").read_text(encoding="utf-8"))
        self.assertEqual(files(copied_pack), files(pack))
        ctx = load_kb_context(str(new), sources="skip")
        self.assertEqual(ctx.cfg.pack, ("../packs/custom-pack",))

    def test_with_pack_refuses_non_empty_dest_symlink_git_and_duplicate_name(self) -> None:
        pack = self._with_external_pack()
        new = self.project / "docs" / "kb"
        dest_pack = new.parent / "packs" / "custom-pack"
        dest_pack.mkdir(parents=True)
        (dest_pack / "keep.txt").write_text("existing", encoding="utf-8")
        code, out = self.move(new, "--with-pack", "--apply")
        self.assertEqual(code, 1, out)
        self.assertFalse(new.exists())
        shutil.rmtree(dest_pack)

        link = pack / "extra-link"
        link.symlink_to(self.project / "app.py")
        code, out = self.move(new, "--with-pack", "--apply")
        self.assertEqual(code, 1, out)
        self.assertFalse(new.exists())
        link.unlink()

        git_dir = pack / ".git"
        git_dir.mkdir()
        code, out = self.move(new, "--with-pack", "--apply")
        self.assertEqual(code, 1, out)
        self.assertFalse(new.exists())
        git_dir.rmdir()

        other_pack = self.old.parent / "other" / "custom-pack"
        shutil.copytree(pack, other_pack)
        other_toml = other_pack / "pack.toml"
        other_toml.write_text(
            other_toml.read_text(encoding="utf-8").replace('name = "custom-pack"', 'name = "custom-pack-two"', 1),
            encoding="utf-8",
        )
        kb_toml = self.old / "kb.toml"
        kb_toml.write_text(
            kb_toml.read_text(encoding="utf-8").replace(
                'pack = "../packs/custom-pack"',
                'pack = ["../packs/custom-pack", "../other/custom-pack"]',
            ),
            encoding="utf-8",
        )
        code, out = self.move(new, "--with-pack", "--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("two external packs share the name", out)
        self.assertFalse(new.exists())

    # ---- the mark in the old folder

    def calls(self, script, *args: str) -> tuple[int, str]:
        code, out, err = run(script.main, *args)
        return code, out + err

    def test_the_old_folder_is_marked_and_nothing_else_in_it_changes(self) -> None:
        self.fill()
        git(self.old, "init", "-b", "main")
        git(self.old, "add", "-A")
        before, new = files(self.old), self.tmp / "moved" / "kb"
        code, out = self.move(new, "--apply")
        self.assertEqual(code, 0, out)
        mark = self.old / ".state" / "moved-to"
        self.assertEqual(mark.read_text(encoding="utf-8"), f"{new}\n")
        self.assertIn(f"marked as moved: {mark}. The mark is for this computer only and git leaves it out", out)
        self.assertEqual(files(self.old), before)
        self.assertNotIn(".state", git(self.old, "status", "--porcelain"))
        self.assertFalse((new / ".state" / "moved-to").exists())
        for script, words in ((check, ()), (query, ("kept",)), (review, ("next",))):
            with self.subTest(script.__name__):
                self.assertIn(f"WARN this wiki was moved to {new}", self.calls(script, *words, "--kb", str(self.old))[1])
        row = ("concept", "--json", '{"key": "k", "phrase": "k", "confidence": "heuristic"}')
        for script, words in ((record, row), (update, ()), (build, ()), (delete, ("node:decision.kept", "--reason", "r", "--apply")),
                              (peers, ("name", "--name", "other")), (log, ("add", "done", "[x] y"))):
            with self.subTest(script.__name__):
                code, said = self.calls(script, *words, "--kb", str(self.old))
                self.assertEqual(code, 1, said)
                self.assertIn(f"this wiki was moved to {new}", said)
                self.assertIn("--use-again", said)
        self.assertEqual(files(self.old), before)
        self.assertEqual(self.calls(record, *row, "--kb", str(new))[0], 0, "the new one takes writes")
        self.assertIn("can be changed again", self.ok(move_wiki, "--kb", str(self.old), "--use-again"))
        self.assertFalse(mark.exists())
        self.ok(record, *row, "--kb", str(self.old))
        self.assertIn("has no mark", self.ok(move_wiki, "--kb", str(self.old), "--use-again"))

    def test_a_write_that_no_command_line_stops_is_stopped_by_the_lock(self) -> None:
        ctx = load_kb_context(str(self.old), sources="skip")
        put_mark(self.old, self.tmp / "elsewhere")
        with self.assertRaisesRegex(MovedAway, "is its old folder; nothing was changed"), ctx.codec.change(str(ctx.dump_dir)):
            self.fail("the write began")
        with ctx.codec.look(str(ctx.dump_dir)) as look:
            look.everything()
        self.assertIn("no knowledge base is there now", self.calls(build, "--kb", str(self.old))[1])
        put_mark(self.old, self.old)  # moved there and back again by hand
        with ctx.codec.change(str(ctx.dump_dir)):
            pass

    def test_no_mark_where_git_would_take_it_along(self) -> None:
        git(self.old, "init", "-b", "main")
        (self.old / ".gitignore").write_text("kb.db\nkb.db-*\n", encoding="utf-8")
        new = self.tmp / "moved" / "kb"
        self.assertIn("add the line .state/ to", self.move(new)[1])
        code, out = self.move(new, "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("note move_wiki the old folder has no mark", out)
        self.assertFalse((self.old / ".state" / "moved-to").exists())

    def test_a_mark_that_came_through_git_counts_for_nothing(self) -> None:
        put_mark(self.old, self.tmp / "of-somebody-else")
        git(self.old, "init", "-b", "main")
        git(self.old, "add", "-f", ".state/moved-to")
        for script in (check, build):
            with self.subTest(script.__name__):
                code, said = self.calls(script, "--kb", str(self.old))
                self.assertEqual(code, 1, said)
                self.assertNotIn("of-somebody-else", said)
                self.assertIn("git tracks files in the .state folder", said)


if __name__ == "__main__":
    unittest.main()
