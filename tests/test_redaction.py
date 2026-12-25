"""No sensitive value enters the dumps through any write path, and none is printed back."""

from __future__ import annotations

import contextlib
import io
import json
import json
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from kagkit.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec, passages_here, plant_rows  # noqa: E402
from kagkit.adapters.store.unit import LivingChange  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.application.ingest_uc import chunk_rows  # noqa: E402
from kagkit.application.migrate_uc import MigrationStatus, apply_pending_migrations  # noqa: E402
from kagkit.application.sync_uc import sync_kb  # noqa: E402
from kagkit.domain.model import DEFAULT_FORMAT, Rows  # noqa: E402
from kagkit.domain.redaction import MASK, RefusedContent, Refusal, find_values, mask_tree, mask_values  # noqa: E402
from scripts import connect as connect_cli  # noqa: E402
from scripts import extract as extract_cli  # noqa: E402
from scripts import migrate as migrate_cli  # noqa: E402
from scripts import refresh as refresh_cli  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from tests import sourced  # noqa: E402

# Built at run time so this file holds nothing a scanner would flag.
VALUE = "Zq7" + "mtR4vKp2"
KEY = "pass" + "word"
ASSIGN = f'{KEY} = "{VALUE}"'


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        cwd=cwd, check=True, capture_output=True,
    )


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return in_program.start(script, list(args), cwd=ROOT)


class TestPatterns(unittest.TestCase):
    def test_values_are_found(self) -> None:
        token = "AKIA" + "QWERTYUIOP123456"
        cases = [
            ASSIGN,
            f"db_{KEY}: {VALUE}",
            f"  client_{'sec' + 'ret'}: '{VALUE}'",
            f"spring.datasource.{KEY}={VALUE}",
            f"export API_{'TOK' + 'EN'}={VALUE}",
            f'{{"api_key": "{VALUE}"}}',
            f"postgres://app:{VALUE}@db.local/orders",
            f"redis://:{VALUE}@cache:6379",
            "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
            token,
            "gl" + "pat-" + "a1B2c3D4e5F6g7H8i9J0",
            "gh" + "p_" + "A" * 36,
        ]
        for text in cases:
            with self.subTest(case=cases.index(text)):
                self.assertTrue(find_values(text))
                self.assertNotIn(VALUE, mask_values(text))

    def test_placeholders_dummies_and_locations_pass(self) -> None:
        cases = [
            f"{KEY}: ${{ORDER_DB_PASSWORD}}",
            f'{KEY} = "changeme"',
            f"{KEY}: <your-{KEY}>",
            f"{KEY}: ORDER_DB_PASSWORD",
            f"{KEY}: kv/order/live/db",
            f"{KEY}: op://vault/orders/db",
            f"{KEY}_path: /prod/order/db",
            "secretName: order-db",
            "https:" + "//user:${PASS}@host/x",
            "max_tokens = 4096",
            '{"var": "ORDER_DB_PASSWORD", "store": "vault", "path": "kv/order/live/db", '
            '"env": "live", "owner": "order-team"}',
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(find_values(text), [])
        self.assertEqual(find_values("token = response_token", code=True), [])


class TestWritePaths(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "src"
        self.src.mkdir()
        self.kb = self.base / "kb"

    def _dumps(self) -> str:
        """What the SQL files say, and the passages with the texts that this computer has beside them."""
        said = "".join(p.read_text(encoding="utf-8") for p in (self.kb / "dumps").glob("*.sql"))
        return said + (passages_here(self.kb) if (self.kb / "kb.toml").is_file() else "")

    def _init(self, kind: str) -> None:
        _git(self.src, "init", "-q")
        _git(self.src, "add", "-A")
        _git(self.src, "commit", "-qm", "fixture")
        pack = "packs/code-repo"
        for args in (
            ("init.py", "--pack", pack, "--kb", str(self.kb)),
            ("add_source.py", "s1", str(self.src), "--kind", kind, "--kb", str(self.kb)),
            ("fetch.py", "--kb", str(self.kb)),
        ):
            done = _run(*args)
            self.assertEqual(done.returncode, 0, done.stderr)

    def _assert_refused(self, done: subprocess.CompletedProcess[str], where: str) -> None:
        self.assertIn(where, done.stdout + done.stderr)
        self.assertNotIn(VALUE, done.stdout + done.stderr)
        self.assertNotIn(VALUE, self._dumps())

    def test_doc_ingest_refuses_only_the_offending_chunk(self) -> None:
        (self.src / "a.md").write_text(f"# Ok\n\nfine text\n\n# Bad\n\n{ASSIGN}\n", encoding="utf-8")
        self._init("doc")
        done = _run("ingest.py", "--kb", str(self.kb))
        self.assertEqual(done.returncode, 1, done.stderr)
        self._assert_refused(done, "refused s1:a.md:7")
        self.assertIn("refused s1:a.md:7", done.stdout)
        self.assertIn("fine text", self._dumps())

    def test_code_ingest_and_extract(self) -> None:
        (self.src / "m.py").write_text(
            f"def ok():\n    return 1\n\n\ndef bad():\n    {ASSIGN}\n    return ok()\n", encoding="utf-8"
        )
        self._init("code")
        done = _run("ingest.py", "--kb", str(self.kb))
        self._assert_refused(done, "m.py:6")
        self.assertEqual(done.returncode, 1)
        done = _run("extract.py", "--kb", str(self.kb))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(VALUE, self._dumps())
        for script in ("query.py", "answer.py"):
            done = _run(script, "bad ok", "--kb", str(self.kb))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertNotIn(VALUE, done.stdout + done.stderr)

    def test_web_snapshot_ingest(self) -> None:
        snaps = self.kb / "snapshots"
        snaps.mkdir(parents=True)
        (snaps / "page.txt").write_text(f"fine text\n\n{ASSIGN}\n", encoding="utf-8")
        rows = Rows.empty()
        rows.upsert(
            "source",
            {"name": "w1", "kind": "web", "location": "https://example.org/r",
             "main_branch": None, "settings_json": "{}"},
        )
        pack = SimpleNamespace(
            evidence_kinds={}, adapter_of=str, chunkers=[SimpleNamespace(source_kind="web")]
        )
        out, res = chunk_rows(
            LocalFS(ROOT), pack, {"none": object()}, {}, rows, kb_dir=str(self.kb)
        )
        self.assertEqual([c["text"] for c in out.table("chunk")], ["fine text"])
        self.assertEqual([r.where for r in res.refused], ["snapshots/page.txt:3"])

    def test_record_refuses_value_and_accepts_location(self) -> None:
        (self.src / "a.md").write_text("# Ok\n\nfine\n", encoding="utf-8")
        self._init("doc")

        def record(summary: str) -> subprocess.CompletedProcess[str]:
            row = {
                "id": "db", "type": "module", "label": "db", "summary": summary,
                "attrs_json": '{"path": "a.md"}', "origin": "agent", "confidence": "heuristic",
            }
            return _run("record.py", "node", "--json", json.dumps(row), *sourced.a_line(self.kb), "--kb", str(self.kb))

        done = record(ASSIGN)
        self.assertEqual(done.returncode, 1, done.stderr)
        self._assert_refused(done, "item=node:db")  # a cited row is named by its cited line
        done = record("ORDER_DB_PASSWORD is kept in vault at kv/order/live/db, owner order-team")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_location_only_entry_is_stored_and_shown_unmasked(self) -> None:
        attrs = {
            "var": "ORDER_DB_PASSWORD", "store": "vault", "path": "kv/order/live/db",
            KEY: "kv/order/live/db", "env": "live", "owner": "order-team",
        }
        rows = Rows.empty()
        rows.upsert(
            "node",
            {"id": "where", "type": "module", "label": "order db", "summary": "",
             "attrs_json": json.dumps(attrs), "origin": "agent", "confidence": "heuristic"},
        )
        self.assertEqual(WikiCodec().write(str(self.kb / "dumps"), rows), ())
        self.assertIn("kv/order/live/db", self._dumps())
        self.assertEqual(mask_tree(attrs), attrs)

    def test_resync_rechunking(self) -> None:
        (self.src / "a.md").write_text("# Ok\n\nfine\n", encoding="utf-8")
        self._init("doc")
        self.assertEqual(_run("ingest.py", "--kb", str(self.kb)).returncode, 0)
        (self.src / "a.md").write_text(f"# Ok\n\nfine\n\n# New\n\n{ASSIGN}\n", encoding="utf-8")
        _git(self.src, "commit", "-qam", "change")
        done = _run("ingest.py", "--kb", str(self.kb))
        self._assert_refused(done, "refused s1:a.md:7")
        self.assertEqual(done.returncode, 1)

    def test_each_cli_prints_the_place_on_stdout_and_exits_1(self) -> None:
        (self.src / "m.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
        self._init("code")
        entry = Refusal("node", "node:x", "s1", "m.py:5", "assignment")
        real = LivingChange.keep

        def keep(unit, *why):
            real(unit, *why)
            return (entry,)

        def run(main, *args: str) -> None:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*args, "--kb", str(self.kb)]), 1)
            self.assertIn("refused s1:m.py:5", out.getvalue())

        status = MigrationStatus(ok=False, applied=[], errors=[], refused=(entry,))
        with mock.patch.object(migrate_cli, "apply_pending_migrations", return_value=status):
            run(migrate_cli.main)
        with mock.patch.object(connect_cli, "sync_remote_unit", side_effect=RefusedContent(entry)):
            run(connect_cli.main, "jira", "sync", "https://example.atlassian.net/browse/ABC-1", "--source", "s1")
        with mock.patch.object(LivingChange, "keep", keep):
            run(extract_cli.main)
            run(refresh_cli.main)
            (self.src / "m.py").write_text("def ok():\n    return 2\n", encoding="utf-8")
            _git(self.src, "commit", "-qam", "change")
            ctx = load_kb_context(str(self.kb))
            result = sync_kb(
                ctx.fs, ctx.codec, ctx.store, ctx.clock, ctx.pack, make_vcs_by_kind(),
                make_evidence_adapters(ctx.kb_dir), kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir),
                mode="always", latest_sources=frozenset({"s1"}),
            )
        self.assertEqual((result.exit_code, result.ok), (1, False))
        self.assertIn(entry, result.refused)

    def test_unit_import_keeps_accepted_items(self) -> None:
        export = self.base / "export"
        for name, body in (("good", "fine text"), ("bad", ASSIGN)):
            (export / name).mkdir(parents=True)
            (export / name / "doc.md").write_text(f"# {name}\n\n{body}\n", encoding="utf-8")
        units = self.base / "units"
        units.mkdir()
        for args in (
            ("init.py", "--pack", "packs/ui-design", "--kb", str(self.kb)),
            ("add_source.py", "s1", str(units), "--kind", "design", "--kb", str(self.kb)),
        ):
            self.assertEqual(_run(*args).returncode, 0)
        done = _run("design_unit.py", "import-dir", str(export), "--source", "s1", "--kb", str(self.kb))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("imported=1 refused=1", done.stdout)
        self.assertIn("refused s1:bad:", done.stdout)
        self.assertNotIn(VALUE, done.stdout + done.stderr)

    def test_migration_and_check_of_stored_values(self) -> None:
        codec = WikiCodec()
        dump = self.kb / "dumps"
        rows = Rows.empty()
        node = {
            "id": "n1", "type": "module", "label": "db", "summary": "",
            "attrs_json": '{"mode": "a"}', "origin": "agent", "confidence": "heuristic",
        }
        rows.upsert("node", node)
        codec = codec.that_takes(str(dump), rows)
        self.assertEqual(codec.write(str(dump), rows), ())
        step = SimpleNamespace(
            op="map_values",
            params={"type": "module", "field": "mode", "mapping": {"a": f"{KEY}={VALUE}"}},
        )
        pack = SimpleNamespace(
            name="p", parts=(), migrations=[SimpleNamespace(version="1", slug="m", sha256="x", steps=[step])]
        )
        rows.upsert("node", dict(node, id="n2", attrs_json='{"mode": "b"}'))
        codec.write(str(dump), rows)
        step.params["mapping"]["b"] = "c"
        before = self._dumps()
        status = apply_pending_migrations(codec, SystemClock(), str(dump), pack)
        self.assertEqual((status.ok, status.applied, self._dumps()), (False, [], before))
        self.assertEqual([r.table for r in status.refused], ["node"])
        self.assertNotIn(VALUE, status.refused[0].format() + self._dumps())

        step.params["mapping"]["a"] = "d"
        status = apply_pending_migrations(codec, SystemClock(), str(dump), pack)
        self.assertEqual((status.ok, status.applied, status.refused), (True, ["1_m"], ()))
        migrated = codec.read(str(dump))
        self.assertEqual(
            [n["attrs_json"] for n in migrated.table("node")], ['{"mode":"d"}', '{"mode":"c"}']
        )
        rows = migrated

        # A value that is already stored stays on disk, is reported by place, never printed.
        rows.upsert("node", dict(node, summary=ASSIGN))
        plant_rows(str(dump), rows)
        (self.kb / "kb.toml").write_text(
            f'pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "{DEFAULT_FORMAT}"\ncache = "sqlite-cache"\n',
            encoding="utf-8",
        )
        done = _run("check.py", "--kb", str(self.kb))
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAIL C14_stored_values dumps/node.sql:1", done.stdout)
        self.assertNotIn(VALUE, done.stdout + done.stderr)
        self.assertEqual(codec.write(str(dump), rows), ())
        self.assertIn(MASK, mask_values(ASSIGN))


if __name__ == "__main__":
    unittest.main()
