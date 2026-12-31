"""migrate.py --format --all moves every listed wiki or leaves it as it was, and --back puts the old files in their place."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import format_moves
from gungye_wiki.adapters.format_moves import AroundTheMove
from gungye_wiki.adapters.state_lock import state_lock
from gungye_wiki.application import move_format_uc
from gungye_wiki.domain.model import UntrustedRepositoryError
from scripts import _move_all, add_source, answer, build, ingest, init, migrate, peers
from tests.test_peers import run

OLD, NEW = "sqldump-5", "sqldump-6"
ALL = ("--format", "--all")
VALUE = "Zq7" + "mtR4vKp2"
SAID = "pass" + f"word = {VALUE}"


class MoveAllTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        own = {"GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache")}
        patch = mock.patch.dict(os.environ, own)
        patch.start()
        self.addCleanup(patch.stop)
        (self.tmp / "notes").mkdir()
        (self.tmp / "notes" / "a.md").write_text("# Refund\n\nA refund takes three days.\n", encoding="utf-8")

    def git(self, kb: Path, *args: str) -> str:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        return subprocess.run(["git", "-C", str(kb.parent), *who, *args], check=True, capture_output=True, text=True).stdout

    def wiki(self, name: str, *, repo: bool = True, commit: bool = True) -> Path:
        kb = self.tmp / name / "kb"
        kb.parent.mkdir()
        if repo:
            self.git(kb, "init", "-qb", "main")
        with mock.patch.object(init, "DEFAULT_FORMAT", OLD):
            self.ok(init, "--pack", "packs/policy-docs", "--name", name, "--visibility", "private", "--kb", str(kb))
        self.ok(add_source, "notes", "../../notes", "--kind", "doc", "--kb", str(kb))
        self.ok(ingest, "--kb", str(kb))
        self.ok(build, "--kb", str(kb))
        self.ok(peers, "add", str(kb))
        self.assertEqual(self.form(kb), OLD)
        if repo and commit:
            self.git(kb, "add", "-A")
            self.git(kb, "commit", "-qm", "wiki")
        return kb

    def ok(self, command: object, *args: str) -> str:
        code, said = run(command, *args)
        self.assertEqual(code, 0, said)
        return said

    def migrate(self, wanted: int, *args: str) -> str:
        code, said = run(migrate, *args)
        self.assertEqual(code, wanted, said)
        return said

    def form(self, kb: Path) -> str:
        return next(line.split('"')[1] for line in (kb / "kb.toml").read_text(encoding="utf-8").splitlines() if line.startswith("codec"))

    def files(self, kb: Path) -> dict[str, bytes]:
        return {f.relative_to(kb).as_posix(): f.read_bytes() for f in kb.rglob("*") if f.is_file() and ".state" not in f.parts}

    def with_value(self, name: str) -> Path:
        """A wiki of the old format with a heading that says a value in its rows, as a version before this one could write it."""
        kb = self.wiki(name, commit=False)
        chunks = kb / "dumps" / "chunk.sql"
        written = chunks.read_text(encoding="utf-8")
        self.assertIn('"section":"Refund"', written)
        chunks.write_text(written.replace('"section":"Refund"', f'"section":"Refund {SAID}"'), encoding="utf-8", newline="\n")
        self.ok(build, "--kb", str(kb))
        self.git(kb, "add", "-A")
        self.git(kb, "commit", "-qm", "wiki")
        return kb

    def says_the_value(self, kb: Path) -> list[str]:
        return [name for name, data in self.files(kb).items() if name.startswith("dumps/") and VALUE.encode() in data]

    def test_a_value_of_an_old_row_leaves_with_the_move_and_the_way_back_stays_open(self) -> None:
        for name, how in (("together", (*ALL, "--apply")), ("alone", ("--format",))):
            with self.subTest(name):
                kb = self.with_value(name)
                self.assertEqual(self.says_the_value(kb), ["dumps/chunk.sql"])
                said = self.migrate(0, *how, *(() if name == "together" else ("--kb", str(kb))))
                self.assertIn("written without it", said)
                self.assertNotIn(VALUE, said)
                self.assertEqual(self.says_the_value(kb), [])
                self.migrate(0, "--back", "--kb", str(kb), "--apply")
                self.assertEqual((self.form(kb), self.says_the_value(kb)), (OLD, ["dumps/chunk.sql"]))

    def test_such_a_move_that_fails_leaves_every_file_as_it_was(self) -> None:
        real = migrate._build_moved

        def fails(folder: str) -> tuple[bool, str]:
            real(folder)
            return False, "made to fail"

        faults: tuple[tuple[object, str, Callable[..., object]], ...] = (
            (migrate, "_build_moved", fails),
            (_move_all, "_failing", lambda folder: [] if self.form(folder) == OLD else ["C1_made_up"]),
            (_move_all, "masked_older_rows", mock.Mock(side_effect=ValueError("made to fail"))),
        )
        for number, (module, name, fault) in enumerate(faults):
            with self.subTest(number):
                kb = self.with_value(f"fault{number}")
                before = self.files(kb)
                with mock.patch.object(module, name, fault):
                    said = self.migrate(1, *ALL, "--apply")
                self.assertRegex(said, rf"fault{number}: not moved: .*; it is as it was")
                self.assertNotIn("written without it", said)
                self.assertEqual(self.files(kb), before)  # the database too
                self.migrate(0, *ALL, "--apply")

    def test_a_run_that_was_ended_before_the_rows_were_looked_over_does_that_when_it_goes_on(self) -> None:
        kb = self.with_value("ended")
        with mock.patch.object(_move_all, "masked_older_rows", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            run(migrate, *ALL, "--apply")
        self.assertEqual(self.form(kb), NEW)
        self.assertIn("written without it", self.migrate(0, *ALL, "--apply"))
        self.assertEqual(self.says_the_value(kb), [])

    def test_a_look_names_what_stops_each_and_changes_nothing(self) -> None:
        free, dirty, plain, shared = self.wiki("free"), self.wiki("dirty", commit=False), self.wiki("plain", repo=False), self.wiki("shared")
        self.git(shared, "remote", "add", "origin", "https://example.invalid/shared.git")
        lost = self.wiki("lost")
        lost.rename(lost.with_name("elsewhere"))
        before = [self.files(kb) for kb in (free, dirty, plain, shared)]
        said = self.migrate(0, *ALL)
        for name, wanted in (("free", "can move"), ("dirty", "cannot now"), ("plain", "say so"), ("shared", "say so"), ("lost", "cannot now")):
            self.assertRegex(said, rf"(?m)^{wanted} +{name} ")
        for reason in ("are not committed: commit them first", "git does not keep it", "others may share it", "1 of 5 would move now"):
            self.assertIn(reason, said)
        self.assertEqual([self.files(kb) for kb in (free, dirty, plain, shared)], before)

    def test_all_move_that_may_and_nothing_is_committed(self) -> None:
        one, two, shared = self.wiki("one"), self.wiki("two"), self.wiki("shared")
        self.git(shared, "remote", "add", "origin", "https://example.invalid/shared.git")
        said = self.migrate(1, *ALL, "--apply")
        self.assertEqual([self.form(kb) for kb in (one, two, shared)], [NEW, NEW, OLD])
        self.assertRegex(said, r"one: moved; backup .*sqldump-5; the way back.*: uv run scripts/migrate\.py --back --kb ")
        self.assertIn("others may share it", said)
        self.assertEqual(len(self.git(one, "log", "--oneline").splitlines()), 1)
        moved = self.files(one)
        self.migrate(0, *ALL, "--also", "shared", "--apply")
        self.assertEqual((self.form(shared), self.files(one)), (NEW, moved))
        self.assertIn("three days", self.ok(answer, "refund", "--kb", str(two)))
        self.assertIn("no wiki of this name", self.migrate(1, *ALL, "--also", "nobody"))

    def test_one_that_fails_is_as_it_was_and_the_next_follows(self) -> None:
        real, failing = migrate._build_moved, _move_all._failing

        def fails(folder: str) -> tuple[bool, str]:
            built = real(folder)
            return (False, "made to fail") if "bad" in folder else built

        def needs_a_yes(folder: str) -> tuple[bool, str]:
            if "bad" in folder:
                raise UntrustedRepositoryError("not accepted")
            return real(folder)

        seen = list[Path]()

        def fails_after(folder: Path) -> list[str]:
            seen.append(folder)
            return [*failing(folder), *(["C1_made_up"] if "bad" in str(folder) and seen.count(folder) == 2 else [])]

        faults: tuple[tuple[object, str, Callable[..., object]], ...] = (
            (migrate, "_build_moved", fails), (migrate, "_build_moved", needs_a_yes), (_move_all, "_failing", fails_after))
        for number, (module, name, fault) in enumerate(faults):
            with self.subTest(fault.__name__):
                bad, good = self.wiki(f"bad{number}"), self.wiki(f"good{number}")
                before = self.files(bad)
                with mock.patch.object(module, name, fault):
                    said = self.migrate(1, *ALL, "--apply")
                self.assertRegex(said, rf"bad{number}: not moved: .*; it is as it was")
                self.assertEqual(self.files(bad), before)  # the database too
                self.assertEqual(AroundTheMove(bad).going(), {})
                self.assertEqual(self.form(good), NEW)
                self.migrate(0, *ALL, "--apply")

    def test_a_check_that_failed_before_stops_no_move(self) -> None:
        kb = self.wiki("one")
        with mock.patch.object(_move_all, "_failing", return_value=["C7_evidence_current"]):
            self.migrate(0, *ALL, "--apply")
        self.assertEqual(self.form(kb), NEW)

    def test_evidence_that_waits_for_its_original_undoes_a_move_only_where_the_old_files_held_no_text(self) -> None:
        for name, held_texts in (("without", False), ("with", True)):
            with self.subTest(held_texts=held_texts):
                kb = self.wiki(name)
                with mock.patch.object(_move_all, "_failing", side_effect=[[], ["C8_evidence_servable"]]), \
                        mock.patch.object(_move_all, "_held_texts", return_value=held_texts):
                    said = self.migrate(0 if held_texts else 1, *ALL, "--apply")
                self.assertEqual(self.form(kb), NEW if held_texts else OLD)
                self.assertIn("scripts/update.py --kb" if held_texts else "it is as it was", said)
                self.migrate(0, *ALL, "--apply")

    def test_what_somebody_wrote_meanwhile_is_not_taken_back(self) -> None:
        kb = self.wiki("one")

        def written(folder: str) -> tuple[bool, str]:
            with (kb / "kb.toml").open("a", encoding="utf-8") as out:
                out.write("# by somebody\n")
            return False, "made to fail"

        with mock.patch.object(migrate, "_build_moved", written):
            self.assertIn("somebody wrote into it meanwhile", self.migrate(1, *ALL, "--apply"))
        self.assertIn("# by somebody", (kb / "kb.toml").read_text(encoding="utf-8"))

    def test_everything_around_a_move_is_written_under_one_lock_of_the_wiki(self) -> None:
        """`state_lock` hands out False to who holds it already in this thread."""
        steps = list[str]()

        def under_lock(name: str) -> object:
            real = getattr(AroundTheMove, name)

            def step(around: AroundTheMove, *args: object) -> object:
                with state_lock(around.kb_dir) as taken:
                    self.assertFalse(taken, f"{name} without the lock")
                steps.append(name)
                return real(around, *args)
            return mock.patch.object(AroundTheMove, name, step)

        def lock_taken(real: Callable[..., object], name: str) -> Callable[..., object]:
            def watched(self_: AroundTheMove) -> object:
                steps.append(name)
                return real(self_)
            return watched

        for name in ("begin", "is_moved", "end", "put_back", "put_back_database", "set_database_aside"):
            self.enterContext(under_lock(name))  # type: ignore[arg-type]
        self.enterContext(mock.patch.object(AroundTheMove, "locked", lock_taken(AroundTheMove.locked, "lock")))
        one = self.wiki("one")
        self.migrate(0, *ALL, "--apply")
        self.assertEqual(steps[:4], ["lock", "begin", "end", "is_moved"])  # nobody comes in between: `begin` calls `end` for what is left
        self.migrate(0, "--back", "--kb", str(one), "--apply")
        self.migrate(0, "--format", "--kb", str(one))
        steps.clear()
        self.wiki("bad")
        with mock.patch.object(migrate, "move_format", side_effect=ValueError("made to fail")):
            self.migrate(1, *ALL, "--apply")
        self.assertEqual([step for step in steps if step in ("lock", "begin", "put_back_database")], ["lock", "begin", "lock", "put_back_database"])

    def test_a_write_that_was_stopped_after_its_commit_is_finished_before_the_move_begins(self) -> None:
        kb = self.wiki("one")
        order = list[str]()
        with mock.patch.object(format_moves, "_recover", side_effect=lambda *_: order.append("finished")), \
                mock.patch.object(AroundTheMove, "begin", side_effect=lambda *_: order.append("begin")):
            self.migrate(0, *ALL, "--apply")
        self.assertEqual(order[:2], ["finished", "begin"])
        self.assertEqual(self.form(kb), NEW)

    def test_a_database_that_comes_back_is_never_half_there(self) -> None:
        kb = self.wiki("one")
        around, was = AroundTheMove(kb), (kb / "kb.db").read_bytes()
        with around.locked():
            around.begin([])
            (kb / "kb.db").write_bytes(b"another one")

            def breaks_off(source: Path, target: Path) -> None:
                Path(target).write_bytes(Path(source).read_bytes()[:100])
                raise OSError("no room")

            with mock.patch.object(format_moves.shutil, "copy2", breaks_off), self.assertRaises(OSError):
                around.put_back_database()
            self.assertEqual((kb / "kb.db").read_bytes(), b"another one")
            around.put_back_database()
        self.assertEqual((kb / "kb.db").read_bytes(), was)
        self.assertEqual(sorted(path.name for path in kb.glob("kb.db*")), ["kb.db"])

    def test_a_run_that_was_ended_goes_on_with_the_build_and_the_check(self) -> None:
        kb = self.wiki("one")
        with mock.patch.object(migrate, "_build_moved", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            run(migrate, *ALL, "--apply")
        self.assertEqual(self.form(kb), NEW)
        self.assertRegex(self.migrate(0, *ALL), r"(?m)^goes on +one ")
        self.assertIn("one: moved; backup", self.migrate(0, *ALL, "--apply"))
        self.assertRegex(self.migrate(0, *ALL), r"(?m)^done +one ")

    def stopped_before_the_settings(self, name: str) -> Path:
        """The files are exchanged and kb.toml still names the old format."""
        kb = self.wiki(name)
        with mock.patch.object(move_format_uc, "set_codec", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            run(migrate, *ALL, "--apply")
        self.assertEqual(self.form(kb), OLD)
        self.assertNotEqual(self.git(kb, "status", "--porcelain", "--", "kb/dumps"), "")
        return kb

    def test_a_move_that_was_ended_before_its_last_step_is_finished(self) -> None:
        kb = self.stopped_before_the_settings("one")
        self.assertRegex(self.migrate(0, *ALL), r"(?m)^goes on +one ")
        self.assertIn("stopped midway", self.migrate(1, "--back", "--kb", str(kb), "--apply"))
        self.assertIn("one: moved; backup", self.migrate(0, *ALL, "--apply"))
        self.assertEqual((self.form(kb), AroundTheMove(kb).going()), (NEW, {}))
        alone = self.stopped_before_the_settings("two")
        self.migrate(0, "--format", "--kb", str(alone))
        self.assertEqual(self.form(alone), NEW)

    def test_a_file_of_the_new_format_among_old_ones_still_stops_the_move(self) -> None:
        kb = self.wiki("one")
        (kb / "dumps" / "chunk_anchor.sql").write_bytes(b"")
        self.git(kb, "add", "-A")
        self.git(kb, "commit", "-qm", "a file too many")
        self.assertIn("holds what is no file of the format", self.migrate(1, *ALL, "--apply"))
        self.assertEqual(self.form(kb), OLD)

    def test_a_way_back_that_was_ended_before_its_last_step_is_finished(self) -> None:
        kb = self.wiki("one")
        self.migrate(0, *ALL, "--apply")
        real = format_moves._replace

        def then_ended(*args: object) -> None:
            real(*args)  # type: ignore[arg-type]
            raise KeyboardInterrupt

        with mock.patch.object(format_moves, "_replace", then_ended), self.assertRaises(KeyboardInterrupt):
            run(migrate, "--back", "--all", "--apply")
        self.assertEqual(self.form(kb), NEW)
        self.migrate(0, "--back", "--all", "--apply")
        self.assertEqual(self.git(kb, "status", "--porcelain", "--", "kb/dumps", "kb/kb.toml"), "")

    def test_back_puts_the_old_files_in_their_place(self) -> None:
        kb = self.wiki("one")
        self.migrate(0, *ALL, "--apply")
        moved = self.files(kb)
        self.assertIn("would go back to sqldump-5", self.migrate(0, "--back", "--kb", str(kb)))
        self.assertEqual(self.files(kb), moved)
        self.migrate(0, "--back", "--all", "--apply")
        self.assertEqual(self.form(kb), OLD)
        self.assertEqual(self.git(kb, "status", "--porcelain", "--", "kb/dumps", "kb/kb.toml"), "")
        self.assertIn("nothing to go back from", self.migrate(0, "--back", "--kb", str(kb)))
        self.assertFalse((kb / "kb.db").exists())  # 0.5.0 does not build over a database that a newer version made
        self.assertEqual(len(list(kb.glob("kb.db-legacy-*"))), 1)
        self.ok(build, "--kb", str(kb))
        self.assertIn("three days", self.ok(answer, "refund", "--kb", str(kb)))

    def test_back_stops_where_rows_were_written_since(self) -> None:
        kb = self.wiki("one")
        self.migrate(0, "--format", "--kb", str(kb))
        (self.tmp / "notes" / "a.md").write_text("# Refund\n\nA refund takes nine days.\n", encoding="utf-8")
        self.ok(ingest, "--kb", str(kb))
        now = self.files(kb)
        self.assertIn("--without-later-rows", self.migrate(1, "--back", "--kb", str(kb), "--apply"))
        self.assertEqual(self.files(kb), now)
        self.assertIn("its state until now is in", self.migrate(0, "--back", "--kb", str(kb), "--without-later-rows", "one", "--apply"))
        self.assertEqual(self.form(kb), OLD)
        [kept] = (kb / ".state" / "backup").glob(f"*-{NEW}")
        self.assertEqual((kept / "kb.toml").read_bytes(), now["kb.toml"])

    def test_back_without_a_backup_changes_nothing(self) -> None:
        kb = self.tmp / "fresh"
        self.ok(init, "--pack", "packs/policy-docs", "--name", "fresh", "--kb", str(kb))
        before = self.files(kb)
        self.assertIn("no backup of an older format is there", self.migrate(1, "--back", "--kb", str(kb), "--apply"))
        self.assertEqual(self.files(kb), before)

    def test_options_that_do_not_go_together_are_refused(self) -> None:
        for args in (("--all",), ("--all", "--format", "--back"), ("--back", "--ids"), ("--format", "--all", "--answers", "x"), ("--format", "--also", "x"),
                     ("--format", "--all", "--kb", str(self.tmp)), ("--back", "--all", "--also", "x"), ("--format", "--all", "--without-later-rows", "x")):
            with self.subTest(args):
                self.migrate(2, *args)


if __name__ == "__main__":
    unittest.main()
