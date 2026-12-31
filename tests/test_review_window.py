"""Review window guards, evidence resolution, and the review gateway."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

import tests  # noqa: F401 - use isolated settings
from gungye_wiki.adapters.clock import FixedClock
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.gateway import init_kb, record_row
from gungye_wiki.application.review_window_uc import ReviewWindow
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Rows, Source
from gungye_wiki.domain.personal_data import Settings
from gungye_wiki.domain.review_window import AI_SESSION_VARS, HUMAN_ONLY, Excerpt, WindowItem, require_human, validate_verdicts
from gungye_wiki.domain.text_hash import sha256_text
from gungye_wiki.ports.protocols import EvidenceAdapter
from scripts import review_window
from tests.living_codec import WikiCodec

ROOT = Path(__file__).resolve().parents[1]
ROW_KEY = "node:fn.example"


def _verdict(item: WindowItem, value: str = "pass") -> dict[str, str]:
    return {"row_key": item.row_key, "row_sha256": item.row_sha256, "verdict": value, "reason": "원문을 확인함"}


class SessionTests(unittest.TestCase):
    def test_all_environment_markers_refuse_even_when_empty(self) -> None:
        for name in AI_SESSION_VARS:
            with self.subTest(name=name), self.assertRaisesRegex(PermissionError, "interactive terminal"):
                require_human({name: ""}, stdin_tty=True, display=True)
        for stdin_tty, display in ((False, True), (True, False)):
            with self.assertRaisesRegex(PermissionError, "interactive terminal"):
                require_human({}, stdin_tty=stdin_tty, display=display)

    def test_rejects_untrusted_approval_payloads(self) -> None:
        good = WindowItem(ROW_KEY, "digest", 1, "문장", (Excerpt("source", "근거"),), True)
        approve = _verdict(good)
        refused = [
            [approve, approve], [{**approve, "row_sha256": ""}], [{**approve, "row_key": "node:unknown"}],
            [{**approve, "reason": "  "}], [{**approve, "verdict": "unresolved"}], [{**approve, "evidence_ok": True}],
        ]
        for raw in refused:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_verdicts(raw, [good], {}, stdin_tty=True, display=True)
        with self.assertRaises(PermissionError):
            validate_verdicts([approve], [good], {"CI": ""}, stdin_tty=True, display=True)
        for pieces, flag in (((), True), ((Excerpt("source", " "),), True), (good.evidence, False)):
            missing = WindowItem(ROW_KEY, "digest", 1, "문장", pieces, flag)
            with self.assertRaisesRegex(ValueError, "현재 근거"):
                validate_verdicts([approve], [missing], {}, stdin_tty=True, display=True)
            decision, = validate_verdicts([_verdict(missing, "refuted")], [missing], {}, stdin_tty=True, display=True)
            self.assertEqual(decision.verdict, "refuted")

    def test_cli_refuses_headless_before_loading_a_kb(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts/review_window.py"), "--kb", "nonexistent"],
            env={**os.environ, "CLAUDECODE": ""}, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn(HUMAN_ONLY, proc.stderr)
        self.assertEqual(proc.stdout, "")


class Evidence:
    """A source that can change or stop answering between two calls."""

    def __init__(self) -> None:
        self.status = DriftStatus.SAME
        self.text = "다음 영업일에 처리합니다."
        self.unreadable = False

    def is_current(self, src: Source, loc: Locator, gye: Anchor) -> Drift:
        return Drift(self.status)

    def read_full(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str]:
        if self.unreadable:
            raise OSError("unreadable")
        return self.text, self.text

    def read(self, src: Source, loc: Locator, gye: Anchor) -> str:
        return self.read_full(src, loc, gye)[1]

    def text_then(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str]:
        return "다음 영업일에 처리합니다.", "2026-12-30"


class GatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.kb = Path(temporary) / "kb"
        (Path(temporary) / "code").mkdir()
        pack_path = ROOT / "packs" / "code-repo"
        fs, loader, codec = LocalFS(ROOT), TomlPackLoader(), WikiCodec()
        clock = FixedClock(datetime(2026, 12, 31, tzinfo=timezone.utc))
        init_kb(fs, loader, codec, clock, kb_dir=str(self.kb), pack_rel="packs/code-repo", pack_abs=str(pack_path))
        pack = loader.load(str(pack_path))
        dump = str(self.kb / "dumps")
        source = record_row(codec, dump, pack, faults_of, "source", {
            "name": "manual", "kind": "code", "location": "../code", "main_branch": "main", "settings_json": "{}",
        })
        self.assertTrue(source.ok, source.error)
        node = record_row(codec, dump, pack, faults_of, "node", {
            "id": "fn.example", "type": "function", "label": "예시", "summary": "다음 영업일에 처리합니다.",
            "attrs_json": '{"path":"app.py","symbol":"example"}', "origin": "agent", "confidence": "heuristic",
        }, [{
            "kind": "code", "source": "manual", "locator_json": {"path": "app.py", "line": 1},
            "anchor_json": {"commit": "abc123", "sha256": sha256_text(Evidence().text)},
        }])
        self.assertTrue(node.ok, node.error)
        self.evidence = Evidence()
        self.window = ReviewWindow(
            fs, pack, {"code": cast(EvidenceAdapter, self.evidence)}, str(self.kb), codec, dump, clock, faults_of,
            lambda rows: rows,
        )

    def item(self) -> WindowItem:
        return next(item for item in self.window.queue() if item.row_key == ROW_KEY)

    def test_headless_export_resolves_the_excerpt_without_writing(self) -> None:
        out = io.StringIO()
        with patch.dict(os.environ, {"CI": "1"}), contextlib.redirect_stdout(out), patch(
            "scripts.review_window._window", return_value=self.window,
        ), patch("scripts.review_window._launch") as launch:
            self.assertEqual(review_window.main(["--export-queue", "--kb", str(self.kb)]), 0)
        launch.assert_not_called()
        displayed = next(item for item in json.loads(out.getvalue()) if item["row_key"] == ROW_KEY)
        self.assertTrue(displayed["evidence_ok"])
        self.assertIn("다음 영업일", displayed["statement"])
        self.assertEqual(displayed["evidence"][0]["text"], self.evidence.text)
        with self.window.codec.look(self.window.dump_dir) as unit:
            self.assertEqual(unit.find("review", row_key=ROW_KEY), [])

    def test_changed_source_shows_both_sides_and_cannot_confirm_stale_citation(self) -> None:
        self.evidence.text = "당일 처리합니다."
        self.evidence.status = DriftStatus.CHANGED
        item = self.item()
        piece, = item.evidence
        self.assertTrue(piece.changed)
        self.assertEqual(piece.old_text, "다음 영업일에 처리합니다.")
        self.assertEqual(piece.current_text, self.evidence.text)
        self.assertFalse(item.has_displayable_evidence())

    def test_same_status_does_not_vouch_for_changed_text(self) -> None:
        self.evidence.text = "당일 처리합니다."
        item = self.item()
        self.assertTrue(item.evidence[0].changed)
        self.assertFalse(item.evidence_ok)

    def adapter_item(self, adapter: EvidenceAdapter, src: Source, loc: Locator, gye: Anchor) -> WindowItem:
        rows = Rows({
            "source": [src.to_row()],
            "node": [{"id": "fn.example", "type": "function", "label": "Delivery takes two days.",
                      "summary": "", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}],
            "evidence": [{"row_key": ROW_KEY, "seq": 1, "source": src.name, "kind": loc.kind,
                          "locator_json": loc.to_json(), "anchor_json": gye.to_json()}],
        })
        window = replace(self.window, adapters={loc.kind: adapter})
        item, = window._queue(rows)
        return item

    def test_web_move_with_changed_quote_blocks_pass(self) -> None:
        page = self.kb.parent / "page.md"
        page.write_text("Delivery policy. Takes two days.\n", encoding="utf-8")
        adapter = WebEvidenceAdapter()
        src = Source("manual", "web", str(page))
        loc = Locator("web", {"fragment": "Delivery policy"})
        gye = adapter.anchor(src, loc)
        self.assertTrue(self.adapter_item(adapter, src, loc, gye).has_displayable_evidence())

        page.write_text("Delivery policy. Takes one day.\n", encoding="utf-8")
        self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.MOVED)
        item = self.adapter_item(adapter, src, loc, gye)
        piece, = item.evidence
        self.assertTrue(piece.changed)
        self.assertEqual(piece.current_text, "Delivery policy. Takes one day.")
        self.assertIsNone(piece.old_text)
        self.assertFalse(item.evidence_ok)
        with self.assertRaisesRegex(ValueError, "현재 근거"):
            validate_verdicts([_verdict(item)], [item], {}, stdin_tty=True, display=True)

    def test_doc_history_only_displays_the_verified_original_quote(self) -> None:
        old = "Delivery takes two days."
        current = "Delivery takes one day."
        revisions = {"1": old, "2": current}

        def fetch(src: Source, doc_id: str, revision: str) -> str:
            if revision not in revisions:
                raise FileNotFoundError(revision)
            return f"# Delivery\n\n{revisions[revision]}\n"

        bus = Mock(current_revision=Mock(return_value="1"), fetch_doc=Mock(side_effect=fetch))
        adapter = DocEvidenceAdapter(revision_port=bus)
        src = Source("manual", "doc", str(self.kb))
        loc = Locator("doc", {"doc_id": "page.md", "section": "Delivery", "paragraph": 1})
        gye = adapter.anchor(src, loc)
        bus.current_revision.return_value = "2"
        self.assertIsNone(adapter.text_then(src, loc, gye))

        revisions["2"] = old
        self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.MOVED)
        self.assertTrue(self.adapter_item(adapter, src, loc, gye).has_displayable_evidence())
        revisions["2"] = current

        cases = (
            (old, old),
            ("Different historical text.", None),
            (f"{old}\n\n# Contact\n\nMember number M-12345678.", None),
            (None, None),
        )
        settings = Settings(patterns=(("member_no", "M-[0-9]{8}"),))
        for historical, expected in cases:
            with self.subTest(historical=historical), patch(
                "gungye_wiki.application.review_window_uc.personal_rules", return_value=settings,
            ):
                if historical is None:
                    del revisions["1"]
                else:
                    revisions["1"] = historical
                item = self.adapter_item(adapter, src, loc, gye)
                piece, = item.evidence
                self.assertTrue(piece.changed)
                self.assertEqual(piece.current_text, current)
                self.assertEqual(piece.old_text, expected)
                self.assertFalse(item.evidence_ok)

    def test_empty_unreadable_and_unresolved_excerpts_are_blocked(self) -> None:
        self.evidence.text = " \n "
        self.assertFalse(self.item().has_displayable_evidence())
        self.evidence.text = "근거"
        self.evidence.unreadable = True
        self.assertFalse(self.item().has_displayable_evidence())
        self.evidence.unreadable = False
        self.evidence.status = DriftStatus.UNCHECKED
        self.assertFalse(self.item().has_displayable_evidence())

    def test_gateway_rechecks_before_writing_and_records_a_persons_verdict(self) -> None:
        item = self.item()
        self.evidence.unreadable = True
        with self.assertRaisesRegex(ValueError, "근거가 바뀌었습니다"):
            self.window.apply([_verdict(item)], [item], {}, stdin_tty=True, display=True)
        with self.window.codec.look(self.window.dump_dir) as unit:
            self.assertEqual(unit.find("review", row_key=ROW_KEY), [])
        self.evidence.unreadable = False
        summary = self.window.apply([_verdict(item)], [item], {}, stdin_tty=True, display=True)
        self.assertEqual((summary["recorded"], summary["rejected"]), (1, 0))
        with self.window.codec.look(self.window.dump_dir) as unit:
            decision, = unit.find("review", row_key=ROW_KEY)
            self.assertEqual((decision["verdict"], decision["reviewer_checklist_version"]), ("pass", "person"))
