"""Contract tests across all 5 evidence adapters (code, doc, law, paper, web) + revisioned doc."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.check_uc import run_checks  # noqa: E402
from gungye_wiki.application.fetch_uc import STAMP_REL  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.application.refresh_uc import refresh_evidence  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source  # noqa: E402
from tests.hashes import sha_of  # noqa: E402


class FixtureRevisionedDocAdapter:
    """A `RevisionedDocPort` in memory: no live service."""

    def __init__(self, docs: dict[str, tuple[str, str]] | None = None) -> None:
        # doc_id -> (revision, markdown_text)
        self._docs: dict[str, tuple[str, str]] = dict(docs or {})
        self.revision_calls: dict[str, int] = {}
        self.fetch_calls: dict[str, int] = {}

    def set_doc(self, doc_id: str, revision: str, text: str) -> None:
        self._docs[doc_id] = (revision, text)

    def current_revision(self, src: Source, doc_id: str) -> str | None:
        self.revision_calls[doc_id] = self.revision_calls.get(doc_id, 0) + 1
        entry = self._docs.get(doc_id)
        return entry[0] if entry is not None else None

    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str:
        self.fetch_calls[doc_id] = self.fetch_calls.get(doc_id, 0) + 1
        entry = self._docs.get(doc_id)
        if entry is None:
            raise FileNotFoundError(f"revisioned doc not found: {doc_id}")
        cur_rev, text = entry
        if revision and cur_rev != revision:
            raise FileNotFoundError(f"revision mismatch for {doc_id}: requested {revision}, current {cur_rev}")
        return text


class TestEvidenceContract(unittest.TestCase):
    def test_code_adapter_same_moved_changed_gone_and_servable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()

            def git(*args: str) -> str:
                return subprocess.check_output(["git", *args], cwd=str(repo), text=True).strip()

            git("init", "-b", "main")
            git("config", "user.name", "tester")
            git("config", "user.email", "tester@example.invalid")
            (repo / "m.py").write_text("def f():\n    return 7\n", encoding="utf-8", newline="\n")
            git("add", "m.py")
            git("commit", "-m", "c1")
            c1 = git("rev-parse", "HEAD")

            ad = CodeEvidenceAdapter(GitVersionControl())
            src = Source(name="c", kind="code", location=str(repo), main_branch="main")
            loc = ad.parse("m.py:1-2")
            gye = ad.anchor(src, loc)
            self.assertIn("m.py:1@", ad.format(loc, gye))
            self.assertIn("return 7", ad.read(src, loc, gye))
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.SAME)
            self.assertTrue(ad.is_servable(src, gye))

            # Moved
            (repo / "m.py").write_text("# header\n# pad\ndef f():\n    return 7\n", encoding="utf-8", newline="\n")
            git("add", "m.py")
            git("commit", "-m", "c2")
            c2 = git("rev-parse", "HEAD")
            d_moved = ad.is_current(src, loc, gye)
            self.assertEqual(d_moved.status, DriftStatus.MOVED)
            self.assertEqual(d_moved.new_locator.data["line"], 3)

            # Changed
            (repo / "m.py").write_text("# header\n# pad\ndef f():\n    return 14\n", encoding="utf-8", newline="\n")
            git("add", "m.py")
            git("commit", "-m", "c3")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

            # Gone
            (repo / "m.py").unlink()
            git("add", "-A")
            git("commit", "-m", "c4")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.GONE)

            # Unservable after reset dropping c2
            git("reset", "--hard", c1)
            self.assertFalse(ad.is_servable(src, Anchor(kind="code", data={"commit": c2})))

    def test_code_adapter_dotted_symbol_and_same_line_in_other_functions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()

            def git(*args: str) -> str:
                return subprocess.check_output(["git", *args], cwd=str(repo), text=True).strip()

            def commit(text: str) -> None:
                (repo / "m.py").write_text(text, encoding="utf-8", newline="\n")
                git("add", "m.py")
                git("commit", "-m", "c")

            git("init", "-b", "main")
            git("config", "user.name", "tester")
            git("config", "user.email", "tester@example.invalid")
            cat = "class Cat:\n    def save(self):\n        write()\n"
            dog = "class Dog:\n    def save(self):\n        write()\n"
            commit(cat + dog)

            ad = CodeEvidenceAdapter(GitVersionControl())
            src = Source(name="c", kind="code", location=str(repo), main_branch="main")
            loc = ad.parse("m.py:6#Dog.save")
            gye = ad.anchor(src, loc)

            commit("# header\n" + cat + dog)
            moved = ad.is_current(src, loc, gye)
            self.assertEqual(moved.status, DriftStatus.MOVED, moved.detail)
            self.assertEqual(moved.new_locator.data["line"], 7)

            # Twice in the same function: which one moved cannot be told.
            commit("# header\n" + cat + dog + "        write()\n")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

            commit(cat + dog.replace("def save", "def store"))
            gone = ad.is_current(src, loc, gye)
            self.assertEqual(gone.status, DriftStatus.GONE, gone.detail)

    def test_doc_adapter_same_moved_changed_gone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "guide.md"
            p.write_text("# Guide\n\n## Alpha\nFirst block.\n\n## Beta\nSecond block.\n", encoding="utf-8")
            ad = DocEvidenceAdapter()
            src = Source(name="d", kind="doc", location=tmp)
            loc = ad.parse("guide.md#Guide > Alpha:1")
            gye = ad.anchor(src, loc)
            self.assertIn("First block", ad.read(src, loc, gye))
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.SAME)

            # Moved within its section
            p.write_text("# Guide\n\n## Alpha\nIntro.\n\nFirst block.\n", encoding="utf-8")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.MOVED)

            # The same words under another heading are a different statement
            p.write_text("# Guide\n\n## Gamma\nIntro.\n\n## Beta\nFirst block.\n", encoding="utf-8")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

            # Changed
            p.write_text("# Guide\n\n## Alpha\nModified block.\n", encoding="utf-8")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

            # Gone
            p.unlink()
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.GONE)

    def test_law_adapter_superseded_and_as_of_servable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "base.md").write_text(
                "# 도서관 규칙\neffective_from: 2020-01-01\nversion: v1\n\n## 제4조 (대출 기간)\n14일로 한다.\n",
                encoding="utf-8",
            )
            ad = LawEvidenceAdapter()
            src = Source(name="l", kind="law", location=tmp)
            loc = ad.parse("도서관 규칙 제4조")
            gye = ad.anchor(src, loc)
            self.assertIn("effective_from 2020-01-01", ad.format(loc, gye))
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.SAME)
            self.assertTrue(ad.is_servable(src, gye, as_of=None))
            self.assertTrue(ad.is_servable(src, gye, as_of=date(2024, 1, 1)))

            # Add 2025 amendment -> old becomes superseded, still servable historically,
            # but NOT servable when asked as_of today (2026-12-21).
            (d / "amend.md").write_text(
                "# 도서관 규칙 개정\neffective_from: 2025-03-01\nversion: v2\namends: 도서관 규칙\n\n## 제4조 (대출 기간)\n21일로 한다.\n",
                encoding="utf-8",
            )
            drift = ad.is_current(src, loc, gye)
            self.assertEqual(drift.status, DriftStatus.SUPERSEDED)
            self.assertEqual(drift.new_anchor.data["effective_from"], "2025-03-01")
            self.assertTrue(ad.is_servable(src, gye, as_of=None))
            self.assertFalse(ad.is_servable(src, gye, as_of=date(2026, 12, 21)))
            self.assertTrue(ad.is_servable(src, gye, as_of=date(2024, 6, 1)))

            # Changed anchored text
            (d / "base.md").write_text(
                "# 도서관 규칙\neffective_from: 2020-01-01\nversion: v1\n\n## 제4조 (대출 기간)\n10일로 한다.\n",
                encoding="utf-8",
            )
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

            # Gone
            (d / "base.md").unlink()
            (d / "amend.md").unlink()
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.GONE)

    def test_paper_adapter_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "paper_v1.txt").write_text("[[page 1]]\nIntro paragraph.\n\nMethod details.\n", encoding="utf-8")
            ad = PaperEvidenceAdapter()
            src = Source(name="p", kind="paper", location=tmp)
            loc = ad.parse("arXiv:2409.13731#p1:1")
            gye = ad.anchor(src, loc)
            self.assertIn("@v1", ad.format(loc, gye))
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.SAME)

            (d / "paper_v2.txt").write_text("[[page 1]]\nIntro revised.\n", encoding="utf-8")
            drift = ad.is_current(src, loc, gye)
            self.assertEqual(drift.status, DriftStatus.SUPERSEDED)
            self.assertEqual(drift.new_anchor.data["version"], "v2")
            self.assertTrue(ad.is_servable(src, gye))

            (d / "paper_v1.txt").write_text("[[page 1]]\nTampered.\n", encoding="utf-8")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

    def test_web_adapter_contract_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snaps = Path(tmp) / "snapshots"
            snaps.mkdir()
            snap_file = snaps / "page.txt"
            snap_file.write_text("Refund window is seven days.\n\nShipping is free over 50000.\n", encoding="utf-8")
            ad = WebEvidenceAdapter(str(snaps))
            src = Source(
                name="w",
                kind="web",
                location="https://example.org/policy",
                settings_json=json.dumps({"snapshot": "page.txt", "retrieved_at": "2026-12-21"}),
            )
            loc = ad.parse("https://example.org/policy#Refund window is seven days.")
            gye = ad.anchor(src, loc)
            self.assertIn("2026-12-21", ad.format(loc, gye))
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.SAME)
            self.assertTrue(ad.is_servable(src, gye))

            # Updated snapshot without fragment -> changed
            snap_file.write_text("Completely different text.\n", encoding="utf-8")
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.CHANGED)

            # Missing snapshot -> gone + unservable
            snap_file.unlink()
            self.assertEqual(ad.is_current(src, loc, gye).status, DriftStatus.GONE)
            self.assertFalse(ad.is_servable(src, gye))

    def test_revisioned_doc_refresh_and_secret_cache_policy(self) -> None:
        """Addendum test: revision-first refresh, block-hash diff, §8 cache, never committed."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            kb_dir = base / "kb"
            cache = SqliteSourceCache(cache_dir=base / "cache")
            fixture = FixtureRevisionedDocAdapter(
                {
                    "spec-a.md": ("10", "# Spec A\n\n## Keep\nUnchanged rule.\n\n## Change\nOld rule.\n"),
                    "spec-b.md": ("20", "# Spec B\n\n## Stable\nStable content.\n"),
                }
            )
            doc_ad = DocEvidenceAdapter(revision_port=fixture, cache=cache)
            fs = LocalFS(ROOT)
            loader = TomlPackLoader()
            codec = WikiCodec()
            clock = FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
            pack_path = ROOT / "packs" / "code-repo"

            init_kb(
                fs, loader, codec, clock,
                kb_dir=str(kb_dir), pack_rel="packs/code-repo", pack_abs=str(pack_path),
            )
            pack = loader.load(str(pack_path))
            store = SqliteStore(str(kb_dir / "kb.db"))
            dump_dir = str(kb_dir / "dumps")
            src_row = {
                "name": "wiki",
                "kind": "doc",
                "location": str(base / "remote-placeholder"),
                "main_branch": None,
                "settings_json": "{}",
            }
            record_row(codec, dump_dir, pack, faults_of, "source", src_row)
            # Write fresh fetch stamp.
            fs.mkdir(str(kb_dir / ".state"))
            fs.write_json(str(kb_dir / STAMP_REL), {"wiki": clock.now().isoformat()})

            src = Source(name="wiki", kind="doc", location=str(base / "remote-placeholder"))
            loc_keep = Locator(kind="doc", data={"doc_id": "spec-a.md", "section": "Spec A > Keep", "paragraph": 1})
            loc_chg = Locator(kind="doc", data={"doc_id": "spec-a.md", "section": "Spec A > Change", "paragraph": 1})
            loc_b = Locator(kind="doc", data={"doc_id": "spec-b.md", "section": "Spec B > Stable", "paragraph": 1})
            anc_keep = doc_ad.anchor(src, loc_keep)
            anc_chg = doc_ad.anchor(src, loc_chg)
            anc_b = doc_ad.anchor(src, loc_b)

            # Anchor carries doc_id + revision + sha256.
            self.assertEqual(anc_keep.data["doc_id"], "spec-a.md")
            self.assertEqual(anc_keep.data["revision"], "10")
            self.assertIn("sha256", anc_keep.data)

            for nid, lbl, loc, gye in (
                ("rule.keep", "Keep", loc_keep, anc_keep),
                ("rule.chg", "Change", loc_chg, anc_chg),
                ("rule.b", "Stable", loc_b, anc_b),
            ):
                record_row(
                    codec,
        dump_dir, pack, faults_of, "node",
                    {
                        "id": nid,
                        "type": "policy_rule",
                        "label": lbl,
                        "summary": lbl,
                        "attrs_json": json.dumps({"doc_id": loc.data["doc_id"], "section": loc.data["section"]}),
                        "origin": "agent",
                        "confidence": "heuristic",
                    },
                    [
                        {
                            "kind": "doc",
                            "source": "wiki",
                            "locator_json": loc.to_json(),
                            "anchor_json": gye.to_json(),
                        }
                    ],
                )
                add_review_verdict(
                    codec,
        clock, dump_dir, pack, faults_of,
                    row_key=f"node:{nid}", expected_sha256=sha_of(dump_dir, f"node:{nid}"), verdict="pass", reason="verified",
                )
                promote_row(codec, dump_dir, pack, faults_of, f"node:{nid}")

            # Reset call counters before refresh #1 (no revisions changed).
            fixture.revision_calls.clear()
            fixture.fetch_calls.clear()
            r1 = refresh_evidence(
                fs, codec, clock, pack, {"doc": doc_ad}, kb_dir=str(kb_dir), dump_dir=dump_dir
            )
            self.assertTrue(r1.ok, r1.errors)
            self.assertEqual(fixture.revision_calls, {"spec-a.md": 1, "spec-b.md": 1})
            self.assertEqual(fixture.fetch_calls, {})
            self.assertEqual(r1.skipped_docs, ["wiki:spec-a.md@10", "wiki:spec-b.md@20"])
            self.assertEqual(r1.downgraded, [])

            # Now mutate ONLY spec-a.md rev 10 -> 11 (Keep block unchanged, Change block edited).
            fixture.set_doc(
                "spec-a.md",
                "11",
                "# Spec A\n\n## Intro\nAdded intro.\n\n## Keep\nUnchanged rule.\n\n## Change\nNew updated rule.\n",
            )
            fixture.revision_calls.clear()
            fixture.fetch_calls.clear()
            r2 = refresh_evidence(
                fs, codec, clock, pack, {"doc": doc_ad}, kb_dir=str(kb_dir), dump_dir=dump_dir
            )
            self.assertTrue(r2.ok, r2.errors)
            self.assertEqual(fixture.revision_calls, {"spec-a.md": 1, "spec-b.md": 1})
            self.assertEqual(fixture.fetch_calls, {"spec-a.md": 1})
            self.assertEqual(r2.downgraded, ["node:rule.chg"])

            after = codec.read(dump_dir)
            # Only changed block dropped to heuristic; unchanged block in same doc & spec-b stay confirmed!
            self.assertEqual(after.get("node", ("rule.chg",))["confidence"], "heuristic")
            self.assertEqual(after.get("node", ("rule.keep",))["confidence"], "confirmed")
            self.assertEqual(after.get("node", ("rule.b",))["confidence"], "confirmed")
            # Keep row anchor mechanically bumped to rev 11.
            keep_ev = [e for e in after.table("evidence") if e["row_key"] == "node:rule.keep"][0]
            self.assertEqual(json.loads(keep_ev["anchor_json"])["revision"], "11")

            # Verify C9 stays green for unchanged confirmed rows even after mechanical revision bump.
            build_kb(codec, store, clock, dump_dir, pack)
            checks = {
                c.name: c
                for c in run_checks(
                    fs=fs, codec=codec, store=store, pack=pack, check_rows=faults_of,
                    kb_dir=str(kb_dir), dump_dir=dump_dir,
                    enable_review_checks=True,
                )
            }
            self.assertTrue(checks["C9_confirmed_reviewed"].ok, checks["C9_confirmed_reviewed"].detail)

            # Remote content is never written into kb/snapshots/ or dumps.
            self.assertEqual(list((kb_dir / "snapshots").iterdir()), [])

            # Remote doc with secret-like name is refused by Filter 2 (refused_name).
            fixture.set_doc("secret-doc.md", "1", "# Clean\n\nNothing here.\n")
            _, name_ok = doc_ad.fetch_revisioned_doc(src, "secret-doc.md", "1")
            self.assertFalse(name_ok)
            self.assertGreaterEqual(cache.stats()["refused_name"], 1)

            # Remote doc with normal name containing a secret is refused by Filter 3 (refused_secret).
            secret_token = "AKIA" + "9999888877776666"
            fixture.set_doc("normal-doc.md", "1", f"# Leak\n\n{secret_token}\n")
            _, cache_ok = doc_ad.fetch_revisioned_doc(src, "normal-doc.md", "1")
            self.assertFalse(cache_ok)
            self.assertEqual(cache.stats()["refused_secret"], 1)


if __name__ == "__main__":
    unittest.main()
