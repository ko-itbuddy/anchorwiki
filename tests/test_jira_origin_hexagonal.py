"""Tests for Jira connector, mandatory origin_url & templates, and FM Hexagonal architecture."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from gungye_wiki.adapters.cache.image_cache import DesignImageCache  # noqa: E402
from gungye_wiki.adapters.connectors.jira import JiraConnector  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.answer_schema import validate_ai_response_markdown  # noqa: E402
from gungye_wiki.domain.design_unit import (  # noqa: E402
    DesignUnitSpec,
    parse_unit_markdown,
    render_unit_markdown,
    resolve_and_validate_origin_url,
)
from gungye_wiki.domain.jira_md import jira_adf_to_markdown, parse_jira_url  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402


def _make_png(width: int, height: int) -> bytes:
    ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + len(ihdr).to_bytes(4, "big") + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def _run_script(script: str, args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return in_program.start(script, args, env, cwd=ROOT)


class TestJiraOriginHexagonal(unittest.TestCase):
    def test_jira_tickets_pack_lints_cleanly(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "jira-tickets"))
        self.assertEqual(lint_pack(pack), [])

    def test_origin_url_enforcement_figma_confluence_jira(self) -> None:
        # Figma without node-id rejected
        with self.assertRaisesRegex(ValueError, "node-id="):
            resolve_and_validate_origin_url("figma", "https://www.figma.com/design/Key1/App")
        # Figma canonical derivation when file_key + node_id supplied
        self.assertIn(
            "node-id=12-34",
            resolve_and_validate_origin_url("figma", "", file_key="Key1", node_id="12:34"),
        )
        # Confluence missing URL rejected
        with self.assertRaisesRegex(ValueError, "origin_url"):
            resolve_and_validate_origin_url("confluence", "")
        # Jira non-browse or mismatched key rejected
        with self.assertRaisesRegex(ValueError, "/browse/"):
            resolve_and_validate_origin_url("jira", "https://jira.example.com/issues/PROJ-1")
        with self.assertRaisesRegex(ValueError, "PROJ-9"):
            resolve_and_validate_origin_url("jira", "https://jira.example.com/browse/PROJ-1", ticket_key="PROJ-9")
        # Embedded creds rejected
        with self.assertRaisesRegex(ValueError, "credentials"):
            creds_url = "https://" + "u:p" + "@docs.example.com/pages/1"
            resolve_and_validate_origin_url("confluence", creds_url)

        # render_unit_markdown blocks Confluence/Jira without origin_url
        with self.assertRaises(ValueError):
            render_unit_markdown(
                DesignUnitSpec(unit_id="c1", title="T", unit_kind="page", connector="confluence", page_id="100")
            )

    def test_jira_connector_adf_origin_url_and_evidence_e2e(self) -> None:
        parsed = parse_jira_url("https://jira.example.com/browse/PROJ-101?focusedCommentId=5")
        self.assertEqual(parsed["ticket_key"], "PROJ-101")
        self.assertEqual(parsed["origin_url"], "https://jira.example.com/browse/PROJ-101")
        with self.assertRaises(ValueError):
            parse_jira_url("PROJ-101")

        adf = {
            "type": "doc",
            "version": 1,
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "환불 사유 선택을 필수로 한다."}]},
                {
                    "type": "bulletList",
                    "content": [
                        {
                            "type": "listItem",
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [
                                        {"type": "text", "text": "설계서: "},
                                        {
                                            "type": "text",
                                            "text": "문서",
                                            "marks": [{"type": "link", "attrs": {"href": "https://docs.example.com/pages/1"}}],
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                },
            ],
        }
        md = jira_adf_to_markdown(adf)
        self.assertIn("환불 사유 선택을 필수로 한다.", md)
        self.assertIn("[문서](https://docs.example.com/pages/1)", md)

        def fake_json(url: str, headers: dict[str, str]) -> dict:
            if "fields=updated" in url:
                return {"fields": {"updated": "2026-12-21T10:00:00Z"}}
            return {
                "fields": {
                    "summary": "환불 확인 모달 정책",
                    "description": adf,
                    "status": {"name": "In Review"},
                    "labels": ["환불", "결제"],
                    "components": [{"name": "checkout"}],
                    "issuelinks": [{"outwardIssue": {"key": "PROJ-102"}}],
                    "updated": "2026-12-21T10:00:00Z",
                    "attachment": [{"filename": "modal.png", "content": "https://jira.example.com/att/modal.png"}],
                }
            }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb = root / "kb"
            src = root / "jira-src"
            cache = DesignImageCache(root / "cache")
            src.mkdir()
            env = {"GUNGYE_WIKI_CACHE_DIR": str(root / "cache")}

            conn = JiraConnector(
                base_url="https://jira.example.com",
                token="fake-for-test",
                email="dev@example.invalid",
                http_get_json=fake_json,
                http_get_bytes=lambda u, h: _make_png(640, 480),
                image_cache=cache,
            )
            tgt = conn.parse_target("PROJ-101")
            self.assertEqual(conn.current_revision(tgt), "2026-12-21T10:00:00Z")
            spec = conn.sync_unit(tgt, source_name="jira-src", source_dir=str(src))
            self.assertEqual(spec.origin_url, "https://jira.example.com/browse/PROJ-101")
            self.assertEqual(spec.ticket_key, "PROJ-101")
            self.assertEqual(spec.ticket_status, "In Review")
            self.assertIn("## 배경 및 목적", spec.body)
            self.assertIn("https://jira.example.com/browse/PROJ-101", spec.body)
            self.assertIn("PROJ-102", spec.body)
            self.assertTrue(cache.resolve(spec.cached_image_rel).is_file())
            self.assertEqual(list(src.rglob("*.png")), [])

            # End-to-end KB ingest/extract/build/answer verifies origin link appears in provenance table!
            self.assertEqual(_run_script("init.py", ["--pack", "packs/jira-tickets", "--kb", str(kb)], env).returncode, 0)
            self.assertEqual(_run_script("add_source.py", ["jira-src", str(src), "--kind", "design", "--kb", str(kb)], env).returncode, 0)
            self.assertEqual(_run_script("fetch.py", ["--kb", str(kb)], env).returncode, 0)
            self.assertEqual(_run_script("ingest.py", ["--kb", str(kb)], env).returncode, 0)
            self.assertEqual(_run_script("extract.py", ["--kb", str(kb)], env).returncode, 0)
            self.assertEqual(_run_script("build.py", ["--kb", str(kb)], env).returncode, 0)

            ans = _run_script("answer.py", ["--kb", str(kb), "PROJ-101"], env)
            self.assertEqual(ans.returncode, 0, ans.stderr)
            self.assertIn("jira:PROJ-101", ans.stdout)
            self.assertIn("https://jira.example.com/browse/PROJ-101", ans.stdout)
            ok, errs = validate_ai_response_markdown(ans.stdout)
            self.assertTrue(ok, errs)

            # Response citing jira: without an http(s) origin_url fails validator!
            bad_ok, bad_errs = validate_ai_response_markdown("[confirmed] jira:PROJ-101 @v1 링크 누락")
            self.assertFalse(bad_ok)
            self.assertTrue(any("origin_url" in e for e in bad_errs))

            # Verify .unit.md round-trips origin_url & ticket fields
            reparsed = parse_unit_markdown((src / f"{spec.unit_id}.unit.md").read_text(encoding="utf-8"))
            self.assertEqual(reparsed.origin_url, "https://jira.example.com/browse/PROJ-101")
            self.assertEqual(reparsed.ticket_key, "PROJ-101")

    def test_carbon_round1_regression_guards(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.adapters.projection._frontmatter import toml_escape_multiline
        from gungye_wiki.adapters.reader.cli_reader import HaikuCliReaderAdapter
        from gungye_wiki.application.sync_uc import needs_fetch
        from gungye_wiki.domain.confluence_md import parse_confluence_url
        from gungye_wiki.domain.design_unit import sanitize_unit_slug
        from datetime import datetime, timezone

        # Korean unit IDs do not crash or collide
        self.assertNotEqual(sanitize_unit_slug("결제-1"), sanitize_unit_slug("환불-1"))
        self.assertTrue(sanitize_unit_slug("결제화면").startswith("u-"))

        # Backslashes escaped in TOML multiline strings
        escaped = toml_escape_multiline(r"path C:\Users\demo and \d+")
        import tomllib
        parsed = tomllib.loads(f"s = {escaped}")
        self.assertEqual(parsed["s"], r"path C:\Users\demo and \d+" + "\n")

        # Text-only design pin passes validate_ai_response_markdown + custom badge
        ok, errs = validate_ai_response_markdown(
            "[확인필요] jira:PROJ-1 @v2 (img:none, sha:abcdef123456) https://jira.example.com/browse/PROJ-1",
            unverified_badge="확인필요",
        )
        self.assertTrue(ok, errs)

        # Bare figma:/confluence:/jira: cache_policy avoids empty ".unit.md"
        ad = DesignEvidenceAdapter()
        from gungye_wiki.domain.model import Source
        src = Source(name="ui", kind="design", location=".")
        cp1 = ad.cache_policy(src, ad.parse("figma:Fk1/12:34"))
        cp2 = ad.cache_policy(src, ad.parse("confluence:1001"))
        self.assertNotEqual(cp1.key, cp2.key)
        self.assertNotIn(":.unit.md", cp1.key)

        # Confluence space URL parses cleanly
        sp = parse_confluence_url("https://docs.example.com/wiki/spaces/ENG")
        self.assertEqual(sp["space_key"], "ENG")
        self.assertEqual(sp["page_id"], "")

        # sync_kb needs_fetch returns False when zero sources even if mode="always"
        self.assertFalse(needs_fetch([], {}, datetime.now(timezone.utc), "always", 1800))

        # Non-vision CLI reader rejects image_bytes cleanly
        with self.assertRaises(ValueError):
            HaikuCliReaderAdapter().read_document("t", "b", image_bytes=b"\x89PNG")

        # Gemini BeforeTool guard blocks run_shell_command and emits Gemini JSON schema
        g_cp = subprocess.run(
            [sys.executable, str(ROOT / "agent-src" / "hooks" / "guard.py"), "--agent", "gemini"],
            input=json.dumps({"tool_name": "run_shell_command", "tool_input": {"command": "cat .env"}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(g_cp.returncode, 0)
        g_out = json.loads(g_cp.stdout)
        self.assertEqual(g_out["decision"], "deny")
        self.assertIn("reason", g_out)

    def test_carbon_round2_and_p2_guards(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.application.project_uc import project_agents
        from gungye_wiki.domain.answer_schema import (
            AnswerPacket,
            CitedFact,
            EvidencePin,
            extract_origin_url,
            extract_version_and_locator,
            render_answer_markdown,
        )
        from gungye_wiki.domain.model import DriftStatus, Source
        from gungye_wiki.adapters.yaml_text import read_kag_yaml

        # 1) P0: Path traversal ('..') rejected in DesignImageCache.resolve and render_unit_markdown
        with tempfile.TemporaryDirectory() as tmp:
            cache = DesignImageCache(Path(tmp) / "cache")
            with self.assertRaises(ValueError):
                cache.resolve("../../etc/passwd")
            with self.assertRaises(ValueError):
                cache.resolve("/etc/passwd")
            with self.assertRaises(ValueError):
                cache.resolve("src/../../escape.png")
            with self.assertRaises(ValueError):
                render_unit_markdown(
                    DesignUnitSpec(
                        unit_id="u1",
                        title="T",
                        unit_kind="screen",
                        cached_image_rel="../escape.png",
                    )
                )
            with self.assertRaises(ValueError):
                render_unit_markdown(
                    DesignUnitSpec(
                        unit_id="u1",
                        title="T",
                        unit_kind="screen",
                        extra_images=("ok/a.png", "../../bad.png"),
                    )
                )

        # 2) P1: DesignEvidenceAdapter parse -> anchor -> is_current == SAME + origin_url in AnswerPacket
        ad = DesignEvidenceAdapter()
        src_ui = Source(
            name="ui",
            kind="design",
            location=str(ROOT / "packs" / "ui-design" / "examples"),
        )
        loc_ui = ad.parse("figma:DemoFile123/10:1")
        anc_ui = ad.anchor(src_ui, loc_ui)
        self.assertIn("https://www.figma.com/", str(anc_ui.data.get("origin_url") or ""))
        self.assertEqual(ad.is_current(src_ui, loc_ui, anc_ui).status, DriftStatus.SAME)
        loc_s, ver_s = extract_version_and_locator("design", loc_ui.data, anc_ui.data)
        orig_u = extract_origin_url("design", loc_ui.data, anc_ui.data)
        self.assertTrue(orig_u.startswith("https://"))
        pkt = AnswerPacket(
            question="결제",
            kb="ui",
            synced_at="2026-12-21T00:00:00Z",
            store_fingerprint="fp123456",
            sync_mode="manual",
            sync_fetched=(),
            facts=(
                CitedFact(
                    id="ui.checkout",
                    node_type="screen",
                    label="결제",
                    summary="결제 화면",
                    confidence="confirmed",
                    evidence=(
                        EvidencePin(
                            source="ui",
                            kind="design",
                            locator=loc_s,
                            version=ver_s,
                            origin_url=orig_u,
                        ),
                    ),
                ),
            ),
            edges=(),
        )
        ok, errs = validate_ai_response_markdown(render_answer_markdown(pkt))
        self.assertTrue(ok, errs)

        # 3) P2: Single-pass YAML scalar unescaping (\\ followed by \" stays literal backslash + quote)
        parsed = read_kag_yaml(r'msg: "a\\\"b\nc\td"' + "\n", "kag.yaml")
        self.assertEqual(parsed["msg"], 'a\\"b\nc\td')

        # 4) P2: project_agents(check_only=True) detects orphaned projected SKILL.md
        class _FakeProj:
            agent = "fake"

            def render(self, agent_src: dict[str, str]) -> dict[str, str]:
                return {".claude/skills/keep/SKILL.md": "ok\n"}

            def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
                return []

        class _FakeFS:
            def load_agent_src(self) -> dict[str, str]:
                return {"skills/keep/SKILL.md": "ok\n"}

            def list_projected_skill_files(self) -> list[str]:
                return [".claude/skills/keep/SKILL.md", ".claude/skills/stale/SKILL.md"]

            def read_projected_files(self, paths: list[str]) -> dict[str, str]:
                return {p: "ok\n" for p in paths}

            def write_projected_file(self, rel_path: str, text: str) -> None:
                pass

        res = project_agents(_FakeFS(), [_FakeProj()], check_only=True)  # type: ignore[arg-type]
        self.assertFalse(res.ok)
        self.assertIn("extra: .claude/skills/stale/SKILL.md", res.diffs)

    def test_which_addresses_name_a_ticket(self) -> None:
        for url, origin in (
            ("https://jira.example.com:8443/team/browse/ab-1?x=/browse/ZZ-9#c", "https://jira.example.com:8443/team/browse/AB-1"),
            ("HTTPS://jira.example.com/BROWSE/AB-1", "https://jira.example.com/browse/AB-1"),
        ):
            self.assertEqual(parse_jira_url(url)["origin_url"], origin)
        for url in ("ftp://jira.example.com/browse/AB-1", "https:///browse/AB-1", "https://jira.example.com/x?u=/browse/AB-1", "/browse/AB-1"):
            with self.subTest(url), self.assertRaises(ValueError):
                parse_jira_url(url)


if __name__ == "__main__":
    unittest.main()
