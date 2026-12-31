"""No sensitive value enters the dumps through any write path, and none is printed back."""

from __future__ import annotations

import contextlib
import importlib.util
import io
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
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec, passages_here, plant_rows  # noqa: E402
from gungye_wiki.adapters.store.unit import LivingChange  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.application.ingest_uc import chunk_rows  # noqa: E402
from gungye_wiki.application.migrate_uc import MigrationStatus, apply_pending_migrations  # noqa: E402
from gungye_wiki.application.sync_uc import sync_kb  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.domain.chunking import chunk_web_sections  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.redaction import MASK, RefusedContent, Refusal, cleaned, find_values, mask_tree, mask_values, refuse_rows, stored_values, without_values_at_all  # noqa: E402
from gungye_wiki.domain.removal import Deletions  # noqa: E402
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
# How a value stands in a heading, a title, a label or a comment, each with its own invented word of plain letters.
FORMS = (
    "{k}: {v}", "{k}={v}", "Takes x. {k}: {v}", "{k}: {v} (dev only)", "Takes x. {k}: {v}. Returns x.", "{k}: {v} @param x the input",
    "Login {k}: {v}, change it", "uses `{k}`: {v}", "{k}: `{v}`", "**{k}**: {v}", "**{k}:** {v}", "<!-- {k}: {v} -->",
    "Sign in {k}=`{v}`", "{k}={v}\uc785\ub2c8\ub2e4", "Sign in ({k}: {v})", "Closes the day, {k} = {v} is the one.",
)
READABLE = (
    "token: str", "{k}: bool = False", "{k}: bool", "token: str | None", "api_key: bytes, size: int", "Uses request.token.",
    "Reset {k}: sends a mail", "Sets {k} = None first", "Calls login(token=request.token) once", "{k}: required (see x)",
)


def planted(number: int) -> tuple[str, str]:
    """(the text, the value in it) of one form."""
    value = "tulipgarden" + "abcdefghijklmnopqrstuvwxyz"[number]
    return FORMS[number].format(k=KEY, v=value), value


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

    def test_a_value_in_a_comment_is_found_also_behind_code(self) -> None:
        cases = [
            f"/* {KEY} = {VALUE} */",
            f"x = 1  # {KEY} = {VALUE}",
            f"run(); // {KEY} = {VALUE}",
            f"run(); /* {KEY} = {VALUE} */",
            f"/**\n * {KEY} = {VALUE}\n */",
        ]
        for text in cases:
            with self.subTest(case=cases.index(text)):
                self.assertTrue(find_values(text, code=True))
                self.assertNotIn(VALUE, mask_values(text, code=True))
        # What opens no comment: a pattern of paths, and an address.
        for before in ('files = "src/**/*.py"', 'url = "http://host//path"'):
            self.assertEqual(find_values(f"{before}\n{KEY} = load_{KEY}\n", code=True), [])

    def test_each_form_of_a_heading_summary_or_title_is_masked(self) -> None:
        for number in range(len(FORMS)):
            said, value = planted(number)
            with self.subTest(form=number):
                self.assertNotIn(value, mask_values(said, words=True))
                self.assertNotIn(value, mask_values(f"class Till in till.py /** {said} */", words=True))
        for text in READABLE:
            with self.subTest(text=text):
                self.assertEqual(find_values(text.format(k=KEY), words=True), [])

    def test_a_comment_without_a_blank_before_it_counts_and_a_floor_division_does_not(self) -> None:
        self.assertNotIn(VALUE, mask_values(f"x=1//{KEY}={VALUE}", code=True))
        self.assertEqual(find_values("total = hits//token_count\n", code=True), [])

    def test_the_steps_grow_with_the_length_of_a_line_and_not_with_its_square(self) -> None:
        def steps(text: str) -> int:
            counted = 0

            def count(frame: object, event: str, arg: object):
                nonlocal counted
                counted += 1
                return count

            before = sys.gettrace()
            sys.settrace(count)
            try:
                find_values(text, words=True)
            finally:
                sys.settrace(before)
            return counted

        for piece in ("token=a1b2c3d4 ", "/* */ ", "password: ", "**token**: ", "# ", "x=1//"):
            with self.subTest(piece=piece):
                line = piece * ((1 << 20) // len(piece))
                self.assertLess(steps(line), 3 * steps(line[: len(line) // 2]) + 1000)

    def test_a_value_inside_a_sentence_is_found_outside_a_passage(self) -> None:
        cases = [
            f"Opens the drawer {KEY} = {VALUE}",
            f"class Till in till.py /** {KEY} = {VALUE} */",
            f"Setup {KEY} = {VALUE} > Admin access",
            f"Use {KEY}: {VALUE}",
        ]
        for text in cases:
            with self.subTest(case=cases.index(text)):
                self.assertTrue(find_values(text, words=True))
                self.assertNotIn(VALUE, mask_values(text, words=True))
        for text in (f"Reset {KEY}: sends a mail", f"Sets {KEY} = None first", "Calls login(token=request.token) once"):
            with self.subTest(text=text):
                self.assertEqual(find_values(text, words=True), [])


class TestTakenTexts(unittest.TestCase):
    """What a reader takes from an original into an item or a locator is written masked, and the row stays."""

    def test_the_row_stays_and_only_the_value_goes(self) -> None:
        said = f"Opens the drawer {KEY} = {VALUE}"
        rows = Rows.empty()
        rows.upsert("node", {
            "id": "cla.s/till.py::Till", "type": "class", "label": "Till", "summary": f"class Till in till.py /** {said} */",
            "attrs_json": json.dumps({"note": said, "path": "till.py"}), "origin": "extract", "confidence": "heuristic",
        })
        rows.upsert("evidence", {
            "row_key": "node:cla.s/till.py::Till", "seq": 1, "kind": "doc_section", "source": "s",
            "locator_json": json.dumps({"section": said, "path": "till.md", "paragraph": 1}), "anchor_json": "{}",
        })
        kept: dict = {}
        made = cleaned(rows, kept=kept)
        self.assertEqual((len(made.table("node")), len(made.table("evidence"))), (1, 1))
        self.assertNotIn(VALUE, str(made.table("node")) + str(made.table("evidence")))
        self.assertIn(VALUE, rows.table("node")[0]["summary"])  # the rows that were given are not changed
        self.assertEqual([told.kept for told in kept.values()], [True, True])
        for told in kept.values():
            self.assertIn("kept without that text", told.format())
            self.assertNotIn(VALUE, told.format())
        written, refused = refuse_rows(rows, Rows.empty())
        self.assertEqual((refused, len(written.table("node"))), ((), 1))
        self.assertNotIn(VALUE, str(written.table("node")))
        # A row that a write does not change is left as it is stored.
        left, refused = refuse_rows(rows, rows)
        self.assertEqual((refused, left.table("node")), ((), rows.table("node")))

    def test_what_nobody_took_from_an_original_is_refused_as_before(self) -> None:
        rows = Rows.empty()
        rows.upsert("node", {
            "id": "n1", "type": "module", "label": "db", "summary": f"Opens with {ASSIGN}",
            "attrs_json": "{}", "origin": "agent", "confidence": "heuristic",
        })
        written, refused = refuse_rows(rows, Rows.empty())
        self.assertEqual(([told.table for told in refused], written.table("node")), (["node"], []))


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
        said = "".join(p.read_text(encoding="utf-8") for p in (self.kb / "dumps").rglob("*.sql"))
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

    def test_comments_and_headings_reach_no_file_and_their_items_stay(self) -> None:
        said = f"{KEY} = {VALUE}"
        (self.src / "till.py").write_text(
            f'class Till:\n    """Opens the drawer {said}"""\n\n    # {said}\n    def open(self):\n        return 1\n\n\n'
            f'class Safe:\n    """Keeps money. {said}"""\n',
            encoding="utf-8",
        )
        self._init("code")
        done = _run("extract.py", "--kb", str(self.kb))
        self.assertIn("kept without that text", done.stdout)
        self.assertNotIn(VALUE, done.stdout + done.stderr + self._dumps())
        items = {row["id"]: row for row in WikiCodec().read(str(self.kb / "dumps")).table("node")}
        for name in ("cla.s1/till.py::Till", "cla.s1/till.py::Safe"):
            self.assertIn(MASK, items[name]["summary"])
        first = {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir()}
        _run("extract.py", "--kb", str(self.kb))
        self.assertEqual({p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir()}, first)  # nothing moves the second time

        # A row as an older version wrote it: check names it and the command, another write leaves it, `update` takes the value out.
        self._as_an_older_version_wrote(f"Opens the drawer {KEY} = {MASK}", f"Opens the drawer {said}")
        done = _run("check.py", "--kb", str(self.kb))
        self.assertIn("FAIL C14_stored_values", done.stdout)
        self.assertIn("source=s1 at till.py:", done.stdout)
        self.assertIn("scripts/update.py", done.stdout)
        self.assertNotIn(VALUE, done.stdout + done.stderr)
        done = _run("record.py", "concept", "--json", '{"key": "shop.till", "phrase": "a till", "confidence": "heuristic"}',
                    "--evidence", "s1:till.py:5-6", "--kb", str(self.kb))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(VALUE, self._dumps())
        done = _run("update.py", "--kb", str(self.kb))
        self.assertIn("written without it", done.stdout, done.stdout + done.stderr)
        self.assertNotIn(VALUE, done.stdout + done.stderr + self._files())  # a passage may keep it on this computer

    def _as_an_older_version_wrote(self, masked: str, said: str) -> None:
        nodes = self.kb / "dumps" / "node.sql"
        written = nodes.read_text(encoding="utf-8")
        self.assertIn(masked, written)
        nodes.write_text(written.replace(masked, said), encoding="utf-8", newline="\n")

    def test_a_row_that_goes_says_no_value_in_its_line_and_stops_no_deletion(self) -> None:
        said = f"{KEY} = {VALUE}"
        (self.src / "till.py").write_text(
            f'def take(x):\n    """Takes x. {said}"""\n    return x\n\n\ndef give(x):\n    return x\n', encoding="utf-8")
        self._init("code")
        self.assertEqual(_run("extract.py", "--kb", str(self.kb)).returncode, 0)
        self._as_an_older_version_wrote(f"Takes x. {KEY} = {MASK}", f"Takes x. {said}")
        for name in ("give", "take"):  # a row beside it first, then the one that says the value
            done = _run("delete.py", f"node:fn.s1/till.py::{name}", "--reason", "trial", "--apply", "--kb", str(self.kb))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn(VALUE, self._files())

    def _files(self) -> str:
        """What the SQL files say, which go to git."""
        return "".join(p.read_text(encoding="utf-8") for p in (self.kb / "dumps").rglob("*.sql"))

    @unittest.skipUnless(importlib.util.find_spec("sqlglot"), "needs the ddl extra (uv run --extra ddl)")
    def test_no_form_in_a_comment_of_a_table_reaches_a_file(self) -> None:
        texts = [planted(number) for number in range(len(FORMS))]
        (self.src / "V1__t.sql").write_text("".join(
            f"CREATE TABLE t{n} (id bigint PRIMARY KEY, note text);\n"
            f"COMMENT ON TABLE t{n} IS '{said}';\nCOMMENT ON COLUMN t{n}.note IS '{said}';\n"
            for n, (said, _) in enumerate(texts)), encoding="utf-8")
        _git(self.src, "init", "-q")
        _git(self.src, "add", "-A")
        _git(self.src, "commit", "-qm", "fixture")
        for args in (("init.py", "--pack", "packs/code-repo"),
                     ("add_source.py", "db", str(self.src), "--kind", "code", "--settings", '{"ddl": {"schema": "shop", "dialect": "postgres"}}')):
            done = _run(*args, "--kb", str(self.kb))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = _run("ddl.py", "--source", "db", "--kb", str(self.kb))
        files = self._files()
        self.assertEqual([value for _, value in texts if value in files], [], done.stdout[-2000:] + done.stderr[-2000:])
        self.assertGreaterEqual(files.count(MASK), 2 * len(texts), done.stdout[-2000:] + done.stderr[-2000:])

    def test_no_form_of_a_value_reaches_a_file(self) -> None:
        texts = [planted(number) for number in range(len(FORMS))]
        code = "".join(f'class C{n}:\n    """{said}"""\n\n    # {said}\n    def run(self):\n        return {n}\n\n\n'
                       for n, (said, _) in enumerate(texts))
        (self.src / "forms.py").write_text(code, encoding="utf-8")
        (self.src / "guide.md").write_text("# Guide\n\n" + "".join(f"## {said}\n\nRead part {n}.\n\n" for n, (said, _) in enumerate(texts)),
                                           encoding="utf-8")
        for n, (said, _) in enumerate(texts[:4]):
            (self.src / f"t{n}.md").write_text(f"# {said}\n\nNothing else is said here.\n", encoding="utf-8")
        self._init("code")
        self.assertEqual(_run("add_source.py", "d1", str(self.src), "--kind", "doc", "--kb", str(self.kb)).returncode, 0)
        done = _run("update.py", "--kb", str(self.kb))
        files = self._files()
        self.assertEqual([value for _, value in texts if value in files], [], done.stdout[-2000:])
        # The texts got in: a masked sign for each summary of a class, and for each heading.
        for name in ("node.sql", "chunk_locator.sql"):
            said = "".join(p.read_text(encoding="utf-8") for p in (self.kb / "dumps").rglob(name))
            self.assertGreaterEqual(said.count(MASK), len(texts), name)
        items = {row["id"] for row in WikiCodec().read(str(self.kb / "dumps")).table("node")}
        self.assertEqual([n for n in range(len(texts)) if f"cla.s1/forms.py::C{n}" not in items], [])


    def test_a_heading_that_says_a_value_keeps_its_passage_current(self) -> None:
        (self.src / "a.md").write_text(f"# Setup {KEY} = {VALUE}\n\nAsk the manager about the till.\n", encoding="utf-8")
        self._init("doc")
        done = _run("ingest.py", "--kb", str(self.kb))
        self.assertNotIn(VALUE, done.stdout + done.stderr)
        self.assertNotIn(VALUE, "".join(p.read_text(encoding="utf-8") for p in (self.kb / "dumps").rglob("*.sql")))
        done = _run("check.py", "--kb", str(self.kb))
        self.assertNotIn("FAIL C14_stored_values", done.stdout)
        done = _run("refresh.py", "--kb", str(self.kb))
        self.assertIn("downgraded=0", done.stdout, done.stdout + done.stderr)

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
        dump.mkdir(parents=True)
        (self.kb / "kb.toml").write_text(  # `plant_rows` writes the rows as they are, which this format reads
            'pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-5"\ncache = "sqlite-cache"\n',
            encoding="utf-8",
        )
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
        done = _run("check.py", "--kb", str(self.kb))
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAIL C14_stored_values dumps/node.sql:1", done.stdout)
        self.assertNotIn(VALUE, done.stdout + done.stderr)
        self.assertEqual(codec.write(str(dump), rows), ())
        self.assertIn(MASK, mask_values(ASSIGN))

    def test_security_review_regressions(self) -> None:
        # 1. Human/agent row keeps the 0.8.3 rule.
        human_rows = Rows.empty()
        human_rows.upsert("node", {
            "id": "n.human", "type": "module", "label": "auth", "summary": "Signs in with a token: Bearer.",
            "attrs_json": "{}", "origin": "agent", "confidence": "heuristic",
        })
        self.assertEqual(stored_values(human_rows), [])
        self.assertEqual(refuse_rows(human_rows, Rows.empty())[1], ())

        # 2. Plain config lines are never truncated at */ or -->.
        for line, leaked in (
            (f"{KEY} = abcd*/efgh1234", "efgh1234"),
            (f"{KEY} = ab*/efgh1234", "efgh1234"),
            (f"{KEY.upper()}=ab-->efgh1234", "efgh1234"),
        ):
            with self.subTest(line=line):
                self.assertTrue(find_values(line), line)
                self.assertNotIn(leaked, mask_values(line), line)

        # 3. An unclosed /* does not turn later code lines into comments.
        self.assertEqual(find_values("ls /*\ntoken = response_token\n", code=True), [])

        # 4. Escaped quotes inside JSON strings keep valid JSON after masking.
        raw_json = f'{{"{KEY}": "abcd\\"efgh"}}'
        masked_json = mask_values(raw_json)
        self.assertEqual(json.loads(masked_json)[KEY], MASK)

        # 5. Substring of key name is not bypassed in words mode.
        self.assertTrue(find_values(f"Connect with postgres_{KEY} = postgres", words=True))

        # 6. Doc locator parser splits on the last colon so headings with colons parse.
        loc = DocEvidenceAdapter().parse("a.md#Setup token: [masked]:1")
        self.assertEqual((loc.data["doc_id"], loc.data["section"], loc.data["paragraph"]), ("a.md", "Setup token: [masked]", 1))

        # 7. Web snapshot fragment masks values; code chunk deletion preserves code vars and masks anchor_json.
        chunks = chunk_web_sections("w1", "https://example.org", f"{KEY} = {VALUE} details")
        self.assertNotIn(VALUE, chunks[0].locator["fragment"])
        code_chunk = {
            "chunk_id": "c1", "source": "s1", "locator_json": '{"path": "app.py"}',
            "anchor_json": json.dumps({"note": ASSIGN}), "text": f"# {KEY} = {VALUE}\ntoken = response_token\n",
        }
        cleaned_chunk = without_values_at_all("chunk", code_chunk)
        self.assertNotIn(VALUE, cleaned_chunk["text"])
        self.assertIn("token = response_token", cleaned_chunk["text"])
        self.assertNotIn(VALUE, cleaned_chunk["anchor_json"])

        # 8. Deletions.masked() + with_who() preserves existing session metadata.
        del_rows = Rows.empty()
        del_rows.upsert("node", {
            "id": "d1", "type": "module", "label": "d1", "summary": f"Uses {KEY} = {VALUE}",
            "attrs_json": "{}", "origin": "extract", "confidence": "heuristic",
        })
        del_rows.upsert("edge", {"src": "d1", "rel": "imports", "dst": "d1", "origin": "agent", "confidence": "heuristic"})
        _, dels = Deletions([]).delete(del_rows, ["node:d1"], "2026-12-01T00:00:00Z", "cleanup")
        dels = dels.with_who(Deletions([]), lambda k: ("sess-old", "rev-old") if k == "node:d1" else ("sess-edge", None))
        legacy_line = dict(dels.lines()[0])
        legacy_line["content"] = str(legacy_line["content"]).replace(MASK, VALUE)
        old_dels = Deletions([legacy_line])
        masked_dels, count = old_dels.masked()
        self.assertEqual(count, 1)
        after_who = masked_dels.with_who(old_dels, lambda k: ("sess-new", None))
        self.assertEqual(after_who.who_wrote(["node:d1"])["node:d1"], ("sess-old", "rev-old"))
        self.assertEqual(after_who.who_wrote(["node:d1"])["edge:d1|imports|d1"], ("sess-edge", None))

        # 9. Closed comment before assignment does not cut later value; long single lines stay linear.
        self.assertNotIn("efgh1234", mask_values(f"/* closed */ {KEY} = ab*/efgh1234", words=True))
        self.assertEqual(find_values("/* */ " * 2000 + f"{KEY} = x", code=True), [])
        self.assertEqual(len(find_values("token=a1b2c3d4 " * 1000, words=True)), 1000)

    def test_citing_heading_with_value_accepts_raw_and_masked_titles(self) -> None:
        (self.src / "h.md").write_text(f"# Setup {KEY} = {VALUE}\n\nParagraph text.\n", encoding="utf-8")
        self._init("doc")
        self.assertEqual(_run("ingest.py", "--kb", str(self.kb)).returncode, 0)
        raw_ref = f"s1:h.md:Setup {KEY} = {VALUE}"
        masked_ref = f"s1:h.md:Setup {KEY} = {MASK}"
        for idx, ref in enumerate((raw_ref, masked_ref), 1):
            row = {
                "id": f"m{idx}", "type": "module", "label": f"m{idx}", "summary": "ok",
                "attrs_json": '{"path": "h.md"}', "origin": "agent", "confidence": "heuristic",
            }
            done = _run("record.py", "node", "--json", json.dumps(row), "--evidence", ref, "--alone", "test", "--say", f"heading{idx}", "--ask", f"where heading{idx}", "--kb", str(self.kb))
            self.assertIn(done.returncode, (0, 7), done.stdout + done.stderr)
            self.assertIn("ok record node", done.stdout)
        self.assertNotIn(VALUE, self._files())


if __name__ == "__main__":
    unittest.main()
