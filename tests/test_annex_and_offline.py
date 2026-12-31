"""Tests for git-annex pointer detection, trust prompt labeling, and offline eval/check."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import _read_dump  # noqa: E402
from gungye_wiki.adapters.ddl.files import load_sql_files  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs import all_settings  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.domain import stand_in  # noqa: E402
from scripts import add_source, build, check, eval as eval_cli, fetch, ingest, init  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402


def _run(fn, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = fn(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
    )


class TestAnnexPointer(unittest.TestCase):
    def test_pure_detection_and_message(self) -> None:
        for sample in (
            ".git/annex/objects/XX/YY/SHA256E-s10--aa/SHA256E-s10--aa",
            "../../.git/annex/objects/XX/YY/SHA256E-s10--aa",
            "/annex/objects/SHA256E-s10--aa\n",
            "..\\..\\.git\\annex\\objects\\XX\\YY\\SHA256E-s10--aa",
        ):
            with self.subTest(sample=sample):
                self.assertTrue(stand_in.is_annex_pointer(sample))
        for plain in (
            "",
            "   \n",
            "ordinary text",
            ".git/annex/objects/a\nextra line",
            "docs/annex.md",
            "/annex/objects/",
            ".git/annex/objects/",
        ):
            with self.subTest(plain=plain):
                self.assertFalse(stand_in.is_annex_pointer(plain))
        self.assertIn("git annex get assets/guide.md", stand_in.annex_pointer_message("assets/guide.md"))

    def test_ingest_reports_annex_symlink_and_unlocked_pointer_without_dropping_prior_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            kb = top / "kb"
            docs = top / "docs"
            docs.mkdir()
            guide = docs / "guide.md"
            notes = docs / "notes.md"
            guide.write_text("# Guide\n\nOriginal guide content for ingestion.\n", encoding="utf-8")
            notes.write_text("# Notes\n\nOriginal notes content for ingestion.\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"), "GUNGYE_WIKI_CACHE_DIR": str(top / "cache")}):
                self.assertEqual(_run(init.main, "--pack", "packs/code-repo", "--kb", str(kb))[0], 0)
                self.assertEqual(_run(add_source.main, "docs", str(docs), "--kind", "doc", "--kb", str(kb))[0], 0)
                code, out, err = _run(ingest.main, "--kb", str(kb))
                self.assertEqual(code, 0, out + err)
                self.assertEqual(_run(build.main, "--kb", str(kb))[0], 0)

                guide.unlink()
                guide.symlink_to("../../.git/annex/objects/ab/cd/SHA256E-s10--deadbeef/SHA256E-s10--deadbeef")
                notes.write_text("/annex/objects/SHA256E-s10--beef\n", encoding="utf-8")

                code, out, err = _run(ingest.main, "--kb", str(kb))
                combined = out + err
                self.assertIn("git annex get guide.md", combined)
                self.assertIn("git annex get notes.md", combined)
                self.assertNotIn("SHA256E-s10--deadbeef", combined)

                # Confirm dumps/ and ddl/ symlink defenses stay intact.
                dump_link = kb / "dumps" / "fake.sql"
                dump_link.symlink_to(notes)
                with self.assertRaises(ValueError):
                    _read_dump(dump_link)
                dump_link.unlink()

                ddl_dir = top / "ddl"
                ddl_dir.mkdir()
                (ddl_dir / "real.sql").write_text("CREATE TABLE t (id INT);\n", encoding="utf-8")
                (ddl_dir / "link.sql").symlink_to(ddl_dir / "real.sql")
                ddl_files, ddl_gaps = load_sql_files("ddl", str(ddl_dir))
                self.assertEqual(list(ddl_files), ["real.sql"])
                self.assertEqual([g.reason for g in ddl_gaps], ["symlink"])


class TestAnnexTrustLabeling(unittest.TestCase):
    def test_metadata_keys_are_separated_from_executable_filters(self) -> None:
        settings = [
            ("filter.annex.smudge", "git-annex smudge -- %f"),
            ("filter.annex.clean", "git-annex clean -- %f"),
            ("annex.uuid", "1111-2222"),
            ("annex.version", "10"),
            ("remote.gdrive.annex-uuid", "3333-4444"),
            ("annex.ssh-options", "-o x"),
            ("user.custom", "abc"),
        ]
        text, too_much = all_settings.everything(settings, [])
        self.assertEqual(too_much, "")
        starts_hdr = "These may start a program on this computer, or lead git to another place:"
        meta_hdr = "git-annex settings that only name a repository or leave it out:"
        other_hdr = "Other settings (it is not known what each of them does):"
        self.assertIn(meta_hdr, text)
        starts_block = text.split(starts_hdr, 1)[1].split(meta_hdr, 1)[0]
        meta_block = text.split(meta_hdr, 1)[1].split(other_hdr, 1)[0]
        other_block = text.split(other_hdr, 1)[1]

        for key in ("filter.annex.smudge", "filter.annex.clean", "annex.ssh-options"):
            self.assertIn(key, starts_block)
            self.assertNotIn(key, meta_block)
        for key in ("annex.uuid", "annex.version", "remote.gdrive.annex-uuid"):
            self.assertIn(key, meta_block)
        self.assertIn("user.custom", other_block)


class TestOfflineEvalAndCheck(unittest.TestCase):
    def test_offline_eval_and_check_work_while_fetch_stays_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            kb = top / "wiki" / "kb"
            repo = top / "code"
            repo.mkdir()
            (repo / "app.py").write_text("def refund_days():\n    return 7\n", encoding="utf-8")
            _git(repo, "init", "-b", "main")
            _git(repo, "add", "app.py")
            _git(repo, "commit", "-m", "init")

            fs = LocalFS(ROOT)
            loader = TomlPackLoader()
            codec = WikiCodec()
            clock = FixedClock(datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc))
            pack_path = ROOT / "packs" / "code-repo"
            pack = loader.load(str(pack_path))

            with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"), "GUNGYE_WIKI_CACHE_DIR": str(top / "cache")}):
                init_kb(fs, loader, codec, clock, kb_dir=str(kb), pack_rel="packs/code-repo", pack_abs=str(pack_path))
                dump_dir = str(kb / "dumps")
                self.assertTrue(record_row(
                    codec, dump_dir, pack, faults_of, "source",
                    {"name": "app", "kind": "code", "location": "../../code", "main_branch": "main", "settings_json": "{}"},
                ).ok)
                self.assertTrue(record_row(
                    codec, dump_dir, pack, faults_of, "node",
                    {
                        "id": "fn.refund", "type": "function", "label": "refund_days",
                        "summary": "Refund window is 7 days",
                        "attrs_json": '{"path":"app.py","symbol":"refund_days"}',
                        "origin": "agent", "confidence": "heuristic",
                    },
                    [{
                        "kind": "code", "source": "app",
                        "locator_json": {"path": "app.py", "line": 1, "line_end": 2},
                        "anchor_json": {"commit": "aaa111", "sha256": "deadbeef" * 8},
                    }],
                ).ok)
                build_kb(codec, SqliteStore(str(kb / "kb.db")), clock, dump_dir, pack)
                (kb.parent / "eval.json").write_text(
                    json.dumps([{"question": "refund_days", "expected": ["fn.refund"]}]),
                    encoding="utf-8",
                )

                # Add unapproved git-annex keys to the source repository.
                _git(repo, "config", "annex.uuid", "1111-2222-3333")
                _git(repo, "config", "filter.annex.smudge", "git-annex smudge -- %f")

                code, out, err = _run(fetch.main, "--kb", str(kb))
                self.assertNotEqual(code, 0, out + err)

                code, out, err = _run(check.main, "--kb", str(kb))
                self.assertNotEqual(code, 0, out + err)

                for flag in ("--offline", "--no-fetch"):
                    with self.subTest(cmd="check", flag=flag):
                        code, out, err = _run(check.main, "--kb", str(kb), flag)
                        self.assertEqual(code, 0, out + err)
                        combined = out + err
                        self.assertIn("WARN", combined)
                        self.assertIn("C7_evidence_fresh", combined)
                        self.assertIn("C15_sources_indexed", combined)
                        self.assertIn("--offline", combined)

                code, _, _ = _run(check.main, "--kb", str(kb), "--offline", "--gate", "merge")
                self.assertEqual(code, 2)

                for flag in ("--offline", "--no-fetch"):
                    with self.subTest(cmd="eval", flag=flag):
                        code, out, err = _run(eval_cli.main, "--kb", str(kb), flag)
                        self.assertEqual(code, 0, out + err)
                        self.assertIn("WARN eval --offline", out + err)


if __name__ == "__main__":
    unittest.main()
