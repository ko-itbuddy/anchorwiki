"""What the test_first_search_*.py files share: a KB, and a comparison of a kept view with a full check."""

from __future__ import annotations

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

from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application import view_uc  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER  # noqa: E402
from scripts._wiring import (  # noqa: E402
    close_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_history,
    make_vcs_by_kind,
    make_view,
)
from test_fresh_read import commit_push  # noqa: E402
from test_view_reuse import _KeptCase  # noqa: E402

FUNCTIONS = "def {0}_first(a):\n    return a\n\n\ndef {0}_second(b):\n    return b + 1\n"
GUIDE = "# {0} rule\n\nThe {0} window is thirty days.\n\n## Detail\n\nAsk for the {0} slip.\n"


def checked_view(kb: Path, *, keep: bool) -> dict[str, object]:
    """Everything a search can see. Without `keep` no earlier finding is read: a full check."""
    with command_scope(), tempfile.TemporaryDirectory() as work:
        try:
            ctx = load_kb_context(str(kb))
            stores, cache, notes = make_view(ctx.cfg, ctx.kb_dir, Path(work))
            view, errors = view_uc.open_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache if keep else None,
                latest_sources=ctx.snapshotted, history=make_history(),
            )
            if view is None:
                return {"errors": errors}
            return {
                "full": [view.full.load_all().table(t) for t in TABLE_ORDER],
                "current": [view.current.load_all().table(t) for t in TABLE_ORDER],
                "stale": list(view.stale.every().items()),
                "superseded": list(view.newer.every().items()),
                "downgraded": list(view.downgraded.every()),
            }
        finally:
            close_snapshots()


class FirstSearchCase(_KeptCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build the repositories and the KB once; every test starts from a copy at the same place."""
        super().setUpClass()
        first = cls("runTest")
        cls.addClassCleanup(first.doCleanups)
        _KeptCase.setUp(first)
        commit_push(first.author, {f"code/{n}.py": FUNCTIONS.format(n) for n in ("alpha", "beta", "gamma")}, "more")
        for name in ("lamp", "door"):
            (first.notes / f"{name}.md").write_text(GUIDE.format(name), encoding="utf-8")
        first.index()
        first.same("start")
        cls.places = {k: v for k, v in vars(first).items() if isinstance(v, Path)}
        away = tempfile.TemporaryDirectory()
        cls.addClassCleanup(away.cleanup)
        cls.away = Path(away.name)
        shutil.copytree(first.tmp, cls.away / "start", symlinks=True)

    def setUp(self) -> None:
        vars(self).update(self.places)
        # Moved, not deleted: Windows does not delete the read-only files of git one by one.
        used = Path(tempfile.mkdtemp(dir=self.away))
        for entry in list(self.tmp.iterdir()):
            shutil.move(entry, used / entry.name)
        shutil.copytree(self.away / "start", self.tmp, symlinks=True, dirs_exist_ok=True)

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

    def nested_states(self, what: str) -> set[str]:
        self.same(what)
        return self.stale()
