"""A search may start from the last checked view, but only while nothing behind it has changed."""

from __future__ import annotations

import os
import re
import shutil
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
from tests import in_program  # noqa: E402
from tests.links_here import LINKS, NO_LINKS  # noqa: E402
from gungye_wiki.adapters import program  # noqa: E402
from gungye_wiki.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.vcs import source_files  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.application import view_uc  # noqa: E402
from gungye_wiki.domain.model import DriftStatus, Locator, Source  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind, make_view  # noqa: E402
from tests.hosted import HOST, use_host  # noqa: E402
from tests.test_fresh_read import CODE_V1, CODE_V2, DOC_V1, DOC_V2, GitKBCase, commit_push, git  # noqa: E402


def timeless(answer: str) -> str:
    """An answer prints when it looked at the sources and how old their commits are; everything else must be equal."""
    answer = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+\+00:00", "<time>", answer)
    return re.sub(
        r"\b(committed|last checked|last read) (?:just now|less than a minute ago|\d+ (?:minute|hour|day)s? ago)",
        r"\1 <age>",
        answer,
    )


class _KeptCase(GitKBCase):
    """`app` is read from its remote, `notes` is a plain folder without git."""

    def setUp(self) -> None:
        super().setUp()
        self.machine = self.tmp / "machine"
        env = mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.machine))
        env.start()
        self.addCleanup(env.stop)
        self.set_cache("sqlite-cache")
        self.notes = self.tmp / "notes"
        self.notes.mkdir()
        (self.notes / "guide.md").write_text(DOC_V1, encoding="utf-8")
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        self.ok("add_source", "notes", str(self.notes), "--kind", "doc")
        for script in ("fetch", "ingest", "extract", "build"):
            self.ok(script)

    def set_cache(self, name: str) -> None:
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        toml = self.kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace('"null"', f'"{name}"'), encoding="utf-8")

    def kept(self) -> dict[str, int]:
        """The kept views and when each was written: a search that reuses one leaves this as it is."""
        return {str(p): p.stat().st_mtime_ns for p in self.machine.glob("views/*/*/view.json")}

    def unkept(self, *args: str) -> str:
        """What the same search says when it checks everything."""
        self.set_cache("null")
        try:
            return self.ok(*args)
        finally:
            self.set_cache("sqlite-cache")


class ReuseTest(_KeptCase):
    def test_the_second_search_reuses_the_view_and_says_the_same(self) -> None:
        for args in (("query", "refund"), ("query", "refund", "--include-stale"), ("answer", "refund window")):
            full = timeless(self.unkept(*args))
            self.assertEqual(timeless(self.ok(*args)), full)
            before = self.kept()
            self.assertEqual(len(before), 1)
            self.assertEqual(timeless(self.ok(*args)), full)
            self.assertEqual(self.kept(), before)

    def test_the_view_with_refuted_rows_is_kept_beside_the_other(self) -> None:
        def both() -> tuple[str, str]:
            return timeless(self.ok("query", "refund")), timeless(self.ok("query", "refund", "--include-refuted"))
        plain, refuted = both()
        kept = self.kept()
        self.assertEqual(len(kept), 2)
        self.assertEqual(both(), (plain, refuted))
        self.assertEqual(self.kept(), kept)
        self.assertEqual(refuted, timeless(self.unkept("query", "refund", "--include-refuted")))

    def test_a_new_remote_commit_is_seen_at_once_and_so_is_its_revert(self) -> None:
        first = self.ok("query", "apply_refund")
        self.assertNotIn("[Changed originals]", first)
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        changed = self.ok("query", "apply_refund")
        self.assertIn("[Changed originals]", changed)
        self.assertIn("return amount - 1", changed)
        self.assertEqual(timeless(changed), timeless(self.ok("query", "apply_refund")))
        self.assertEqual(timeless(changed), timeless(self.unkept("query", "apply_refund")))
        commit_push(self.author, {"code/app.py": CODE_V1}, "back")
        self.assertNotIn("[Changed originals]", self.ok("query", "apply_refund"))

    def test_an_edit_that_keeps_size_and_time_is_seen_at_once(self) -> None:
        guide = self.notes / "guide.md"
        self.assertNotIn("[Changed originals]", self.ok("query", "window"))
        old = guide.stat()
        guide.write_text(DOC_V1.replace("thirty", "twenty"), encoding="utf-8")
        os.utime(guide, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.assertEqual(guide.stat().st_size, old.st_size)
        for _ in range(2):
            changed = self.ok("query", "window")
            self.assertIn("[Changed originals]", changed)
            self.assertIn("twenty", changed)
        (self.notes / "other.md").write_text("# Other\n\nThis file stays.\n", encoding="utf-8")  # an emptied folder counts as away
        guide.unlink()
        self.assertIn("gone: 1 item(s)", self.ok("query", "window"))  # the rule; the row of the document itself is not searched

    def test_changed_dumps_make_a_new_view(self) -> None:
        self.ok("query", "refund")
        before = self.kept()
        self.ok("record", "concept", "--json", '{"key":"moneyback","phrase":"money back","confidence":"heuristic"}')
        self.ok("query", "refund")
        self.assertEqual(len(self.kept()), 1)
        self.assertNotEqual(self.kept(), before)

    def test_a_damaged_copy_is_not_used(self) -> None:
        full = self.ok("query", "refund")
        for db in self.machine.glob("views/*/*/full/*"):
            db.write_bytes(db.read_bytes()[:-1] + b"x")
        self.assertEqual(self.ok("query", "refund"), full)

    def test_a_kb_without_a_cache_keeps_nothing(self) -> None:
        self.unkept("query", "refund")
        self.assertEqual(self.kept(), {})

    def test_an_edit_during_the_check_is_not_kept(self) -> None:
        build = view_uc.build_view

        def edited_meanwhile(*args, **kwargs):
            result = build(*args, **kwargs)
            (self.notes / "guide.md").write_text(DOC_V2, encoding="utf-8")
            return result

        with command_scope(), tempfile.TemporaryDirectory() as work:
            ctx = load_kb_context(str(self.kb), sources="skip")
            stores, cache, notes = make_view(ctx.cfg, ctx.kb_dir, Path(work))
            with mock.patch.object(view_uc, "build_view", edited_meanwhile):
                view, errors = view_uc.open_view(
                    ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
                    kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache,
                )
        self.assertEqual(errors, [])
        self.assertIsNotNone(view)
        self.assertEqual(self.kept(), {})
        self.assertIn("fourteen", self.ok("query", "window"))


class SupersededTest(unittest.TestCase):
    def test_replaced_regulations_are_marked_the_same_from_a_kept_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "town-library"
            shutil.copytree(ROOT / "examples" / "town-library", library, ignore=tests.AS_IN_GIT)
            env = {"GUNGYE_WIKI_CACHE_DIR": str(Path(tmp) / "machine")}
            toml = library / "kb" / "kb.toml"
            text = toml.read_text(encoding="utf-8")

            def run(script: str, *args: str) -> str:
                cp = in_program.start(script, [*args, "--kb", str(library / "kb")], env)
                self.assertEqual(cp.returncode, 0, cp.stderr)
                return cp.stdout

            toml.write_text(text.replace("sqlite-cache", "null"), encoding="utf-8")
            run("fetch")
            full = run("query", "대출 기간")
            self.assertIn("superseded ->", full)
            toml.write_text(text, encoding="utf-8")
            self.assertEqual([run("query", "대출 기간") for _ in range(2)], [full, full])
            self.assertEqual(len(list(Path(tmp).glob("machine/views/*/*/view.json"))), 1)


class StateTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def test_folder_state_follows_names_and_contents_and_gives_up_on_large_folders(self) -> None:
        (self.tmp / "a.md").write_text("one", encoding="utf-8")
        first = source_files.content_state(self.tmp)
        (self.tmp / "a.md").rename(self.tmp / "b.md")
        renamed = source_files.content_state(self.tmp)
        self.assertEqual(len({first, renamed, None}), 3)
        with mock.patch.object(source_files, "STATE_LIMIT", 2):
            self.assertIsNone(source_files.content_state(self.tmp))

    def test_a_shallow_clone_has_no_state(self) -> None:
        use_host(self, self.tmp)
        full, shallow = self.tmp / "full", self.tmp / "shallow"
        git(self.tmp, "init", "-q", "-b", "main", str(full))
        for text in ("one", "two"):
            (full / "a.py").write_text(text, encoding="utf-8", newline="\n")
            git(full, "add", "-A")
            git(full, "commit", "-qm", text)
        git(self.tmp, "clone", "-q", "--depth", "1", f"{HOST}full", str(shallow))
        adapter = CodeEvidenceAdapter(GitVersionControl())

        def state(folder: Path) -> str | None:
            return adapter.state(Source("app", "code", str(folder), "main", "{}"))

        self.assertEqual(state(full), git(full, "rev-parse", "HEAD"))
        self.assertIsNone(state(shallow))

    def repo(self) -> Path:
        repo = self.tmp / "repo"
        git(self.tmp, "init", "-q", "-b", "main", str(repo))
        for version in ("v1", "v2"):
            (repo / "svc" / version).mkdir(parents=True)
            (repo / "svc" / version / "app.py").write_text(CODE_V1 if version == "v1" else CODE_V2, encoding="utf-8", newline="\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "one")
        return repo

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_folder_with_a_link_has_no_state(self) -> None:
        base, outside = self.tmp / "docs", self.tmp / "outside"
        for folder in (base, outside):
            folder.mkdir()
            (folder / "a.md").write_text(DOC_V1, encoding="utf-8")
        self.assertIsNotNone(source_files.content_state(base))
        for target in (outside, outside / "a.md", self.tmp / "missing"):
            (base / "current").symlink_to(target)
            self.assertIsNone(source_files.content_state(base), target)
            (base / "current").unlink()
        self.assertIsNotNone(source_files.content_state(base))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "getuid") or os.getuid() == 0, "needs POSIX rights")
    def test_a_folder_that_cannot_be_listed_has_no_state(self) -> None:
        closed = self.tmp / "docs" / "closed"
        closed.mkdir(parents=True)
        (closed / "a.md").write_text(DOC_V1, encoding="utf-8")
        closed.chmod(0o311)
        self.addCleanup(closed.chmod, 0o755)
        self.assertIsNone(source_files.content_state(self.tmp / "docs"))

    def test_the_state_of_code_names_the_folder_that_is_read(self) -> None:
        repo = self.repo()
        adapter = CodeEvidenceAdapter(GitVersionControl())
        states = {adapter.state(Source("app", "code", str(repo / f), "main", "{}")) for f in ("", "svc/v1", "svc/v2")}
        self.assertEqual(len(states - {None}), 3)

    def test_the_program_includes_the_command_line_scripts(self) -> None:
        module = self.tmp / "gungye_wiki" / "adapters" / "program.py"
        script = self.tmp / "scripts" / "_wiring.py"
        for path in (module, script):
            path.parent.mkdir(parents=True)
            path.write_text("one = 1\n", encoding="utf-8")
        with mock.patch.object(program, "_ROOT", self.tmp):
            before = program.program_id()
            script.write_text("one = 2\n", encoding="utf-8")
            program._hash_of.cache_clear()  # as in the next process
            self.assertNotEqual(program.program_id(), before)

    def test_replaced_objects_and_grafts_do_not_change_what_a_commit_means(self) -> None:
        repo = self.repo()
        first = git(repo, "rev-parse", "HEAD")
        (repo / "b.py").write_text("b = 1\n", encoding="utf-8", newline="\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "two")
        tip = git(repo, "rev-parse", "HEAD")
        vcs, src = GitVersionControl(), Source("app", "code", str(repo), "main", "{}")
        git(repo, "replace", git(repo, "rev-parse", "HEAD:svc/v1/app.py"), git(repo, "rev-parse", "HEAD:svc/v2/app.py"))
        self.assertEqual(vcs.show(src, tip, "svc/v1/app.py"), CODE_V1)
        (repo / ".git" / "info").mkdir(exist_ok=True)
        (repo / ".git" / "info" / "grafts").write_text(f"{tip}\n", encoding="utf-8")
        self.assertTrue(vcs.is_ancestor(src, first, "main"))

    def test_history_is_judged_at_the_commit_of_the_state(self) -> None:
        repo = self.repo()
        first = git(repo, "rev-parse", "HEAD")
        (repo / "b.py").write_text("b = 1\n", encoding="utf-8", newline="\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "two")
        later = git(repo, "rev-parse", "HEAD")
        adapter, src = CodeEvidenceAdapter(GitVersionControl()), Source("app", "code", str(repo), "main", "{}")
        loc = Locator("code", {"path": "svc/v1/app.py", "line": 1, "line_end": 2})
        anchor = adapter.anchor(src, loc)
        git(repo, "update-ref", "refs/heads/main", first)
        with command_scope():
            self.assertEqual(adapter.state(src), first)
            git(repo, "update-ref", "refs/heads/main", later)  # another command moves the branch meanwhile
            drift = adapter.is_current(src, loc, anchor)  # its commit came after that state; the same lines stand in it
            assert drift.new_anchor is not None
            self.assertEqual((drift.status, drift.new_anchor.data["commit"]), (DriftStatus.MOVED, first))

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX owner and mode")
    def test_a_folder_others_can_write_is_neither_read_nor_written(self) -> None:
        base, work, kb = self.tmp / "machine" / "views", self.tmp / "work", self.tmp / "kb"
        for folder in (work, kb):
            folder.mkdir()
        cache = FolderViewCache(base, kb, work)
        cache.keep("k", {"a": 1})

        def restored() -> object:
            return cache.restore("k", lambda meta: True)

        self.assertEqual(restored(), {"a": 1})
        for folder in (base.parent, base, cache.kept, cache.kept / "k"):
            folder.chmod(0o770)
            self.assertIsNone(restored(), folder)
            if folder.name != "k":
                cache.keep("other", {})
                self.assertEqual(folder.stat().st_mode & 0o777, 0o770)
                self.assertFalse((cache.kept / "other").exists())
            folder.chmod(0o700)
        self.assertEqual(restored(), {"a": 1})
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertIsNone(restored())

    def test_copies_of_deleted_kbs_are_dropped(self) -> None:
        base, work = self.tmp / "views", self.tmp / "work"
        work.mkdir()
        for name in ("one", "two"):
            (self.tmp / name).mkdir()
            FolderViewCache(base, self.tmp / name, work).keep("k", {})
        self.assertEqual(len(list(base.iterdir())), 2)
        (self.tmp / "one").rmdir()
        FolderViewCache(base, self.tmp / "two", work).keep("k2", {})
        self.assertEqual([p.name for p in base.glob("*/k*") if p.is_dir()], ["k2"])


if __name__ == "__main__":
    unittest.main()
