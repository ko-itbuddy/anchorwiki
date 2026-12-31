"""Handoff references and their lifecycle."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import tests  # noqa: E402, F401
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.context_handoff_uc import collect, inspect
from gungye_wiki.domain.context_handoff import Handoff
from gungye_wiki.domain.disclosure import Peer
from gungye_wiki.domain.model import DEFAULT_FORMAT, Rows
from gungye_wiki.domain.peer_items import PeerItem, PeerReading
from gungye_wiki.domain.removal import Deletions
from scripts import context_pack
from tests.living_codec import WikiCodec
from tests.test_which_kb import _Settings, run


def _known_revision(reading: PeerReading, name: str) -> str:
    return "a" * 40


def _item(id_: str, kind: str, label: str) -> PeerItem:
    return PeerItem(id_, kind, label, "Source text stays in the KB", "{}", "heuristic", "", False,
                    hashlib.sha256(id_.encode()).hexdigest(),
                    ({"source": "example", "anchor_json": '{"commit":"abc"}'},))


class HandoffTest(unittest.TestCase):
    def setUp(self) -> None:
        items = [_item("d", "decision", "Cart checkout"), _item("s", "spec", "Cart API"),
                 _item("c", "function", "Cart validation"), _item("q", "question", "Cart timeout")]
        self.reading = PeerReading(Peer("Shop", "shop-id"), {one.id: one for one in items})

    def test_round_trip_selection_and_budget(self) -> None:
        pack = collect("cart 결제", [self.reading], _known_revision, include=["shop-id/q"], exclude=["s"], max_bytes=450)
        self.assertEqual(Handoff.read(pack.text()), pack)
        self.assertEqual(pack.items[0].item, "q")
        self.assertNotIn("s", [ref.item for ref in pack.items])
        self.assertNotIn("Source text", pack.text())
        self.assertLessEqual(len(pack.text().encode("utf-8")), 450)
        self.assertGreater(pack.omitted, 0)
        with self.assertRaisesRegex(ValueError, "byte budget"):
            collect("cart", [self.reading], _known_revision, max_bytes=60)

    def test_upstream_drift(self) -> None:
        pack = collect("cart", [self.reading], _known_revision, max_bytes=3800)
        items = self.reading.items
        edited = replace(self.reading, items={
            "d": replace(items["d"], sha256="0" * 64),
            "s": replace(items["s"], evidence=({"source": "example", "anchor_json": '{"commit":"new"}'},)),
            "q": items["q"],
        })
        report = {one["item"]: one for one in inspect(pack, lambda _: edited, _known_revision)}
        self.assertEqual({item: row["status"] for item, row in report.items()},
                         {"d": "changed", "s": "changed", "c": "gone", "q": "same"})
        self.assertIn("revision", report["s"]["detail"])
        unavailable = replace(edited, peer=replace(edited.peer, problem="origin unreachable"))
        for one in inspect(pack, lambda _: unavailable, _known_revision):
            self.assertEqual(one["status"], "unchecked")
            self.assertNotIn("summary", one)


class ContextPackCLITest(_Settings):
    def setUp(self) -> None:
        super().setUp()
        self.kb_dir = self.top / "kb"
        self.kb_dir.mkdir()
        self.source = self.kb_dir / "original"
        self.source.mkdir()
        self.manifest = self.top / "handoff.json"
        root = Path(__file__).resolve().parents[1]
        self.rows = Rows({"node": [{
            "id": "decision.cart", "type": "decision", "label": "Cart", "summary": "Cart checkout",
            "attrs_json": "{}", "origin": "agent", "confidence": "heuristic",
        }]})
        self.opened = mock.Mock()
        self.opened.everything.return_value = self.rows
        self.opened.deletions.return_value = Deletions([])
        self.codec = mock.Mock(look=mock.Mock(side_effect=lambda _: nullcontext(self.opened)))
        ctx = SimpleNamespace(
            kb_dir=self.kb_dir, dump_dir=self.kb_dir / "dumps", fs=LocalFS(root), codec=self.codec,
            pack=TomlPackLoader().load(str(root / "packs" / "code-repo")),
            cfg=SimpleNamespace(identity=Peer("Shop", "shop-id")),
        )
        self.enterContext(mock.patch.object(context_pack, "load_kb_context", create=True, return_value=ctx))
        self.enterContext(mock.patch.object(context_pack, "_config", create=True, return_value=SimpleNamespace(
            codec=DEFAULT_FORMAT, pack=("packs/code-repo",), identity=ctx.cfg.identity,
        )))
        self.enterContext(mock.patch.object(context_pack, "files_apart", create=True,
                                           return_value=SimpleNamespace(base={}, waiting={})))
        self.enterContext(mock.patch.object(context_pack, "state_in", create=True, side_effect=lambda *_: SimpleNamespace(
            rows=self.opened.everything(), deletions=self.opened.deletions(),
        )))

    def _run(self, action: str, *args: str) -> str:
        return self.ok(context_pack, action, "--kb", str(self.kb_dir), *args)

    def _git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.source), *args], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def _export_with_source(self, revision: str, main_branch: str | None = None) -> None:
        self.rows.upsert("source", {"name": "original", "kind": "code", "location": str(self.source),
                                    "main_branch": main_branch, "settings_json": "{}"})
        self.rows.upsert("evidence", {"row_key": "node:decision.cart", "source": "original", "seq": 1, "kind": "code",
                                      "locator_json": '{"path":"cart.py","line":1}',
                                      "anchor_json": json.dumps({"commit": revision})})
        self._run("export", "cart", "--output", str(self.manifest))

    def _export_checkout(self) -> None:
        self._git("init")
        self._commit("Initial checkout")
        self._export_with_source(self._git("rev-parse", "HEAD"))

    def _commit(self, message: str) -> None:
        self._git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                  "commit", "-m", message, "--allow-empty")

    def test_live_git_drift_even_when_rows_and_anchors_are_unchanged(self) -> None:
        self._export_checkout()
        self.assertEqual(json.loads(self._run("import", str(self.manifest)))["items"][0]["status"], "same")
        before = self._git("rev-parse", "HEAD")
        self._commit("Next checkout")
        self.assertNotEqual(before, self._git("rev-parse", "HEAD"))
        self.assertEqual(json.loads(self._run("import", str(self.manifest)))["items"][0]["status"], "changed")

    def test_same_repo_tracks_origin_main_from_work(self) -> None:
        self._git("-C", str(self.kb_dir), "init", "-b", "work")
        self._commit("Initial origin revision")
        before = self._git("rev-parse", "HEAD")
        self._commit("Next origin revision")
        after = self._git("rev-parse", "HEAD")
        remote_main = "refs/remotes/origin/main"
        self._git("update-ref", remote_main, before)
        refs = self._git("show-ref")
        self._export_with_source(before, main_branch="main")
        preview = json.loads(self._run("preview", "cart"))
        imported = json.loads(self._run("import", str(self.manifest)))
        self.assertEqual(preview["items"][0]["status"], "same")
        self.assertEqual(imported["items"][0]["status"], "same")
        self.assertEqual(self._git("show-ref"), refs)

        self._git("update-ref", remote_main, after, before)
        refs = self._git("show-ref")
        imported = json.loads(self._run("import", str(self.manifest)))
        self.assertEqual(imported["items"][0]["status"], "changed")
        self.assertEqual(self._git("show-ref"), refs)
        self.assertEqual(self._git("symbolic-ref", "--short", "HEAD"), "work")

    def test_unreachable_source_is_unchecked(self) -> None:
        self._export_checkout()
        self.source.rename(self.top / "away")
        self.assertEqual(json.loads(self._run("import", str(self.manifest)))["items"][0]["status"], "unchecked")

    def test_complete_lists_drift_and_per_entry_destinations(self) -> None:
        self._run("export", "cart", "--output", str(self.manifest))
        report = json.loads(self._run("complete", str(self.manifest), "--finding", "Check cart",
                                     "--finding", "team:Test checkout", "--decision", "personal:Review later"))
        self.assertEqual(report["drift"], {"same": 1})
        self.assertEqual(report["findings"], [
            {"text": "Check cart", "destination": "personal"}, {"text": "Test checkout", "destination": "team"},
        ])
        self.assertEqual(report["decisions"], [{"text": "Review later", "destination": "personal"}])
        self.assertEqual(report["items"][0]["item"], "decision.cart")
        self.codec.change.assert_not_called()

    def test_restored_row_beside_tombstone_is_gone(self) -> None:
        self._run("export", "cart", "--output", str(self.manifest))
        _, removed = Deletions([]).delete(self.rows, ["node:decision.cart"], "2026-01-01T00:00:00Z", "Old")
        self.opened.deletions.return_value = removed
        self.assertEqual(json.loads(self._run("import", str(self.manifest)))["items"][0]["status"], "gone")
        code, _, err = run(context_pack, "preview", "cart", "--kb", str(self.kb_dir))
        self.assertEqual(code, 1)
        self.assertIn("at least one matching item", err)


class ContextPackReadOnlyTest(_Settings):
    def test_complete_leaves_the_kb_and_cache_untouched(self) -> None:
        original = self.kb("original", "shop", listed=False)
        rows = Rows({"node": [{
            "id": "decision.cart", "type": "decision", "label": "Cart", "summary": "Cart checkout",
            "attrs_json": "{}", "origin": "agent", "confidence": "heuristic",
        }]})
        WikiCodec().write(str(original / "dumps"), rows)
        kb = self.top / "clean"
        kb.mkdir()
        shutil.copy2(original / "kb.toml", kb)
        shutil.copytree(original / "dumps", kb / "dumps")
        cache = self.top / "cache" / "views"

        def files(root: Path) -> dict[str, str]:
            return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in root.rglob("*") if path.is_file()}

        manifest = self.top / "handoff.json"
        self.ok(context_pack, "export", "cart", "--kb", str(original), "--output", str(manifest))
        before = files(kb), files(cache)
        report = json.loads(self.ok(context_pack, "complete", str(manifest), "--kb", str(kb)))
        self.assertEqual(report["items"][0]["status"], "same")
        self.assertEqual((files(kb), files(cache)), before)
