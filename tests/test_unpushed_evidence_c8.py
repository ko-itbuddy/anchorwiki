"""Check published, local-only and missing Git citation anchors."""

import json

from gungye_wiki.adapters.vcs.git_facts import command_scope
from gungye_wiki.application.check_uc import _Looked, _look_at
from gungye_wiki.application.cut_files import StoredPieces
from gungye_wiki.application.sources import COMMIT_MISSING, LOCAL_ONLY, local_only_citations
from gungye_wiki.domain.model import Drift, DriftStatus, Rows, Source
from gungye_wiki.domain.personal_data import Settings
from scripts._wiring import make_vcs_by_kind
from tests.test_fresh_read import GitKBCase, git
from unittest.mock import Mock


class UnpushedEvidenceTest(GitKBCase):
    def test_local_commit_becomes_reachable_after_push(self) -> None:
        vcs = make_vcs_by_kind(offline=True)["code"]
        src = Source("app", "code", str(self.user / "code"), "main", "{}")
        pushed = git(self.user, "rev-parse", "HEAD")
        git(self.user, "commit", "--allow-empty", "-qm", "local work")
        local = git(self.user, "rev-parse", "HEAD")
        evidence = self.citation(local)
        with command_scope():
            self.assertEqual(vcs.cited_commit_state(src, pushed), "reachable")
            self.assertEqual(vcs.cited_commit_state(src, local), "local_only")
            self.assertIn(LOCAL_ONLY, local_only_citations([evidence], {src.name: src}, vcs)[0])
            strict = Source(src.name, src.kind, src.location, src.main_branch, '{"require_pushed_evidence":true}')
            with self.assertRaisesRegex(ValueError, LOCAL_ONLY):
                local_only_citations([evidence], {strict.name: strict}, vcs, enforce=True)
        git(self.user, "push", "-q", "origin", "HEAD:main")
        with command_scope():
            self.assertEqual(vcs.cited_commit_state(src, local), "reachable")

    def test_c8_distinguishes_local_commit_from_missing_commit(self) -> None:
        vcs = make_vcs_by_kind(offline=True)["code"]
        src = Source("app", "code", str(self.user / "code"), "main", "{}")
        git(self.user, "commit", "--allow-empty", "-qm", "local work")
        local = git(self.user, "rev-parse", "HEAD")
        adapter = Mock()
        adapter.is_current.return_value = Drift(DriftStatus.SAME)
        adapter.is_servable.return_value = True
        with command_scope():
            found = _Looked()
            for sha in (local, "a" * 40):
                _look_at(self.citation(sha), found, "code", adapter, src, StoredPieces(Rows.empty(), Settings(), ()), "node", None, vcs)
        self.assertEqual(len(found.publication), 1)
        self.assertIn(LOCAL_ONLY, found.publication[0])
        self.assertEqual(len(found.unservable), 1)
        self.assertIn(COMMIT_MISSING, found.unservable[0])

    @staticmethod
    def citation(sha: str) -> dict[str, str | int]:
        return {"source": "app", "row_key": "node:func:apply_refund", "seq": 1,
                "locator_json": '{"path":"app.py","start":1,"end":2}', "anchor_json": json.dumps({"commit": sha})}
