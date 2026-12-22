"""The first search after a change checks only what changed, and must say what a full check says."""

from __future__ import annotations

import json
import os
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

from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.application import view_uc  # noqa: E402
from kagkit.domain.model import TABLE_ORDER  # noqa: E402
from scripts._wiring import (  # noqa: E402
    close_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_history,
    make_vcs_by_kind,
    make_view,
)
from test_fresh_read import commit_push, git  # noqa: E402
from test_view_reuse import _KeptCase  # noqa: E402

FUNCTIONS = "def {0}_first(a):\n    return a\n\n\ndef {0}_second(b):\n    return b + 1\n"
GUIDE = "# {0} rule\n\nThe {0} window is thirty days.\n\n## Detail\n\nAsk for the {0} slip.\n"


def checked_view(kb: Path, *, keep: bool) -> dict[str, object]:
    """Everything a search can see. Without `keep` no earlier finding is read: a full check."""
    with command_scope(), tempfile.TemporaryDirectory() as work:
        try:
            ctx = load_kb_context(str(kb))
            stores, cache = make_view(ctx.cfg, ctx.kb_dir, Path(work))
            view, errors = view_uc.open_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, cache=cache if keep else None,
                latest_sources=ctx.snapshotted, history=make_history(),
            )
            if view is None:
                return {"errors": errors}
            return {
                "full": [view.full.load_all().table(t) for t in TABLE_ORDER],
                "current": [view.current.load_all().table(t) for t in TABLE_ORDER],
                "stale": list(view.stale.items()),
                "superseded": list(view.superseded.items()),
                "downgraded": view.downgraded,
            }
        finally:
            close_snapshots()


class FirstSearchTest(_KeptCase):
    def setUp(self) -> None:
        super().setUp()
        commit_push(self.author, {f"code/{n}.py": FUNCTIONS.format(n) for n in ("alpha", "beta", "gamma")}, "more")
        for name in ("lamp", "door"):
            (self.notes / f"{name}.md").write_text(GUIDE.format(name), encoding="utf-8")
        self.index()
        self.same("start")

    def index(self) -> None:
        for script in ("fetch", "ingest", "extract"):
            self.ok(script)

    def same(self, what: str) -> tuple[int, int]:
        """Compare with a full check; returns how many pieces were checked in each."""
        counts = []
        results = []
        for keep in (True, False):
            calls = []

            def counted(real):
                def is_current(adapter, *args):
                    calls.append(1)
                    return real(adapter, *args)

                return is_current

            with (
                mock.patch.object(CodeEvidenceAdapter, "is_current", counted(CodeEvidenceAdapter.is_current)),
                mock.patch.object(DocEvidenceAdapter, "is_current", counted(DocEvidenceAdapter.is_current)),
            ):
                results.append(checked_view(self.kb, keep=keep))
            counts.append(len(calls))
        self.assertEqual(results[0], results[1], what)
        self.seen = results[1]
        return counts[0], counts[1]

    def stale(self) -> set[str]:
        return {entry["status"] for _, entries in self.seen["stale"] for entry in entries}

    def push(self, files: dict[str, str], message: str = "change") -> None:
        commit_push(self.author, files, message)

    def test_only_the_changed_file_is_checked_again(self) -> None:
        self.push({"other/readme.txt": "x"})
        few, all_of_them = self.same("a commit that touches no source")
        self.assertEqual(few, 0)
        self.assertGreater(all_of_them, 10)

        self.push({"code/alpha.py": FUNCTIONS.format("alpha").replace("b + 1", "b + 2")})
        few, all_of_them = self.same("one function changed")
        self.assertIn("changed", self.stale())
        self.assertGreater(few, 0)
        self.assertLess(few, all_of_them / 2)

        (self.notes / "lamp.md").write_text(GUIDE.format("lamp").replace("thirty", "twenty"), encoding="utf-8")
        few, all_of_them = self.same("one document changed")
        self.assertLess(few, all_of_them / 2)

        self.ok("record", "concept", "--json", '{"key":"moneyback","phrase":"money back","confidence":"heuristic"}')
        few, all_of_them = self.same("a row saved")
        self.assertLess(few, all_of_them / 2)

    def test_every_kind_of_code_change(self) -> None:
        alpha = FUNCTIONS.format("alpha")
        self.push({"code/alpha.py": "import os\n\n" + alpha})
        self.same("moved down")
        self.push({"code/beta.py": FUNCTIONS.format("beta").replace("beta_first", "beta_other")})
        self.same("moved file untouched, function renamed elsewhere")
        self.assertIn("gone", self.stale())
        git(self.author, "rm", "-q", "code/gamma.py")
        self.push({"code/alpha.py": alpha}, "file deleted, move undone")
        self.same("file deleted")
        self.push({"code/gamma.py": FUNCTIONS.format("gamma")})
        self.same("file back")
        git(self.author, "mv", "code/gamma.py", "code/delta.py")
        self.push({}, "renamed")
        self.same("file renamed")
        self.index()
        self.same("indexed again")

    def test_two_files_that_one_path_could_name(self) -> None:
        """The source folder `code` holds `alpha.py` and gets a `code/alpha.py` of its own."""
        inner = FUNCTIONS.format("inner")
        self.push({"code/code/alpha.py": inner}, "inner")
        self.assertEqual(self.nested_states("inner file added"), set())  # `alpha.py` is still the outer one
        self.index()
        self.assertEqual(self.nested_states("indexed"), set())
        self.push({"code/alpha.py": FUNCTIONS.format("alpha").replace("+ 1", "+ 2")}, "outer changes")
        self.assertEqual(self.nested_states("outer changes"), {"changed"})
        self.push({"code/code/alpha.py": inner.replace("+ 1", "+ 3")}, "inner changes")
        self.assertEqual(self.nested_states("inner changes"), {"changed"})
        self.push({"code/code/alpha.py": inner, "code/alpha.py": inner}, "both hold the same text")
        self.nested_states("same text")
        (self.author / "code/code/alpha.py").unlink()
        self.push({}, "inner file deleted, the outer one has its text")
        self.assertIn("gone", self.nested_states("inner deleted"))

    def nested_states(self, what: str) -> set[str]:
        self.same(what)
        return self.stale()

    def test_a_path_from_the_root_of_the_repository(self) -> None:
        """An old KB: the path names the outer file until the source has a file of that name."""
        for name in ("evidence", "chunk"):
            path = self.kb / "dumps" / f"{name}.sql"
            path.write_text(path.read_text(encoding="utf-8").replace('"path":"alpha.py"', '"path":"code/alpha.py"'), encoding="utf-8")
        self.same("old paths")
        self.assertEqual(self.stale(), set())
        self.push({"docs/other.md": "# Other\n"}, "unrelated")
        kept, full = self.same("unrelated")
        self.assertLess(kept, full)
        for text in (FUNCTIONS.format("alpha"), FUNCTIONS.format("inner")):
            self.push({"code/code/alpha.py": text}, "inner file")
            self.assertEqual(self.nested_states("inner file"), {"changed"})

    def test_rewritten_history_with_the_same_files(self) -> None:
        self.push({"other/readme.txt": "x"})
        self.same("before")
        git(self.author, "checkout", "-q", "--orphan", "fresh")
        git(self.author, "commit", "-qm", "everything again")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        few, all_of_them = self.same("same files, other history")
        self.assertIn("changed", self.stale())
        self.assertGreater(few, 0)
        self.assertGreater(all_of_them, 10)

    @unittest.skipIf(os.name == "nt", "links need extra rights on Windows")
    def test_a_file_replaced_by_a_link(self) -> None:
        (self.author / "code" / "alpha.py").unlink()
        (self.author / "code" / "alpha.py").symlink_to("beta.py")
        self.push({}, "link")
        self.same("file became a link")
        self.assertNotEqual(self.stale(), set())

    @unittest.skipIf(os.name == "nt", "links need extra rights on Windows")
    def test_the_same_commit_read_from_another_folder(self) -> None:
        self.push({"v1/pay.py": FUNCTIONS.format("pay"), "v2/pay.py": FUNCTIONS.format("pay").replace("b + 1", "b * 2")})
        git(self.user, "pull", "-q")
        live = self.tmp / "live"
        live.symlink_to(self.user / "v1")
        self.ok("add_source", "live", str(live), "--kind", "code", "--branch", "main")
        self.index()
        self.same("v1")
        live.unlink()
        live.symlink_to(self.user / "v2")
        self.same("v2")
        self.assertIn("changed", self.stale())

    @unittest.skipIf(os.name == "nt", "links need extra rights on Windows")
    def test_the_same_file_in_another_folder_with_another_past(self) -> None:
        pay = FUNCTIONS.format("pay")
        nested = "class Old:\n" + "".join(f"    {line}\n" if line else "\n" for line in pay.splitlines())
        self.push({"v1/pay.py": pay, "v2/pay.py": nested})
        git(self.user, "pull", "-q")
        live = self.tmp / "live"
        live.symlink_to(self.user / "v1")
        self.ok("add_source", "live", str(live), "--kind", "code", "--branch", "main")
        self.index()
        self.push({"v2/pay.py": pay})
        self.same("both folders hold the same file now")
        self.assertEqual(self.stale(), set())
        live.unlink()
        live.symlink_to(self.user / "v2")
        self.same("but the recorded commit had another one there")
        self.assertIn("changed", self.stale())

    def test_a_document_with_a_recorded_revision(self) -> None:
        revisions = self.notes / ".revisions.json"
        revisions.write_text('{"door.md": "7"}', encoding="utf-8")
        self.index()
        self.same("indexed with a revision")
        self.assertIn('"revision":"7"', str(self.seen["full"]))
        revisions.write_text('{"door.md": "8"}', encoding="utf-8")
        self.same("same text, new revision")
        self.assertIn('"revision":"8"', str(self.seen["full"]))

    def test_every_kind_of_document_change(self) -> None:
        lamp = self.notes / "lamp.md"
        lamp.write_text("# lamp rule\n\nNew first paragraph.\n\n" + GUIDE.format("lamp").split("\n\n", 1)[1], encoding="utf-8")
        self.same("paragraph moved")
        (self.notes / ".revisions.json").write_text('{"door.md": "7"}', encoding="utf-8")
        self.same("revision list appeared")
        (self.notes / ".revisions.json").write_text('{"door.md": "8"}', encoding="utf-8")
        self.same("revision changed")
        (self.notes / "door.md").unlink()
        self.same("document deleted")
        self.assertIn("gone", self.stale())
        (self.notes / ".revisions.json").unlink()
        shutil.copy(lamp, self.notes / "door.md")
        self.same("other text under the old name")

    def test_changed_rows(self) -> None:
        evidence = self.kb / "dumps" / "evidence.sql"
        lines = evidence.read_text(encoding="utf-8").splitlines(keepends=True)
        code = [line for line in lines if '"path":"alpha.py"' in line]
        self.assertGreater(len(code), 1)
        sha = json.loads(code[0].split("'")[-2])["sha256"]
        evidence.write_text("".join(lines).replace(sha, "0" * 64), encoding="utf-8")
        self.same("evidence with another hash")
        self.assertIn("changed", self.stale())
        evidence.write_text("".join(line for line in lines if line != code[0]), encoding="utf-8")
        self.same("evidence removed")
        evidence.write_text("".join(lines), encoding="utf-8")
        self.same("evidence back")
        source = self.kb / "dumps" / "source.sql"
        source.write_text(source.read_text(encoding="utf-8").replace("'main'", "'HEAD'"), encoding="utf-8")
        few, all_of_them = self.same("source registered with another branch name")
        self.assertGreater(few, 0)

    def test_findings_of_another_program_or_a_shared_folder_do_not_count(self) -> None:
        self.push({"other/readme.txt": "x"})
        with mock.patch("kagkit.adapters.cache.view_cache.program_id", return_value="another version"):
            few, all_of_them = self.same("another version")
        self.assertEqual(few, all_of_them)
        if hasattr(os, "getuid"):
            self.same("own version again")
            self.push({"other/readme.txt": "y"})
            (self.machine / "views").chmod(0o770)
            few, all_of_them = self.same("others can write there")
            self.assertEqual(few, all_of_them)


if __name__ == "__main__":
    unittest.main()
