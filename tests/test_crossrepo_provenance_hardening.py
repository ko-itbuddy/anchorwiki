"""Cross-repo sync, AnswerPacket v2 provenance, connector safety, YAML, and audit."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from gungye_wiki.adapters.cache.image_cache import DesignImageCache  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.connectors._http import filter_headers_for_url, safe_get_bytes  # noqa: E402
from gungye_wiki.adapters.connectors.figma import FigmaConnector  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.findings_store import FindingsStore  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.application.answer_uc import produce_answer  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.extract_uc import extract_sources  # noqa: E402
from gungye_wiki.application.fetch_uc import fetch_sources  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.application.sync_uc import needs_fetch, plan_sync_kb, sync_kb  # noqa: E402
from gungye_wiki.domain.answer_schema import (  # noqa: E402
    AnswerPacket,
    CitedFact,
    EvidencePin,
    build_answer_packet,
    render_answer_markdown,
    validate_ai_response_against_packet,
    validate_ai_response_markdown,
)
from gungye_wiki.domain.design_unit import (  # noqa: E402
    ensure_structured_unit_body,
    resolve_and_validate_origin_url,
)
from gungye_wiki.domain.layer_rules import check_module_imports  # noqa: E402
from gungye_wiki.domain.logical_form import parse_plan  # noqa: E402
from gungye_wiki.domain.model import Locator, Source  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256, format_row_key  # noqa: E402
from gungye_wiki.adapters.yaml_text import read_kag_yaml  # noqa: E402
from gungye_wiki.domain.yaml_config import validate_kag_config  # noqa: E402
from scripts._wiring import make_code_analyzers, make_evidence_adapters, make_vcs_by_kind  # noqa: E402


def _git_init_commit(repo_dir: Path, files: dict[str, str], msg: str) -> str:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=str(repo_dir), check=True)
    for rel, content in files.items():
        p = repo_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-m", msg], cwd=str(repo_dir), check=True, capture_output=True)
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo_dir), check=True, capture_output=True, text=True
    ).stdout.strip()


class TestCrossRepoProvenanceHardening(unittest.TestCase):
    def test_fresh_clone_sync_when_stamp_missing(self) -> None:
        now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        # Must not crash with AttributeError when stamp is None
        self.assertTrue(needs_fetch(["repo"], None, now, "auto_before_io", 1800))
        self.assertFalse(needs_fetch(["repo"], None, now, "manual", 1800))

    def test_layer_rules_block_dynamic_import(self) -> None:
        viols = check_module_imports("domain", "evil.py", 'm = __import__("os")\n')
        self.assertTrue(viols)
        self.assertTrue(any("__import__" in v.imported for v in viols))

    def test_git_dotdir_and_explicit_commit_anchor(self) -> None:
        vcs = GitVersionControl()
        self.assertEqual(vcs._readings("", ".github/workflows/ci.yml")[0], ".github/workflows/ci.yml")
        self.assertEqual(vcs._readings("", "./.github/ci.yml")[0], ".github/ci.yml")
        self.assertEqual(vcs._readings("sub", "./.hidden.py")[0], "sub/.hidden.py")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "r"
            sha1 = _git_init_commit(repo, {"app.py": "def run():\n    return 1\n"}, "v1")
            (repo / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8", newline="\n")
            subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-m", "v2"], cwd=str(repo), check=True, capture_output=True)
            src = Source(name="r", kind="code", location=str(repo), main_branch="main")
            ad = CodeEvidenceAdapter(vcs)
            gye = ad.anchor(src, Locator(kind="code", data={"path": "app.py", "line": 1, "line_end": 2, "commit": sha1}))
            self.assertEqual(gye.data["commit"], sha1)

    def test_cross_repo_collisions_and_review_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "auth-repo"
            order = root / "order-repo"
            kb_dir = root / "kb"
            dump_dir = str(kb_dir / "dumps")
            _git_init_commit(auth, {"common.py": "def check(x):\n    return x > 0\n"}, "auth init")
            _git_init_commit(order, {"common.py": "def check(x):\n    return x < 10\n"}, "order init")

            fs = LocalFS(ROOT)
            codec = WikiCodec()
            clock = FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
            pack_loader = TomlPackLoader()
            pack_abs = str(ROOT / "packs" / "code-repo")
            pack = pack_loader.load(pack_abs)
            init_kb(
                fs,
                pack_loader,
                codec,
                clock,
                kb_dir=str(kb_dir),
                pack_rel="packs/code-repo",
                pack_abs=pack_abs,
            )
            self.assertTrue(
                record_row(
                    codec,
        dump_dir, pack, faults_of, "source",
                    {"name": "auth-repo", "kind": "code", "location": str(auth), "main_branch": "main", "settings_json": "{}"},
                ).ok
            )
            self.assertTrue(
                record_row(
                    codec,
        dump_dir, pack, faults_of, "source",
                    {"name": "order-repo", "kind": "code", "location": str(order), "main_branch": "main", "settings_json": "{}"},
                ).ok
            )
            vcs_map = make_vcs_by_kind()
            ads = make_evidence_adapters(kb_dir)
            self.assertTrue(fetch_sources(fs, codec, clock, vcs_map, kb_dir=str(kb_dir), dump_dir=dump_dir).ok)
            ext = extract_sources(fs, codec, clock, pack, vcs_map, ads, analyzers=make_code_analyzers(pack), kb_dir=str(kb_dir), dump_dir=dump_dir)
            self.assertTrue(ext.ok, ext.errors)

            rows = codec.read(dump_dir)
            check_nodes = [n for n in rows.table("node") if n["label"] == "check"]
            self.assertEqual(len(check_nodes), 2, check_nodes)
            self.assertEqual(len({n["id"] for n in check_nodes}), 2)

            # Promote one node to confirmed, mutate code in auth-repo, re-extract -> must downgrade!
            target = next(n for n in check_nodes if "auth-repo" in n["id"])
            target["confidence"] = "confirmed"
            rows.upsert("node", target)
            codec.write(dump_dir, rows)

            (auth / "common.py").write_text("def check(x):\n    return x > 999\n", encoding="utf-8", newline="\n")
            subprocess.run(["git", "add", "."], cwd=str(auth), check=True)
            subprocess.run(["git", "commit", "-m", "change"], cwd=str(auth), check=True, capture_output=True)
            self.assertTrue(fetch_sources(fs, codec, clock, vcs_map, kb_dir=str(kb_dir), dump_dir=dump_dir).ok)
            ext2 = extract_sources(fs, codec, clock, pack, vcs_map, ads, analyzers=make_code_analyzers(pack), kb_dir=str(kb_dir), dump_dir=dump_dir)
            self.assertTrue(ext2.ok, ext2.errors)
            after_node = codec.read(dump_dir).get("node", (target["id"],))
            self.assertEqual(after_node["confidence"], "heuristic")

            # Verify read-only plan_sync_kb works
            store = SqliteStore(str(kb_dir / "kb.db"))
            build_kb(codec, store, clock, dump_dir, pack)
            plan = plan_sync_kb(fs, codec, store, clock, pack, kb_dir=str(kb_dir), dump_dir=dump_dir)
            self.assertEqual(len(plan["sources"]), 2)

    def test_answer_packet_superseded_count_path_and_against(self) -> None:
        # 1) Count and Path results are preserved (never falsely report no results)
        pkt_count = build_answer_packet(
            question="개수",
            kb="kb",
            bundle={"c": {"kind": "counts", "items": [{"group": "module", "count": 5}]}},
            ev_by_key={},
            adapter_by_kind={},
        )
        md_count = render_answer_markdown(pkt_count)
        self.assertIn("**5**", md_count)
        self.assertNotIn("일치하는 근거를 찾지 못했습니다", md_count)

        pkt_edge = build_answer_packet(
            question="경로",
            kb="kb",
            bundle={"p": {"kind": "edges", "items": [{"src": "a", "rel": "calls", "dst": "b"}]}},
            ev_by_key={},
            adapter_by_kind={},
            edge_by_key={("a", "calls", "b"): {"confidence": "heuristic", "origin": "extract"}},
        )
        self.assertEqual(pkt_edge.edges[0]["confidence"], "heuristic")
        self.assertIn("[heuristic:미확인]", render_answer_markdown(pkt_edge))

        # 2) Strict validator rejects bare fake pins and mismatched external URLs
        self.assertFalse(validate_ai_response_markdown("[confirmed] git:abcdef1")[0])
        self.assertFalse(
            validate_ai_response_markdown("[confirmed] jira:PROJ-1 @v2 https://example.com/unrelated")[0]
        )
        self.assertFalse(
            validate_ai_response_markdown("[confirmed] jira:PROJ-1 @v2 https://jira.example.com/browse/PROJ-10")[0]
        )

        # 3) Cross-check against AnswerPacket catches fabricated confirmed node & hidden superseded rule
        pkt_sup = AnswerPacket(
            question="대출",
            kb="lib",
            synced_at="2026-12-21T00:00:00Z",
            store_fingerprint="fp1",
            sync_mode="manual",
            sync_fetched=(),
            facts=(
                CitedFact(
                    id="art.old.4",
                    node_type="article",
                    label="제4조",
                    summary="14일",
                    confidence="confirmed",
                    evidence=(
                        EvidencePin(
                            source="law",
                            kind="law",
                            locator="규칙 제4조",
                            version="effective:2020-01-01@v1",
                            drift_status="superseded",
                            superseded_by="effective:2025-03-01@v2",
                        ),
                    ),
                ),
            ),
            edges=(),
        )
        good_md = render_answer_markdown(pkt_sup)
        ok, errs = validate_ai_response_against_packet(good_md, pkt_sup.to_dict())
        self.assertTrue(ok, errs)
        bad_md = "| `[confirmed]` | `art.fake.9` (article) | `law` | `규칙 제9조` | - | `effective:2025-01-01@v1` | 없음 |"
        bad_ok, bad_errs = validate_ai_response_against_packet(bad_md, pkt_sup.to_dict())
        self.assertFalse(bad_ok)
        self.assertTrue(any("not present in AnswerPacket" in e for e in bad_errs))

        # 4) Town-library self-contained fresh-clone AnswerPacket detects superseded old regulation version
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            lib_copy = Path(tmp) / "town-library"
            shutil.copytree(ROOT / "examples" / "town-library", lib_copy, ignore=tests.AS_IN_GIT)
            lib_kb = lib_copy / "kb"
            fs = LocalFS(ROOT)
            codec = WikiCodec()
            store = SqliteStore(str(lib_kb / "kb.db"))
            pack = TomlPackLoader().load(str(ROOT / "packs" / "policy-docs"))
            ans = produce_answer(
                fs=fs,
                codec=codec,
                stores=lambda part: SqliteStore(str(Path(tmp) / f"{part}.db")),
                findings=FindingsStore(str(Path(tmp) / "findings.db")),
                clock=FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)),
                pack=pack,
                vcs_by_kind=make_vcs_by_kind(),
                evidence_adapters=make_evidence_adapters(lib_kb),
                kb_label="examples/town-library/kb",
                kb_dir=str(lib_kb),
                dump_dir=str(lib_kb / "dumps"),
                question="대출 기간",
                sync_mode="auto_before_io",
            )
            self.assertTrue(ans.ok and ans.packet is not None, ans.errors)
            all_pins = [ev for f in ans.packet.facts for ev in f.evidence]
            # Verify superseded pin or warning exists whenever both old & new regulations are retrieved
            if any("2020-01-01" in ev.version for ev in all_pins):
                self.assertTrue(
                    any(ev.drift_status == "superseded" for ev in all_pins)
                    or any("대체" in w for w in ans.packet.warnings)
                )

    def test_exact_origin_identity_canvas_reject_and_http_guards(self) -> None:
        # Jira PROJ-1 must reject /browse/PROJ-10
        with self.assertRaises(ValueError):
            resolve_and_validate_origin_url(
                "jira", "https://jira.example.com/browse/PROJ-10", ticket_key="PROJ-1"
            )
        # Figma file_key / node_id mismatch rejected
        with self.assertRaises(ValueError):
            resolve_and_validate_origin_url(
                "figma", "https://www.figma.com/design/OtherKey/App?node-id=1-2", file_key="Key1", node_id="1:2"
            )
        # Confluence page_id mismatch rejected
        with self.assertRaises(ValueError):
            resolve_and_validate_origin_url(
                "confluence", "https://docs.example.com/wiki/spaces/A/pages/999", page_id="100"
            )
        # Fenced code block heading must not fool ensure_structured_unit_body
        body = "```md\n## 요약\n```\n실제 내용"
        wrapped = ensure_structured_unit_body("figma", body, origin_url="https://www.figma.com/design/K/U?node-id=1-2")
        self.assertIn("## 구성 및 문구", wrapped)
        self.assertIn("## 상태 및 동작", wrapped)

        # FigmaConnector rejects CANVAS node before requesting images
        called_images = False

        def fake_json(url: str, headers: dict[str, str]) -> dict:
            nonlocal called_images
            if "/images/" in url:
                called_images = True
            return {"version": "1", "nodes": {"0:1": {"document": {"id": "0:1", "type": "CANVAS", "name": "Page 1"}}}}

        with tempfile.TemporaryDirectory() as tmp:
            conn = FigmaConnector(
                token="fake",
                http_get_json=fake_json,
                http_get_bytes=lambda u, h: b"",
                image_cache=DesignImageCache(Path(tmp) / "cache"),
            )
            with self.assertRaisesRegex(ValueError, "CANVAS"):
                conn.sync_unit(
                    {"file_key": "K1", "node_id": "0:1", "origin_url": "https://www.figma.com/design/K1/A?node-id=0-1"},
                    source_name="ui",
                    source_dir=tmp,
                )
            self.assertFalse(called_images)

        # Cross-origin header stripping
        stripped = filter_headers_for_url(
            {"Authorization": "Bearer secret-tok", "X-Figma-Token": "fig", "Accept": "image/png"},
            "https://cdn.other.example/img.png",
            "https://api.example.com",
        )
        self.assertNotIn("Authorization", stripped)
        self.assertNotIn("X-Figma-Token", stripped)
        self.assertEqual(stripped["Accept"], "image/png")

        # Bounded download cap
        class _FakeResp:
            length = None  # the service announced none

            def read(self, n: int = -1) -> bytes:
                return b"x" * n

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *a: object) -> None:
                pass

        with patch("gungye_wiki.adapters.connectors._http._OPENER.open", return_value=_FakeResp()):
            with self.assertRaisesRegex(ValueError, "max_bytes"):
                safe_get_bytes("https://api.example.com/a.png", {}, max_bytes=16)

    def test_yaml_hardening_and_config_explain(self) -> None:
        for text, said in (("a: 1\na: 2\n", "line 2: duplicate"), ("a: 1\n  b: 2\n", "line 2: "), ("- x\na: 1\n", "line 2: ")):
            with self.subTest(text), self.assertRaisesRegex(ValueError, said):
                read_kag_yaml(text, "kag.yaml")
        errs_bool = validate_kag_config({"sync": {"mode": "ttl", "ttl_seconds": 60, "periodic_interval_seconds": 60, "auto_refresh_on_drift": "false"}})
        self.assertTrue(any("boolean" in e for e in errs_bool), errs_bool)
        errs_map = validate_kag_config({"sync": True})
        self.assertTrue(any("mapping" in e for e in errs_map), errs_map)

        cp = in_program.start("sync", ["config", "--kb", "examples/shop/kb", "--explain"], {"GUNGYE_WIKI_READER_BACKEND": "ollama"}, cwd=ROOT)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        explained = json.loads(cp.stdout)
        self.assertEqual(explained["models.reader_backend"]["source"], "env:GUNGYE_WIKI_READER_BACKEND")
        self.assertEqual(explained["models.reader_backend"]["value"], "ollama")

    def test_security_audit_fails_exit_2_on_git_error(self) -> None:
        import scripts.security_audit as sa

        def fake_run(cwd: Path, cmd: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
            return subprocess.CompletedProcess(cmd, 128, stdout=b"", stderr=b"fatal")

        with patch.object(sa, "run_git", side_effect=fake_run):
            rc = sa.main([])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
