"""Tests for YAML config, conventions, cross-git-repo auto-sync, and standardized AnswerPacket."""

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
from kagkit.domain.answer_schema import validate_ai_response_markdown  # noqa: E402
from kagkit.domain.design_unit import DesignUnitSpec  # noqa: E402
from kagkit.domain.yaml_config import (  # noqa: E402
    dump_simple_yaml,
    lint_unit_against_conventions,
    merge_kag_config,
    parse_simple_yaml,
    validate_kag_config,
)


def _run_script(script: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _git_commit(repo: Path, filename: str, content: str, msg: str) -> str:
    (repo / filename).write_text(content, encoding="utf-8", newline="\n")
    subprocess.check_call(["git", "add", filename], cwd=str(repo), stdout=subprocess.DEVNULL)
    subprocess.check_call(["git", "commit", "-m", msg], cwd=str(repo), stdout=subprocess.DEVNULL)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo), text=True).strip()


class TestYamlSyncAnswerCrossRepo(unittest.TestCase):
    def test_root_kag_yaml_parses_and_validates(self) -> None:
        raw = (ROOT / "kag.yaml").read_text(encoding="utf-8")
        parsed = parse_simple_yaml(raw)
        merged = merge_kag_config(parsed)
        self.assertEqual(validate_kag_config(merged), [])
        self.assertTrue(merged["project"]["cross_git_repo"])
        self.assertEqual(merged["models"]["gemini_reader"], "gemini-2.5-flash-lite")

        roundtrip = parse_simple_yaml(dump_simple_yaml(parsed))
        self.assertEqual(roundtrip["sync"]["mode"], parsed["sync"]["mode"])
        self.assertEqual(roundtrip["conventions"]["figma"]["max_dimension_px"], 4096)

    def test_convention_linter_for_figma_and_confluence(self) -> None:
        cfg = merge_kag_config({})
        bad_fig = DesignUnitSpec(
            unit_id="bad id with spaces",
            title="Bad",
            connector="figma",
            file_key="Fk",
            node_id="1:2",
            image_width=5000,
            image_height=900,
            body="no sections",
        )
        fig_errs = lint_unit_against_conventions(bad_fig, cfg, strict_sections=True)
        self.assertTrue(any("max_dimension_px" in e for e in fig_errs))
        self.assertTrue(any("naming_regex" in e for e in fig_errs))
        self.assertTrue(any("required section" in e for e in fig_errs))

        bad_conf = DesignUnitSpec(
            unit_id="wiki-1",
            title="Wiki",
            unit_kind="page",
            connector="confluence",
            page_id="1001",
            keywords=(),
            body="plain",
        )
        conf_errs = lint_unit_against_conventions(bad_conf, cfg, strict_sections=True)
        self.assertTrue(any("labels/keywords" in e for e in conf_errs))
        self.assertTrue(any("template section" in e for e in conf_errs))

    def test_cross_git_repo_auto_sync_and_answer_packet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth_repo = root / "auth-repo"
            order_repo = root / "order-repo"
            kb = root / "kb"
            for repo in (auth_repo, order_repo):
                repo.mkdir()
                subprocess.check_call(["git", "init", "-b", "main"], cwd=str(repo), stdout=subprocess.DEVNULL)
                subprocess.check_call(["git", "config", "user.name", "t"], cwd=str(repo))
                subprocess.check_call(["git", "config", "user.email", "t@example.invalid"], cwd=str(repo))

            c_auth = _git_commit(auth_repo, "tokens.py", "def verify_token(tok):\n    return tok.startswith('ok')\n", "init auth")
            c_order = _git_commit(order_repo, "orders.py", "def create_order(tok):\n    return verify_token(tok)\n", "init order")

            self.assertEqual(_run_script("init.py", ["--pack", "packs/code-repo", "--kb", str(kb)]).returncode, 0)
            self.assertEqual(_run_script("add_source.py", ["auth-repo", str(auth_repo), "--kind", "code", "--kb", str(kb)]).returncode, 0)
            self.assertEqual(_run_script("add_source.py", ["order-repo", str(order_repo), "--kind", "code", "--kb", str(kb)]).returncode, 0)
            self.assertEqual(_run_script("sync.py", ["once", "--kb", str(kb), "--mode", "always"]).returncode, 0)
            self.assertEqual(_run_script("ingest.py", ["--kb", str(kb)]).returncode, 0)
            self.assertEqual(_run_script("extract.py", ["--kb", str(kb)]).returncode, 0)
            self.assertEqual(_run_script("build.py", ["--kb", str(kb)]).returncode, 0)

            # Query via answer.py JSON & Markdown
            ans_json = _run_script("answer.py", ["--kb", str(kb), "--format", "json", "verify_token"])
            self.assertEqual(ans_json.returncode, 0, ans_json.stderr)
            pkt = json.loads(ans_json.stdout)
            self.assertEqual(pkt["schema_version"], 3)
            self.assertTrue(any(f["evidence"] and c_auth[:12] in f["evidence"][0]["version"] for f in pkt["facts"]))
            self.assertTrue(c_order)

            ans_md = _run_script("answer.py", ["--kb", str(kb), "--format", "markdown", "verify_token"])
            self.assertEqual(ans_md.returncode, 0, ans_md.stderr)
            self.assertIn(f"git:{c_auth[:12]}", ans_md.stdout)
            ok, errs = validate_ai_response_markdown(ans_md.stdout)
            self.assertTrue(ok, errs)

            # Invalid AI reply without badge/commit fails validation
            bad_ok, _ = validate_ai_response_markdown("그냥 환불은 7일입니다.")
            self.assertFalse(bad_ok)

            # Verify sync schedule outputs Linux systemd + herdr-core + cron
            sched = _run_script("sync.py", ["schedule", "--kb", str(kb), "--every-minutes", "10"])
            self.assertEqual(sched.returncode, 0)
            sdata = json.loads(sched.stdout)
            self.assertIn("herdr_core", sdata)
            self.assertIn("linux_systemd_user_exec", sdata)


if __name__ == "__main__":
    unittest.main()
