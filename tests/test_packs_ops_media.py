"""Operations facts, external packs, and offline media citations."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import tests  # noqa: F401

from gungye_wiki.adapters.evidence.media_adapter import media_evidence_adapter
from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import GIT_PACK_PIN, TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.application.ops_branch_uc import BranchDiff, check_default_branch_drift, compare_branch_refs, measurement_problem
from gungye_wiki.application.promote_uc import media_only_problem
from gungye_wiki.application.query_uc import execute_query
from gungye_wiki.application.review_uc import add_review_verdict
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan
from gungye_wiki.domain.model import Anchor, DriftStatus, Rows, Source
from gungye_wiki.domain.ops_facts import CONNECTION_SECRET_MESSAGE, find_connection_secret, is_unset_idea
from scripts import add_source, init, pack, promote, record
from scripts._wiring import load_kb_context, open_packs
from tests.living_codec import WikiCodec, read_rows, write_rows
from tests.test_map_kb import run

ROOT = Path(__file__).resolve().parents[1]
PASSWORD_BOUNDARIES = (
    "password=; host=db",
    "password={} host=db",
    "postgresql://db.example.test/app?password=;",
    "postgresql://db.example.test/app?password=]",
)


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
            "host=db password=\ndemo",
            "host=db password\r\f=\v\t'demo'",
            "postgresql://db.example.test/app?%70assword=%2B&mode=test",
            "postgresql://db.example.test/app?sslmode=require;%70assword=synthetic-pw",
            "postgresql://db.example.test/app?%50wd=+",
            "postgresql://db.example.test/app?passwd=synthetic-pw",
            "dsn='postgresql://[::1]/app?mode=test;passwd=synthetic-pw'",
            "host=db password=;synthetic-pw", "host=db password=;",
            "host=db;local password=;",
            "host=db password = ';synthetic-pw'", "password\n=\n;synthetic-pw",
            r"host=db user=app password='foo\'bar'",
            r'host=db passwd="\""', r"host=db pwd='\\'",
            "Server=host;Password=;synthetic-pw;", "Server=host;Pwd={;synthetic-pw};",
            "Server=https://host;Pwd=synthetic-pw;",
            "Password=;synthetic-pw",
        ):
            with self.subTest(uri=uri):
                self.assertIn(find_connection_secret(uri), {"url credentials", "password field"})
        for text in (
            "PAYMENT_DB_URL", "https://www.example.test/items/@alice", "postgres://db.example.test",
            "Password=;", "Password=''", 'Password=""', "Password\n=\n",
            "Server=host;Password=;", "Server=host;Password=;Database=app", "Server=host;Pwd={};",
            "host=db password='' user=app", 'host=db passwd=""',
            "Pwd={};Server=host", "Server=host; Pwd={}", "host=db note Password=;",
            "postgresql://db.example.test/app?%70assword=&mode=test",
            "https://www.example.test/items#%70assword=demo",
            "[https://www.example.test/items?q=demo]; https://www.example.test/items/@alice",
            "([https://[::1]/items/(demo)?password=])",
        ):
            with self.subTest(text=text):
                self.assertIsNone(find_connection_secret(text))
        for text in (
            *PASSWORD_BOUNDARIES, "password={}", "Server=host;Pwd={}}};",
            "postgresql://db.example.test/app?password=;sslmode=require",
            "https://www.example.test/items/(demo)?password=]",
            "[https://www.example.test/items/(demo)?password=demo]",
        ):
            with self.subTest(text=text):
                self.assertEqual(find_connection_secret(text), "password field")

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
        self.assertIn(new, self._ok(pack.main, "upgrade", "fictional-addon", "--rev", new))
        saved_pin = pin.read_bytes()
        installed_types = installed / "types.toml"
        edited = installed_types.read_text(encoding="utf-8") + "\n# Local note\n"
        installed_types.write_text(edited, encoding="utf-8")
        code, out, err = run(pack.main, "upgrade", "fictional-addon", "--rev", new, "--kb", str(self.kb))
        self.assertEqual(code, 1, out + err)
        self.assertIn("the installed pack has local edits", err)
        self.assertEqual(installed_types.read_text(encoding="utf-8"), edited)
        self.assertEqual(pin.read_bytes(), saved_pin)

    def _media_source(self, kind: str = "media") -> str:
        url = "https://www.youtube.com/watch?v=demo"
        self._ok(add_source.main, "clip", url, "--kind", kind,
                 "--settings", json.dumps({"title": "Demo", "viewed_on": "2026-01-01"}))
        return url

    def test_record_refuses_multiline_and_encoded_passwords(self) -> None:
        self._ok(init.main, "--pack", "code-repo")
        url = self._media_source()
        context = load_kb_context(str(self.kb), sources="skip")
        value = "synthetic-pw"
        templates = (
            "host=db password=\n{}", "host=db password\n=\n{}",
            "postgresql://db.example.test/app?%70assword={}",
            "postgresql://db.example.test/app?mode=test&%50ASSWORD={}",
            "postgresql://db.example.test/app?%70wd={}",
            "host=db password=;{}", "Server=host;Password=;{};", "Server=host;Pwd={{;{}}};",
            "postgresql://db.example.test/app?sslmode=require;%70assword={}",
        )
        endpoints = (*(template.format(value) for template in templates), *PASSWORD_BOUNDARIES)
        for index, endpoint in enumerate(endpoints):
            with self.subTest(endpoint=endpoint):
                node_id = f"infra.db{index}"
                row = {"id": node_id, "type": "infra_resource", "label": "데이터베이스",
                       "summary": "", "origin": "agent", "confidence": "heuristic",
                       "attrs_json": {"kind": "database", "endpoint_env": endpoint}}
                code, out, err = run(record.main, "node", "--json", json.dumps(row),
                                     "--evidence", f"clip:{url}", "--kb", str(self.kb))
                self.assertFalse(value in out + err, "the password appeared in CLI output")
                self.assertNotIn(endpoint, out + err)
                with context.codec.look(str(context.dump_dir)) as unit:
                    self.assertTrue(unit.get("node", (node_id,)) is None, "the rejected node was stored")
                    self.assertFalse(bool(unit.find("evidence", row_key=f"node:{node_id}")), "evidence was stored")
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(err, f"FAIL record {CONNECTION_SECRET_MESSAGE}\n")
        for index, endpoint in enumerate((
            "Password=;", "Server=host;Password=;", "Server=host;Password=;Database=app",
            "Server=host;Pwd={};", "PAYMENT_DB_URL",
        )):
            with self.subTest(endpoint=endpoint):
                row = {"id": f"infra.allowed{index}", "type": "infra_resource", "label": "데이터베이스",
                       "summary": "", "origin": "agent", "confidence": "heuristic",
                       "attrs_json": {"kind": "database", "endpoint_env": endpoint}}
                self._ok(record.main, "node", "--json", json.dumps(row), "--evidence", f"clip:{url}")

    def test_code_repo_supports_topics_and_external_requests(self) -> None:
        self._ok(init.main, "--pack", "code-repo")
        spec = load_kb_context(str(self.kb), sources="skip").pack
        self.assertTrue({"topic", "external_system"} <= set(spec.evidence_kinds["code"].node_types))
        for src in ("module", "function", "class"):
            with self.subTest(src=src):
                self.assertTrue(spec.rels["requests"].allows(src, "external_system"))

    def test_policy_docs_records_an_idea_and_an_infra_resource_with_media(self) -> None:
        self._ok(init.main, "--pack", "policy-docs")
        url = self._media_source()
        for kind, attrs in (("idea", {"status": "trying"}), ("infra_resource", {"kind": "database"})):
            with self.subTest(kind=kind):
                row = {"id": f"{kind}.demo", "type": kind, "label": "시험 항목", "attrs_json": attrs,
                       "summary": "", "origin": "agent", "confidence": "heuristic"}
                self._ok(record.main, "node", "--json", json.dumps(row), "--evidence", f"clip:{url}")

    def test_custom_media_kind_needs_checkable_evidence_for_promotion(self) -> None:
        self._ok(init.main, "--pack", "code-repo")
        side = self.kb / "packs" / "extension"
        self.loader.scaffold("extension", str(side))
        (side / "evidence.toml").write_text(
            '[kinds.video]\nadapter = "media"\nnode_types = ["idea"]\n'
            'locator_schema = { url = "text", timestamp = "text?" }\n', encoding="utf-8",
        )
        self._ok(pack.main, "add", str(side))
        url = self._media_source("video")
        docs = self.folder / "docs"
        docs.mkdir()
        (docs / "guide.md").write_text("# 안내\n\n안내 문구를 시험한다.\n", encoding="utf-8")
        self._ok(add_source.main, "docs", str(docs), "--kind", "doc")
        row = {"id": "idea.notice", "type": "idea", "label": "안내 문구",
               "summary": "안내 문구를 시험한다.", "attrs_json": {"status": "trying"},
               "origin": "agent", "confidence": "heuristic"}
        context = load_kb_context(str(self.kb), sources="skip")
        dump_dir = str(context.dump_dir)
        key = "node:idea.notice"
        for citations in ([f"clip:{url}"], [f"clip:{url}", "docs:guide.md#안내:1"]):
            with self.subTest(citations=citations):
                args = [arg for citation in citations for arg in ("--evidence", citation)]
                self._ok(record.main, "node", "--json", json.dumps(row), *args)
                reviewed = add_review_verdict(
                    context.codec, context.clock, dump_dir, context.pack, context.check_rows,
                    row_key=key, verdict="pass", reason="checked", by_person=True,
                )
                self.assertTrue(reviewed.ok, reviewed.error)
                code, out, err = run(promote.main, key, "--kb", str(self.kb))
                if len(citations) == 1:
                    self.assertEqual(code, 1, out + err)
                    self.assertIn("미디어 근거만으로는 확정할 수 없습니다", err)
                else:
                    self.assertEqual(code, 0, out + err)
                    with context.codec.look(dump_dir) as unit:
                        node = unit.get("node", ("idea.notice",))
                        self.assertEqual(node and node["confidence"], "confirmed")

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
        url = self._media_source()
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
