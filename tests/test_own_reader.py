"""CLI management of `[own_reader]` in `kb.toml`, and 1b non-code pack notice."""

from __future__ import annotations

import sys
import tempfile
import tomllib
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.own_reader_list import write_own_reader  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.domain.reach import can_break  # noqa: E402
from scripts import own_reader  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402


class OwnReaderTest(unittest.TestCase):
    def _make_kb(self, root: Path, sources: list[str] = ("legacy",)) -> Path:
        kb = root / "kb"
        fs = LocalFS(ROOT)
        clock = FixedClock(datetime(2026, 12, 26, tzinfo=timezone.utc))
        codec = WikiCodec(clock=clock)
        pack_abs = (ROOT / "packs" / "code-repo").as_posix()
        pack = TomlPackLoader().load(pack_abs)
        init_kb(fs, TomlPackLoader(), codec, clock, kb_dir=str(kb), pack_rel=pack_abs, pack_abs=pack_abs)
        for name in sources:
            done = record_row(
                codec, str(kb / "dumps"), pack, faults_of, "source",
                {"name": name, "kind": "code", "location": f"../{name}", "main_branch": "main", "settings_json": "{}"},
                [],
            )
            self.assertTrue(done.ok, done.error)
        return kb

    def test_add_list_remove_preserves_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb = self._make_kb(Path(tmp), ("legacy", "other"))
            toml_path = kb / "kb.toml"
            toml_path.write_text("# top comment\n" + toml_path.read_text(encoding="utf-8"), encoding="utf-8")

            self.assertEqual(own_reader.main(["add", "legacy", "custom parser for cobol", "--kb", str(kb)]), 0)
            self.assertEqual(own_reader.main(["add", "other", "vendor reader", "--kb", str(kb)]), 0)
            data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            self.assertEqual(data["own_reader"], {"legacy": "custom parser for cobol", "other": "vendor reader"})
            self.assertTrue(toml_path.read_text(encoding="utf-8").startswith("# top comment\n"))

            self.assertEqual(own_reader.main(["remove", "legacy", "--kb", str(kb)]), 0)
            data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            self.assertEqual(data["own_reader"], {"other": "vendor reader"})

            self.assertEqual(own_reader.main(["remove", "other", "--kb", str(kb)]), 0)
            data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            self.assertNotIn("own_reader", data)
            self.assertTrue(toml_path.read_text(encoding="utf-8").startswith("# top comment\n"))

    def test_add_rejects_unregistered_source_and_comments_inside_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb = self._make_kb(Path(tmp), ("legacy",))
            self.assertEqual(own_reader.main(["add", "missing", "reason", "--kb", str(kb)]), 2)

            toml_path = kb / "kb.toml"
            toml_path.write_text(
                toml_path.read_text(encoding="utf-8") + "\n[own_reader]\n# keep this note\nlegacy = \"reader\"\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                write_own_reader(kb, {"legacy": "updated"})


class NonCodeOneBNoteTest(unittest.TestCase):
    def test_non_code_pack_change_question_emits_1b_note(self) -> None:
        import shutil

        from gungye_wiki.adapters.store.findings_store import FindingsStore
        from gungye_wiki.adapters.store.sqlite_store import SqliteStore
        from gungye_wiki.application import answer_uc
        from gungye_wiki.application.view_uc import ViewQuery
        from gungye_wiki.domain.found_rows import QueryOutcome
        from scripts._wiring import make_evidence_adapters, make_vcs_by_kind

        doc_pack = TomlPackLoader().load(str(ROOT / "packs" / "policy-docs"))
        code_pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        self.assertFalse(can_break(doc_pack, "regulation"))
        self.assertTrue(can_break(code_pack, "function"))

        with tempfile.TemporaryDirectory() as tmp:
            import subprocess

            lib_copy = Path(tmp) / "lib"
            shop_copy = Path(tmp) / "shop"
            shutil.copytree(ROOT / "examples" / "town-library", lib_copy, ignore=tests.AS_IN_GIT)
            shutil.copytree(ROOT / "examples" / "shop", shop_copy, ignore=tests.AS_IN_GIT)
            code_dir = shop_copy / "code"
            subprocess.run(["git", "init", "-b", "main"], cwd=code_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=code_dir, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=code_dir, check=True)
            subprocess.run(["git", "add", "-A"], cwd=code_dir, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=code_dir, check=True, capture_output=True)
            fs = LocalFS(ROOT)
            clock = FixedClock(datetime(2026, 12, 26, tzinfo=timezone.utc))
            codec = WikiCodec(clock=clock)

            def _ask(kb_root: Path, label: str, pack, relations):
                kb_dir = kb_root / "kb"
                real_store = SqliteStore(str(Path(tmp) / f"{label}.current.db"))

                def _fake_query(*args, **kwargs) -> ViewQuery:
                    outcome = QueryOutcome(ok=True, exit_code=0, question="바꾸면 뭐 깨져?", rendered_text="ok", result="found")
                    return ViewQuery(outcome=outcome, store=real_store, changed=[], gone=[], relations=relations, breaks=[])

                with mock.patch.object(answer_uc, "query_view", side_effect=_fake_query):
                    return answer_uc.produce_answer(
                        fs=fs,
                        codec=codec,
                        stores=lambda part: SqliteStore(str(Path(tmp) / f"{label}.{part}.db")),
                        findings=FindingsStore(str(Path(tmp) / f"{label}.findings.db")),
                        clock=clock,
                        pack=pack,
                        vcs_by_kind=make_vcs_by_kind(),
                        evidence_adapters=make_evidence_adapters(kb_dir),
                        kb_label=label,
                        kb_dir=str(kb_dir),
                        dump_dir=str(kb_dir / "dumps"),
                        question="바꾸면 뭐 깨져?",
                        sync_mode="auto_before_io",
                        latest_sources=frozenset(),
                    )

            res = _ask(lib_copy, "policy", doc_pack, [{"id": "reg.loan", "type": "regulation", "label": "Loan", "look": {}, "groups": []}])
            self.assertTrue(res.ok and res.packet is not None, res.errors)
            self.assertTrue(any("1b 영향 추적" in line for line in res.packet.about), res.packet.about)

            res_code = _ask(shop_copy, "code", code_pack, [{"id": "fn.pay", "type": "function", "label": "pay", "look": {}, "groups": []}])
            self.assertTrue(res_code.ok and res_code.packet is not None, res_code.errors)
            self.assertFalse(any("1b 영향 추적" in line for line in res_code.packet.about), res_code.packet.about)


if __name__ == "__main__":
    unittest.main()
