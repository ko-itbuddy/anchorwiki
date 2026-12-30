"""Operations facts, external packs, and offline media citations."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import tests  # noqa: F401

from kagkit.adapters.evidence.media_adapter import media_evidence_adapter
from kagkit.adapters.clock import SystemClock
from kagkit.adapters.fs import LocalFS
from kagkit.adapters.pack_toml import GIT_PACK_PIN, TomlPackLoader
from kagkit.adapters.store.sqlite_store import SqliteStore
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.application.ops_branch_uc import BranchDiff, check_default_branch_drift, compare_branch_refs, measurement_problem
from kagkit.application.promote_uc import media_only_problem
from kagkit.application.query_uc import execute_query
from kagkit.domain.logical_form import PlanStep, QueryPlan
from kagkit.domain.model import Anchor, DriftStatus, Rows, Source
from kagkit.domain.ops_facts import find_connection_secret, is_unset_idea
from scripts import add_source, init, pack, promote, record
from scripts._wiring import load_kb_context, open_packs
from tests.living_codec import WikiCodec, read_rows, write_rows
from tests.test_map_kb import run

ROOT = Path(__file__).resolve().parents[1]


def git(folder: Path, *args: str) -> str:
    return subprocess.run(
        ("git", "-c", "user.name=Example", "-c", "user.email=example@example.test",
         "-c", "commit.gpgsign=false", "-C", str(folder), *args),
        check=True, capture_output=True, text=True,
    ).stdout.strip()


class OpsAndMediaTests(unittest.TestCase):
    def test_connection_credentials_are_detected_without_returning_values(self) -> None:
        for uri in (
            "postgres://alice:demo@db.example.test/shop", "mysql://alice:demo@db.example.test",
            "mongodb+srv://alice:demo@db.example.test", "redis://:demo@cache.example.test",
            "amqp://alice:demo@queue.example.test", "https://demo@www.example.test", "Server=host;Password=demo;",
            'Server=host;Password=" ;example";',
        ):
            with self.subTest(uri=uri):
                self.assertIn(find_connection_secret(uri), {"url credentials", "password field"})
        for text in ("PAYMENT_DB_URL", "https://www.example.test/items/@alice", "postgres://db.example.test", "Password=;"):
            self.assertIsNone(find_connection_secret(text))

    def test_idea_and_measurement(self) -> None:
        self.assertTrue(is_unset_idea({"type": "idea", "attrs_json": '{"status":"trying"}'}))
        self.assertFalse(is_unset_idea({"type": "idea", "attrs_json": {"status": "adopted"}}))
        fields = {"measured_on": "2026-01-01", "method": "count", "environment": "staging", "precision": "counted"}
        self.assertEqual(measurement_problem(fields), "")
        self.assertTrue(measurement_problem({**fields, "precision": "maybe"}))
        self.assertTrue(measurement_problem({**fields, "environment": " "}))
        self.assertTrue(check_default_branch_drift("master", "refs/heads/main"))
        self.assertEqual(check_default_branch_drift("origin/main", "refs/heads/main"), "")

    def test_media_links_and_promotion(self) -> None:
        adapter = media_evidence_adapter()
        src = Source("video", "media", "https://youtu.be/fictional", None, '{"title":"Demo","viewed_on":"2026-01-01"}')
        for suffix, seconds in ((" 12:30", 750), (" 1:02:03", 3723), (" t=750", 750), ("#t=750", 750)):
            place = adapter.parse(src.location + suffix)
            anchor = adapter.anchor(src, place)
            self.assertEqual(anchor.data["viewed_on"], "2026-01-01")
            self.assertEqual(adapter.format(place, anchor), f"{src.location}?t={seconds}s")
            self.assertEqual(adapter.is_current(src, place, anchor).status, DriftStatus.UNCHECKED)
        place = adapter.parse("https://drive.google.com/file/d/fictional/view")
        self.assertEqual(adapter.read(src, place, Anchor("media", {"title": "Demo", "body": "discard"})),
                         "Demo\nhttps://drive.google.com/file/d/fictional/view")
        self.assertEqual(adapter.parse("https://img.example.test/figure.png").data["url"], "https://img.example.test/figure.png")
        self.assertTrue(media_only_problem([{"kind": "media"}]))
        self.assertFalse(media_only_problem([{"kind": "media"}, {"kind": "doc"}]))

    def test_record_refuses_a_dsn_and_masks_its_value(self) -> None:
        code, out, err = run(record.main, "node", "--kb", ".", "--json", json.dumps({
            "id": "infra.db", "type": "infra_resource", "attrs_json": json.dumps({
                "kind": "database", "endpoint_env": "postgres://alice:fictional-value@db.example.test",
            }),
        }))
        self.assertEqual(code, 2)
        self.assertIn("PAYMENT_DB_URL", err)
        self.assertNotIn("fictional-value", out + err)


class PackWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.kb = self.folder / "kb"
        self.loader = TomlPackLoader()

    def _ok(self, command, *args: str) -> str:
        code, out, err = run(command, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, out + err)
        return out

    def test_install_and_upgrade_a_bare_repository_at_exact_commits(self) -> None:
        origin, work = self.folder / "bare.git", self.folder / "repo"
        git(self.folder, "init", "--bare", "--initial-branch=main", str(origin))
        self.loader.scaffold("fictional-addon", str(work))
        git(work, "init", "--initial-branch=main")
        git(work, "add", ".")
        git(work, "commit", "-m", "Publish an add-on")
        old = git(work, "rev-parse", "HEAD")
        git(work, "push", str(origin), "HEAD:refs/heads/main")
        self._ok(init.main, "--pack", "code-repo")
        self.assertIn(old, self._ok(pack.main, "install", str(origin), "--rev", old))
        installed = self.kb / "packs" / "fictional-addon"
        pin = installed / GIT_PACK_PIN
        self.assertEqual(json.loads(pin.read_text(encoding="utf-8"))["url"], str(origin))
        types = work / "types.toml"
        with types.open("a", encoding="utf-8") as stream:
            stream.write('\n[types.forecast]\nlabel_ko = "예측"\nfields = { note = "text?" }\n')
        git(work, "add", "types.toml")
        git(work, "commit", "-m", "Add forecasts")
        new = git(work, "rev-parse", "HEAD")
        git(work, "push", str(origin), "HEAD:refs/heads/main")
        self.assertEqual(json.loads(pin.read_text(encoding="utf-8"))["commit"], old)
        self.assertIn(new, self._ok(pack.main, "upgrade", "fictional-addon"))
        self.assertEqual(json.loads(pin.read_text(encoding="utf-8"))["commit"], new)
        self.assertIn("forecast", load_kb_context(str(self.kb), sources="skip").pack.node_types)

    def test_team_setup_and_additive_local_pack(self) -> None:
        self.assertIn("marketing", self._ok(init.main, "--for-team", "marketing,infra"))
        context = load_kb_context(str(self.kb), sources="skip")
        before = {part.name: part.raw_fingerprint for part in context.pack.parts}
        self.assertIn("infra_resource", context.pack.node_types)
        self.assertIn("campaign", context.pack.node_types)
        side = self.kb / "packs" / "extension"
        self.loader.scaffold("extension", str(side))
        (side / "types.toml").write_text('[types.launch_note]\nlabel_ko = "출시 노트"\n', encoding="utf-8")
        (side / "terms.toml").write_text(
            '[seed]\n"출시 노트" = { concept = "launch_note", phrase = "출시 노트" }\n', encoding="utf-8",
        )
        self._ok(pack.main, "add", str(side))
        after = load_kb_context(str(self.kb), sources="skip")
        self.assertIn("launch_note", after.pack.node_types)
        self.assertTrue(any(seed.concept == "launch_note" for seed in after.pack.term_seeds))
        self.assertEqual({part.name: part.raw_fingerprint for part in after.pack.parts if part.name in before}, before)

    def test_record_and_promotion_with_a_media_source(self) -> None:
        self._ok(init.main, "--pack", "code-repo")
        url = "https://www.youtube.com/watch?v=demo"
        self._ok(add_source.main, "clip", url, "--kind", "media",
                 "--settings", json.dumps({"title": "Demo", "viewed_on": "2026-01-01"}))
        context = load_kb_context(str(self.kb), sources="skip")
        dumps = str(context.dump_dir)
        rows = read_rows(context.codec, dumps)
        rows.upsert("node", {
            "id": "idea.notice", "type": "idea", "label": "안내 문구",
            "summary": "안내 문구를 시험한다.", "origin": "agent", "confidence": "heuristic",
            "attrs_json": json.dumps({"status": "trying"}),
        })
        self.assertEqual(write_rows(context.codec, dumps, rows), ())
        self._ok(record.main, "evidence", "--json", json.dumps({
            "row_key": "node:idea.notice", "seq": 1, "kind": "media", "source": "clip",
            "locator_json": {"url": url, "timestamp": "12:30"}, "anchor_json": {},
        }))
        with context.codec.look(dumps, "evidence") as unit:
            evidence, = unit.find("evidence", row_key="node:idea.notice")
        self.assertEqual(json.loads(evidence["locator_json"]), {"url": url, "timestamp": "750"})
        self.assertEqual(json.loads(evidence["anchor_json"])["title"], "Demo")
        code, out, err = run(promote.main, "node:idea.notice", "--kb", str(self.kb))
        self.assertNotEqual(code, 0)
        self.assertIn(media_only_problem([evidence]), out + err)

    def test_branch_comparison_reads_git_refs(self) -> None:
        git(self.folder, "init", "--initial-branch=main")
        for name in ("change.txt", "remove.txt"):
            (self.folder / name).write_text("deployed", encoding="utf-8")
        git(self.folder, "add", ".")
        git(self.folder, "commit", "-m", "Deploy")
        git(self.folder, "branch", "deployed")
        (self.folder / "remove.txt").unlink()
        for name in ("change.txt", "new.txt"):
            (self.folder / name).write_text("candidate", encoding="utf-8")
        git(self.folder, "add", "-A")
        git(self.folder, "commit", "-m", "Update")
        src = Source("code", "code", str(self.folder), "main", "{}")
        self.assertEqual(compare_branch_refs(GitVersionControl(), src, "deployed", "main"),
                         BranchDiff(("new.txt",), ("change.txt",), ("remove.txt",)))

    def test_campaign_question_and_incident_graph(self) -> None:
        vocab = open_packs(self.loader, [ROOT / "packs" / name for name in ("code-repo", "marketing")])
        rows = Rows()
        for nid, kind, label, attrs in (
            ("event", "analytics_event", "이 이벤트", {"sender_symbol": "send"}),
            ("campaign", "campaign", "새싹 온보딩", {}),
            ("send", "function", "이벤트 전송", {"path": "app.py", "symbol": "send"}),
            ("incident", "incident", "이벤트 전송 지연", {}),
            ("table", "table", "대기열 테이블", {"database": "app", "schema": "public"}),
        ):
            rows.upsert("node", dict(id=nid, type=kind, label=label, summary="", attrs_json=json.dumps(attrs),
                                     origin="agent", confidence="confirmed"))
        for src, rel, dst in (
            ("campaign", "uses_event", "event"), ("send", "emits_event", "event"),
            ("incident", "affects", "send"), ("incident", "affects", "table"),
        ):
            rows.upsert("edge", dict(src=src, rel=rel, dst=dst, origin="agent", confidence="confirmed"))
        store = SqliteStore(str(self.folder / "index.sqlite"))
        store.rebuild(rows, vocab, "test", discard=True)
        for question, text, rel, item in (
            ("이 이벤트를 쓰는 캠페인은?", "이 이벤트", "uses_event", "campaign"),
            ("대기열 테이블에 영향을 준 장애는?", "대기열 테이블", "affects", "incident"),
        ):
            plan = QueryPlan(question, (
                PlanStep("Seed", {"text": text}, "seed"),
                PlanStep("Expand", {"var": "seed", "rel": rel, "dir": "in"}, "links"),
                PlanStep("Output", {"vars": ["links"]}, "out"),
            ))
            answer = execute_query(
                fs=LocalFS(), codec=WikiCodec(), store=store, clock=SystemClock(), pack=vocab,
                evidence_adapters={}, kb_dir=str(self.kb), dump_dir=str(self.kb),
                decisions={}, check_store_fresh=False, plan=plan,
            )
            self.assertTrue(answer.ok, answer.errors)
            self.assertIn(item, [node["id"] for node in answer.bundle["links"]["items"]])
        self.assertEqual([(e["src"], e["dst"]) for e in store.edges_of(["event"], "emits_event")], [("send", "event")])
