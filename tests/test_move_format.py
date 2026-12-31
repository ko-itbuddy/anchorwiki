"""`migrate.py --format`: a wiki of an older format becomes sqldump-5 with every line of it, or stays as it is."""

from __future__ import annotations

import ast
import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from gungye_wiki.adapters.codec import journal, old_dumps  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import parse_line  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application import move_format_uc  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER, Rows, canonical_json, older_format  # noqa: E402
from gungye_wiki.domain.row_hash import latest_verdicts  # noqa: E402
from scripts import add_source, build, extract, fetch, init, migrate, query, record  # noqa: E402
from scripts import map as map_script  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from folders import remove_tree  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_source_dates import git  # noqa: E402
from tests.hashes import sha_of  # noqa: E402
from tests.living_codec import WikiCodec, example_rows  # noqa: E402

TABLES = (*(t for t in TABLE_ORDER if t != "former_name"), "row_time", "note", "deleted_row")
SIDE = ("row_time", "note", "deleted_row")
SAID = "A refund is possible for 14 days."
# A wiki in sqldump-3 with a row in every table, of code and of a journal (pack work-log): two equal pieces of evidence under the
# counts 1 and 2, a note, a deletion that holds evidence and a review, and a deletion that was taken back. The folder of its source is
# nowhere, so the text of its one passage leaves the files only because the command names that source.
OLD = r'''
===== chunk.sql
INSERT INTO "chunk" ("chunk_id", "source", "locator_json", "anchor_json", "parent_id", "text") VALUES ('c1', 'shop', '{}', '{}', NULL, 'words' || char(13) || char(10) || 'of two lines');
===== chunk_node.sql
INSERT INTO "chunk_node" ("chunk_id", "node_id", "origin", "confidence") VALUES ('c1', 'rule:refund-window', 'owner', 'confirmed');
===== concept.sql
INSERT INTO "concept" ("key", "phrase", "confidence") VALUES ('refund', 'refund', 'confirmed');
INSERT INTO "concept" ("key", "phrase", "confidence") VALUES ('repayment', 'repayment', 'confirmed');
===== concept_rel.sql
INSERT INTO "concept_rel" ("src", "rel", "dst", "evidence", "confidence") VALUES ('refund', 'synonym', 'repayment', '', 'confirmed');
===== deleted_row.sql
INSERT INTO "deleted_row" ("row_key", "n", "deleted_at", "restored_at", "moved_at", "reason", "purged_at", "created_at", "updated_at", "moves", "content") VALUES ('node:rule:old', 1, '2027-01-02T03:04:05Z', NULL, NULL, 'ended', NULL, '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '[]', '{"applied":["0001"],"rows":{"evidence":[{"anchor_json":"{\"commit\":\"cccccccccccccccccccccccccccccccccccccccc\",\"sha256\":\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"}","kind":"code","locator_json":"{\"end\":10,\"path\":\"src/orders.py\",\"start\":9,\"symbol\":\"place\"}","row_key":"node:rule:old","seq":1,"source":"shop"}],"node":[{"attrs_json":"{}","confidence":"confirmed","id":"rule:old","label":"old rule","origin":"owner","summary":"No longer true.","type":"rule"}],"review":[{"reason":"not true","reviewed_at":"2027-01-02T03:04:05Z","reviewer_checklist_version":"1","round":1,"row_key":"node:rule:old","row_sha256":"25146b14a9ac6814b0595be040d49ac4a613df343282b6582f42fd55a9e11135","verdict":"refuted"}]}}');
INSERT INTO "deleted_row" ("row_key", "n", "deleted_at", "restored_at", "moved_at", "reason", "purged_at", "created_at", "updated_at", "moves", "content") VALUES ('node:rule:paused', 1, '2027-01-02T03:04:05Z', NULL, NULL, 'by mistake', NULL, '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '[]', '{"applied":["0001"],"rows":{"node":[{"attrs_json":"{\"path\":\"src/pause.py\"}","confidence":"confirmed","id":"rule:paused","label":"paused rule","origin":"owner","summary":"Back again.","type":"module"}]}}');
INSERT INTO "deleted_row" ("row_key", "n", "deleted_at", "restored_at", "moved_at", "reason", "purged_at", "created_at", "updated_at", "moves", "content") VALUES ('node:rule:paused', 2, NULL, '2027-01-02T03:04:05Z', NULL, NULL, NULL, NULL, NULL, '[]', NULL);
===== edge.sql
INSERT INTO "edge" ("src", "rel", "dst", "origin", "confidence") VALUES ('rule:refund-window', 'about', 'code:shop:src/orders.py#place', 'owner', 'confirmed');
INSERT INTO "edge" ("src", "rel", "dst", "origin", "confidence") VALUES ('todo:2027-01-02-call', 'in_project', 'project:shop', 'owner', 'confirmed');
===== evidence.sql
INSERT INTO "evidence" ("row_key", "seq", "kind", "source", "locator_json", "anchor_json") VALUES ('node:code:shop:src/orders.py#place', 1, 'code', 'shop', '{"end":4,"path":"src/orders.py","start":3,"symbol":"place"}', '{"commit":"cccccccccccccccccccccccccccccccccccccccc","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}');
INSERT INTO "evidence" ("row_key", "seq", "kind", "source", "locator_json", "anchor_json") VALUES ('node:code:shop:src/orders.py#place', 2, 'code', 'shop', '{"end":4,"path":"src/orders.py","start":3,"symbol":"place"}', '{"commit":"cccccccccccccccccccccccccccccccccccccccc","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}');
===== node.sql
INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence") VALUES ('code:shop:src/orders.py#place', 'function', 'place', 'Puts an order in the basket.' || char(10) || 'It''s the only way in.', '{}', 'extract', 'confirmed');
INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence") VALUES ('project:shop', 'project', 'shop', 'The shop example.', '{}', 'owner', 'confirmed');
INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence") VALUES ('rule:paused', 'module', 'paused rule', 'Back again.', '{"path":"src/pause.py"}', 'owner', 'heuristic');
INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence") VALUES ('rule:refund-window', 'rule', 'refund window', 'A refund is possible for 14 days.', '{}', 'owner', 'confirmed');
INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence") VALUES ('todo:2027-01-02-call', 'todo', 'call back', 'Answer the question about delivery.', '{"day":"2027-01-02"}', 'owner', 'confirmed');
===== node_concept.sql
INSERT INTO "node_concept" ("node_id", "concept", "evidence", "confidence") VALUES ('rule:refund-window', 'refund', '', 'confirmed');
===== note.sql
INSERT INTO "note" ("kind", "subject", "reason", "noticed_at") VALUES ('stale', 'shop|3dd7291e813acd0f7278a9ef038659cc1dcc5015f06d29ed826809e61db44295', 'the original has changed', '2027-01-02T03:04:05Z');
===== review.sql
INSERT INTO "review" ("row_key", "round", "verdict", "row_sha256", "reason", "reviewer_checklist_version", "reviewed_at") VALUES ('node:rule:refund-window', 1, 'pass', '3850c4fb338bea03dfbe4e8f8e7be11585ce2569cac54e463563c9ab50875bae', 'read it', '1', '2027-01-02T03:04:05Z');
===== row_time.sql
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('chunk_node:c1|rule:refund-window', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '2c8a9f611e87e146');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('concept:refund', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '2745c6a0e9bd15a9');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('concept:repayment', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '8ff500e4672c93a5');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('concept_rel:refund|synonym|repayment', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', 'be885778a0c916c7');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('edge:rule:refund-window|about|code:shop:src/orders.py#place', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', 'c90a4b2b0dc4660b');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('edge:todo:2027-01-02-call|in_project|project:shop', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', 'f9e7347e2f9914ee');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('kb:times_since', NULL, NULL, NULL);
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('node:code:shop:src/orders.py#place', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '4b0ec5746ae70795');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('node:project:shop', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '691b1e8e28715006');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('node:rule:paused', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '39459a53eed8563f');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('node:rule:refund-window', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '7c129f9aa318b40c');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('node:todo:2027-01-02-call', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '3c3c5f370aca64fb');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('node_concept:rule:refund-window|refund', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '184173d6da8ad215');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('source:shop', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '6fee79560396280c');
INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('term:money back|refund', '2027-01-02T03:04:05Z', '2027-01-02T03:04:05Z', '3bb430c2c7f9516b');
===== schema_migration.sql
INSERT INTO "schema_migration" ("version", "pack", "applied_at", "sha256") VALUES ('0001', 'code-repo', '2027-01-02T03:04:05+00:00', '2f75ee111652fbb1e1fd4cb4e97bfd65f1eecbcc0cd19fbeaf78558676cab164');
===== source.sql
INSERT INTO "source" ("name", "kind", "location", "main_branch", "settings_json") VALUES ('shop', 'code', '../shop', 'main', '{}');
===== term.sql
INSERT INTO "term" ("term", "concept", "origin", "evidence", "confidence") VALUES ('money back', 'refund', 'owner', '', 'confirmed');
'''
SETTINGS = '''pack = "{}"
store = "sqlite"
codec = "{}"
cache = "sqlite-cache"
'''


PACKS = {"sqldump-3": "packs/work-log", "sqldump-2": "packs/code-repo"}


def old_files(form: str = "sqldump-3") -> dict[str, str]:
    files = {}
    for part in OLD.split("===== ")[1:]:
        name, _, text = part.partition("\n")
        if form == "sqldump-3" or name.removesuffix(".sql") not in SIDE:
            files[name] = text
    return files


def content(files: dict[str, bytes]) -> dict[str, Counter]:
    """Table -> every line of its file without its number and the text of a passage, as often as it stands there."""
    from gungye_wiki.adapters.codec import sqldump6
    from gungye_wiki.domain.model import SIDE_SPECS

    named = {name.removesuffix(".sql"): data for name, data in files.items() if name.endswith(".sql")}
    if sqldump6.has_sqldump6_files(named):
        parsed, _ = sqldump6.parse_files(named, strict=True, uids={})
        found: dict[str, Counter] = {}
        for table in (*TABLE_ORDER, *SIDE_SPECS):
            rows = []
            for row in parsed.get(table, ()):
                item = dict(row)
                item.pop("uid", None)
                if table == "chunk":
                    item.pop("text", None)
                rows.append(canonical_json(item))
            if rows or table in named:
                found[table] = Counter(rows)
        return found
    found = {}
    for name, data in files.items():
        table, rows = name.removesuffix(".sql"), []
        for line in data.decode().splitlines():
            row = parse_line(line, table)
            row.pop("uid", None)
            if table == "chunk":
                row.pop("text", None)
            rows.append(canonical_json(row))
        found[table] = Counter(rows)
    return found


def numbers(files: dict[str, bytes]) -> list[str]:
    from gungye_wiki.adapters.codec import sqldump6

    named = {name.removesuffix(".sql"): data for name, data in files.items() if name.endswith(".sql")}
    if sqldump6.has_sqldump6_files(named):
        return [
            sqldump6.parse_insert(line, table)["uid"]
            for table in (*TABLE_ORDER, "note", "deleted_row")
            if table in named
            for line in named[table].decode().splitlines()
        ]
    return [parse_line(line, name[:-4])["uid"] for name, data in files.items() if name != "row_time.sql" for line in data.decode().splitlines()]


class _Wiki(unittest.TestCase):
    form = "sqldump-3"

    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        self.repo.mkdir()
        self.kb = self.make("kb", self.form)

    def make(self, name: str, form: str) -> Path:
        kb = self.repo / name
        (kb / "dumps").mkdir(parents=True)
        (kb / "kb.toml").write_text(SETTINGS.format(PACKS[form], form), encoding="utf-8")
        for file, text in old_files(form).items():
            (kb / "dumps" / file).write_bytes(text.encode())
        if not (self.repo / ".git").exists():
            git(self.repo, "init", "-q", "-b", "main")
            for key, value in (("core.autocrlf", "false"), ("maintenance.auto", "false"), ("gc.auto", "0")):
                git(self.repo, "config", key, value)
        (self.repo / ".gitignore").write_text(".state/\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", name)
        return kb

    def move(self, kb: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = migrate.main(["--format", "--without-text-of", "shop", "--kb", str(kb or self.kb)])
        return code, out.getvalue(), err.getvalue()

    def files(self, kb: Path | None = None) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(((kb or self.kb) / "dumps").glob("*.sql"))}

    def settings(self) -> str:
        return (self.kb / "kb.toml").read_text(encoding="utf-8")

    def backups(self) -> list[Path]:
        home = self.kb / ".state" / "backup"
        return sorted(home.iterdir()) if home.is_dir() else []

    def moved(self, before: dict[str, bytes], out: str, kb: Path | None = None) -> None:
        """Every line of every table is there as it was, the output counted them, and every row has one number."""
        after = self.files(kb)
        self.assertEqual(content(after), content(before))
        for table in TABLES:
            count = sum(content(before).get(table, Counter()).values())
            self.assertIn(f"\n{table}: before {count}, after {count}\n", out)
        total = sum(sum(rows.values()) for rows in content(before).values())
        self.assertEqual(out.splitlines()[-1], f"all {total} rows moved")
        self.assertEqual(len(numbers(after)), len(set(numbers(after))))
        self.assertEqual(after.get("row_time.sql"), before.get("row_time.sql"))


class MoveTest(_Wiki):
    def test_every_line_of_every_table_moves(self) -> None:
        before = self.files()
        self.assertEqual({name[:-4] for name, data in before.items() if data}, set(TABLES), "the wiki has a row of every table")
        lines = old_dumps.read_lines({name[:-4]: data for name, data in before.items() if name.endswith(".sql")}, TABLE_ORDER)
        valid = set(latest_verdicts(Rows({table: [line.row for line in lines if line.table == table] for table in TABLE_ORDER})))
        self.assertIn("node:rule:refund-window", valid)

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.moved(before, out)
        self.assertIn(f'codec = "{DEFAULT_FORMAT}"', self.settings())
        self.assertIn("row_time.sql merge=union", (self.kb / "dumps" / ".gitattributes").read_text(encoding="utf-8"))
        state = WikiCodec().load(str(self.kb / "dumps"))
        self.assertEqual(set(latest_verdicts(state.rows)), valid)
        self.assertEqual(len([e for e in state.rows.table("evidence") if e["row_key"] == "node:code:shop:src/orders.py#place"]), 2)
        self.assertEqual(state.deletions.status("node:rule:old"), "deleted")
        self.assertEqual(state.deletions.status("node:rule:paused"), "live")
        self.assertIn(SAID, [n["summary"] for n in state.rows.table("node")])

    def test_the_backup_is_the_old_wiki_byte_for_byte(self) -> None:
        before, settings = self.files(), (self.kb / "kb.toml").read_bytes()

        code, out, _ = self.move()

        (backup,) = self.backups()
        self.assertEqual(code, 0, out)
        self.assertRegex(backup.name, r"^\d{8}T\d{6}Z-sqldump-3$")
        self.assertIn(str(backup), out)
        self.assertEqual({p.name: p.read_bytes() for p in (backup / "dumps").glob("*.sql")}, before)
        self.assertEqual((backup / "kb.toml").read_bytes(), settings)
        for path in (backup, *backup.rglob("*")) if os.name != "nt" else ():  # Windows keeps no such bits
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600, path)
        self.assertEqual(git(self.repo, "status", "--porcelain", "--untracked-files=all", "--", "kb/.state"), "")

    def test_a_wiki_of_sqldump_2_moves_and_its_times_stay_unknown(self) -> None:
        kb = self.make("two", "sqldump-2")
        before = self.files(kb)

        code, out, err = self.move(kb)

        self.assertEqual((code, err), (0, ""), out)
        self.moved(before, out, kb)
        state = WikiCodec().load(str(kb / "dumps"))
        self.assertEqual(state.times, {})
        self.assertFalse((kb / "dumps" / "row_time.sql").exists())

    def test_a_second_run_has_nothing_to_do(self) -> None:
        self.move()
        kept, files = self.backups(), self.files()

        code, out, _ = self.move()

        self.assertEqual((code, out), (0, "ok migrate --format nothing to do\n"))
        self.assertEqual((self.backups(), self.files()), (kept, files))

    def test_a_run_on_a_moved_wiki_fills_in_the_lines_that_git_joins_by(self) -> None:
        self.move()
        kept, rows = self.backups(), self.files()
        path = self.kb / "dumps" / ".gitattributes"
        whole = path.read_text(encoding="utf-8")
        path.write_text("own.sql text\n" + whole.replace("review.sql merge=union\n", ""), encoding="utf-8", newline="\n")

        code, out, _ = self.move()

        self.assertEqual((code, out), (0, "ok migrate --format filled in dumps/.gitattributes: commit it\n"))
        self.assertEqual(sorted(path.read_text(encoding="utf-8").splitlines()), sorted(["own.sql text", *whole.splitlines()]))
        self.assertEqual(self.backups(), kept)
        self.assertEqual({k: v for k, v in self.files().items() if k.endswith(".sql")}, {k: v for k, v in rows.items() if k.endswith(".sql")})

    def test_line_ends_of_windows_move_too(self) -> None:
        for path in (self.kb / "dumps").glob("*.sql"):
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        before = self.files()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(content(self.files()), content(before))

    def test_only_the_command_reads_the_older_formats(self) -> None:
        users: dict[str, list[str]] = {"old_dumps": [], "format_moves": []}
        for folder in ("gungye_wiki", "scripts", "hooks"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        named = [getattr(node, "module", None) or "", *(a.name for a in node.names)]
                        for module, by in users.items():
                            if module in " ".join(named):
                                by.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(users, {
            "old_dumps": ["gungye_wiki/adapters/format_moves.py", "gungye_wiki/adapters/git_merge.py"],  # the second is what `migrate.py --merge` uses
            "format_moves": ["scripts/_move_all.py", "scripts/migrate.py"]})


class StopsTest(_Wiki):
    """Whatever is wrong, nothing is exchanged: the old files are byte for byte what they were."""

    def stopped(self, expected: str, ended: int = 1) -> str:
        before, settings = self.files(), self.settings()
        code, out, err = self.move()
        self.assertEqual(code, ended, out + err)
        self.assertNotIn("rows moved", out)
        self.assertRegex(err, expected)
        self.assertIn("uv run scripts/migrate.py --format ", err)
        self.assertNotIn(SAID, out + err)
        self.assertEqual((self.files(), self.settings()), (before, settings))
        self.assertFalse((self.kb / ".state" / "dumps-journal").exists())
        return err

    def faulty(self, table: str, change: Any) -> Any:
        """Puts a fault between the writing of the staged files and the check of them."""
        real = journal._fsync_write

        def write(path: Path, data: bytes) -> None:
            real(path, change(data) if path.name == f"{table}.sql" else data)

        return mock.patch.object(journal, "_fsync_write", write)

    def test_a_changed_value(self) -> None:
        with self.faulty("node", lambda data: data.replace(b"14 days", b"15 days")):
            self.stopped(r"node: 1 line\(s\) of the old file are not in the new one")

    def test_a_dropped_row(self) -> None:
        with self.faulty("evidence", lambda data: b"".join(data.splitlines(keepends=True)[1:])):
            self.stopped(r"evidence: 1 line\(s\) of the old file are not in the new one")

    def test_a_doubled_row(self) -> None:
        with self.faulty("term", lambda data: data + data):
            self.stopped(r"term: 1 line\(s\) of the new file are not in the old one")

    def test_a_changed_time_note_or_deletion(self) -> None:
        for table, old, new in (("note", b"the original has changed", b"changed"), ("deleted_row", b"'ended'", b"'other'")):
            with self.subTest(table), self.faulty(table, lambda data, old=old, new=new: data.replace(old, new)):
                self.stopped(rf"{table}: 1 line\(s\)")

    def test_two_rows_with_one_number(self) -> None:
        def same(data: bytes) -> bytes:
            first, second, *rest = data.splitlines(keepends=True)
            return first + second[:-18] + first[-18:] + b"".join(rest)

        with self.faulty("node", same):
            self.stopped("share a number")

    def test_a_line_that_cannot_be_read_after_the_writing(self) -> None:
        with self.faulty("node", lambda data: data + b"not a row\n"):
            self.stopped(r"node\.sql line 6 of the new file")

    def test_an_unknown_file_that_comes_while_the_files_move(self) -> None:
        def add(data: bytes) -> bytes:
            (self.kb / "dumps" / "other.sql").write_bytes(b"")
            return data

        before = self.files()
        with self.faulty("node", add):
            code, out, err = self.move()
        self.assertEqual(code, 1, out)
        self.assertIn("other.sql", err)
        self.assertEqual(self.files(), {**before, "other.sql": b""})

    def test_an_unknown_file_that_was_there_before(self) -> None:
        for name in ("other.sql", "notes.txt"):
            with self.subTest(name):
                added = self.kb / "dumps" / name
                added.write_text("kept\n", encoding="utf-8")
                self.stopped(name.replace(".", r"\."))
                self.assertEqual(added.read_text(encoding="utf-8"), "kept\n")
                added.unlink()
        self.assertEqual(self.backups(), [])

    def test_a_line_that_cannot_be_read(self) -> None:
        path = self.kb / "dumps" / "node.sql"
        path.write_bytes(path.read_bytes() + b"INSERT INTO \"node\" (\"id\") VALUES ('" + SAID.encode() + b"\n")

        err = self.stopped(r"\n1 of \d+ lines need a look: ", ended=5)

        self.assertIn("node.sql line 6: ", err)

    def test_a_row_sqldump6_cannot_hold_goes_to_left_json(self) -> None:
        path = self.kb / "dumps" / "node.sql"
        bad = (
            'INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence") '
            "VALUES ('bad:list', 'rule', 'bad', 'bad', '[\"not\",\"obj\"]', 'owner', 'heuristic');\n"
        )
        path.write_bytes(path.read_bytes() + bad.encode("utf-8"))

        err = self.stopped(r"\n1 of \d+ lines need a look: ", ended=5)

        self.assertIn("node.sql line 6: ", err)
        self.assertIn("sqldump-6", err)

    def test_the_copy_fails(self) -> None:
        with mock.patch.object(old_dumps.shutil, "copytree", side_effect=OSError("disk full")):
            self.stopped("disk full")
        self.assertEqual(self.backups(), [])

    def test_the_check_fails(self) -> None:
        with mock.patch.object(move_format_uc, "_differences", return_value=["made up"]):
            self.stopped("made up")
        self.assertEqual([p.name[-9:] for p in self.backups()], ["sqldump-3"])

    def test_git_would_take_in_the_backup(self) -> None:
        (self.repo / ".gitignore").write_text("kb.db\n", encoding="utf-8")
        self.stopped(r"git would take in the backup.*Add the line \.state/ to ")
        self.assertEqual(self.backups(), [])

    def test_outside_a_repository_it_goes_on(self) -> None:
        remove_tree(self.repo / ".git")
        before = self.files()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.moved(before, out)


class BrokenOffTest(_Wiki):
    """Stopped at each step, the wiki stays usable, and the same command goes on to the same result."""

    def broken_off(self, patch: Any, untouched: bool) -> None:
        other = self.make("whole", "sqldump-3")
        self.assertEqual(self.move(other)[0], 0)
        wanted, before = self.files(other), self.files()
        with patch:
            code, out, err = self.move()
        self.assertEqual(code, 1, out)
        self.assertIn("broken off", err)
        self.assertIn('codec = "sqldump-3"', self.settings())
        if untouched:
            self.assertEqual(self.files(), before)
        stopped = self.files()
        code, _, err = run(query.main, "refund", "--kb", str(self.kb))
        self.assertEqual((code, err), (1, f"FAIL query {older_format('sqldump-3')}\n"))  # until the move is done
        self.assertEqual(self.files(), stopped)

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.files(), wanted)
        self.assertIn(f'codec = "{DEFAULT_FORMAT}"', self.settings())
        self.moved(before, out)
        self.assertEqual(len(self.backups()), 1)
        self.assertFalse((self.kb / ".state" / "dumps-journal").exists())

    def on_replace(self, when: Any) -> Any:
        real = os.replace

        def replace(source: Any, target: Any) -> None:
            if when(Path(source), Path(target)):
                raise OSError("broken off")
            real(source, target)

        return mock.patch.object(journal.os, "replace", replace)

    @staticmethod
    def moves_in(source: Path, target: Path) -> bool:
        return source.parent.name == "dumps-journal" and target.parent.name == "dumps"

    def test_after_the_backup(self) -> None:
        self.broken_off(mock.patch.object(move_format_uc, "_numbers", side_effect=OSError("broken off")), True)

    def test_after_the_staging(self) -> None:
        self.broken_off(self.on_replace(lambda source, _: source.name == "COMMIT.tmp"), True)

    def test_after_the_commit(self) -> None:
        self.broken_off(self.on_replace(self.moves_in), True)

    def test_after_one_file_has_moved(self) -> None:
        moved: list[Path] = []

        def second(source: Path, target: Path) -> bool:
            if self.moves_in(source, target):
                moved.append(target)
            return len(moved) > 1

        self.broken_off(self.on_replace(second), False)

    def test_before_kb_toml(self) -> None:
        self.broken_off(mock.patch.object(move_format_uc, "set_codec", side_effect=OSError("broken off")), False)


class OlderWikiTest(_Wiki):
    def test_every_other_command_says_to_move_it_and_changes_nothing(self) -> None:
        for form in ("sqldump-3", "sqldump-2", "sqldump"):
            kb = self.kb if form == "sqldump-3" else self.make(form, "sqldump-2")
            if form == "sqldump":
                settings = kb / "kb.toml"
                settings.write_text(settings.read_text(encoding="utf-8").replace('codec = "sqldump-2"\n', ""), encoding="utf-8")
            before = self.files(kb)
            for name, command, args in (("query", query, ["refund"]), ("build", build, []), ("record show", record, ["show", "--row", "node:rule:x"])):
                with self.subTest(form=form, command=name):
                    code, out, err = run(command.main, *args, "--kb", str(kb))
                    self.assertEqual((code, out + err), (1, f"FAIL {name} {older_format(form)}\n"))
                    self.assertEqual(self.files(kb), before)

    def test_a_wiki_from_before_0_2_0_is_not_moved_here(self) -> None:
        settings = self.kb / "kb.toml"
        settings.write_text(settings.read_text(encoding="utf-8").replace('codec = "sqldump-3"\n', ""), encoding="utf-8")
        before = self.files()

        code, out, err = self.move()

        self.assertEqual((code, out), (1, ""))
        self.assertIn("Move it with Gungye Wiki 0.5.0 first: uv run --extra map scripts/migrate.py --ids --apply --kb ", err)
        self.assertNotIn("<dir>", err)
        self.assertEqual((self.files(), self.backups()), (before, []))


class NoPlaceTest(unittest.TestCase):
    """What an older version took and the newest format has no place for: 0.8.3 stored any JSON as the settings of a source."""

    def setUp(self) -> None:
        repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        shutil.copytree(ROOT / "examples" / "shop", repo)
        (repo / ".gitignore").write_text(".state/\n", encoding="utf-8")
        git(repo, "init", "-q", "-b", "main")
        self.kb = repo / "kb"
        dumps = self.kb / "dumps"
        rows = example_rows("shop").copy()
        for old in dumps.glob("*.sql"):
            old.unlink()
        cfg = self.kb / "kb.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace('codec = "sqldump-6"', 'codec = "sqldump-5"'), encoding="utf-8", newline="\n")
        WikiCodec(clock=SystemClock(), dump_format="sqldump-5").write(str(dumps), rows)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "shop-v5")
        self.path = dumps / "source.sql"
        self.source = parse_line(self.path.read_text(encoding="utf-8").splitlines()[0], "source")

    def files(self) -> dict[str, bytes]:
        return {file.name: file.read_bytes() for file in (self.kb / "dumps").iterdir()}

    def move(self) -> tuple[int, str, str]:
        return run(migrate.main, "--format", "--kb", str(self.kb))

    def test_the_row_and_the_way_out_are_told_and_the_way_works(self) -> None:
        for settings in ("null", "5", "[1,2]"):
            with self.subTest(settings):
                self.setUp()
                text, said = self.path.read_text(encoding="utf-8"), "'" + self.source["settings_json"].replace("'", "''") + "'"
                self.assertIn(said, text)
                self.path.write_text(text.replace(said, f"'{settings}'", 1), encoding="utf-8", newline="\n")
                before = self.files()

                code, out, err = self.move()

                self.assertEqual(code, 1, out + err)
                self.assertIn(f"dumps/source.sql line 1: Source {self.source['name']}: settings_json must be a JSON object", err)
                self.assertIn("uv run scripts/add_source.py ", err)
                self.assertEqual(self.files(), before)

                branch = ("--branch", self.source["main_branch"]) if self.source["main_branch"] else ()
                code, out, err = run(add_source.main, self.source["name"], self.source["location"], "--kind", self.source["kind"], *branch,
                                     "--settings", "{}", "--kb", str(self.kb))
                self.assertEqual(code, 0, out + err)
                code, out, err = self.move()
                self.assertEqual(code, 0, out + err)

    def test_a_row_that_would_come_back_as_another_is_not_moved(self) -> None:
        row = {"id": "a", "type": "function", "label": "a", "summary": "", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}
        for attrs, fits in (
            ('{"n":null,"b":true,"f":1.0,"i":1,"A":1,"a":2,"":"x\\ny"}', True), ('{"i":9223372036854775807}', True), ('{"i":9223372036854775808}', False),
            ('{"l":[1]}', True), ('{"o":{"a":1}}', True), ('{"f":1e999}', False), ('{"s":"\\ud800"}', False), ("[]", False), ("{", False),
        ):
            with self.subTest(attrs):
                told = old_dumps.OldWiki.can_hold(mock.Mock(), DEFAULT_FORMAT, "node", {**row, "attrs_json": attrs})
                self.assertEqual(told == "", fits, told)


class RenamedFileTest(unittest.TestCase):
    """After the move, `migrate.py --ids` still carries the rows of a renamed source file along, numbers and all."""

    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(tmp / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(tmp / "cache")}))
        self.code, self.kb = tmp / "code", tmp / "repo" / "kb"
        self.code.mkdir()
        self.git(self.code, "init", "-q", "-b", "main")
        (self.code / "a.py").write_text("def check(o):\n    return o\n\n\ndef refund(o):\n    return check(o)\n", encoding="utf-8")
        self.commit(self.code)
        self.ok(init, "--pack", "packs/code-repo", "--visibility", "private")
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\ns = "a test without a language server"\n')
        self.ok(add_source, "s", str(self.code), "--kind", "code", "--branch", "main")
        self.ok(fetch)
        self.ok(map_script, "--servers", "off")
        self.ok(extract)
        self.as_the_older_format()
        self.git(self.kb.parent, "init", "-q", "-b", "main")
        (self.kb.parent / ".gitignore").write_text(".state/\nkb.db\nkb.db-*\n", encoding="utf-8")
        self.commit(self.kb.parent)

    def git(self, folder: Path, *args: str) -> None:
        folder.mkdir(exist_ok=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "maintenance.auto=false", *args],
                       cwd=folder, check=True, capture_output=True)

    def commit(self, folder: Path) -> None:
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-qm", "c")

    def ok(self, command: Any, *args: str) -> str:
        code, out, err = run(command.main, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, out + err)
        return out

    def as_the_older_format(self) -> None:
        """The files as sqldump-3 wrote them: the same rows without numbers or normalized child tables."""
        from gungye_wiki.adapters.codec.sqldump import _encoded
        from gungye_wiki.domain.model import SIDE_SPECS, TABLE_SPECS

        dumps = self.kb / "dumps"
        state = WikiCodec().load(str(dumps))
        for path in list(dumps.glob("*.sql")):
            path.unlink()
        for table in TABLE_ORDER:
            if table == "former_name":
                continue
            cols = TABLE_SPECS[table][0]
            text = "".join(f"{ln}\n" for ln in _encoded(table, cols, state.rows.table(table)))
            (dumps / f"{table}.sql").write_text(text, encoding="utf-8")
        if state.times:
            t_rows = [dict(r) for group in state.times.values() for r in group]
            (dumps / "row_time.sql").write_text("".join(f"{ln}\n" for ln in _encoded("row_time", SIDE_SPECS["row_time"][0], t_rows)), encoding="utf-8")
        if state.notes:
            (dumps / "note.sql").write_text("".join(f"{ln}\n" for ln in _encoded("note", SIDE_SPECS["note"][0], list(state.notes))), encoding="utf-8")
        if state.deletions.entries:
            (dumps / "deleted_row.sql").write_text(
                "".join(f"{ln}\n" for ln in _encoded("deleted_row", SIDE_SPECS["deleted_row"][0], list(state.deletions.entries))),
                encoding="utf-8",
            )
        settings = self.kb / "kb.toml"
        settings.write_text(settings.read_text(encoding="utf-8").replace(f'"{DEFAULT_FORMAT}"', '"sqldump-3"'), encoding="utf-8")

    def carried(self, path: str) -> list[tuple[str, str]]:
        """Row key and verdict of each review of a row of this file of the source."""
        rows = WikiCodec().read(str(self.kb / "dumps"))
        return sorted((str(r["row_key"]), str(r["verdict"])) for r in rows.table("review") if path in str(r["row_key"]))

    def test_the_rows_of_a_renamed_file_are_carried_along(self) -> None:
        self.ok(migrate, "--format")
        codec, clock = WikiCodec(), SystemClock()
        pack = load_kb_context(str(self.kb), sources="skip").pack
        said = add_review_verdict(codec, clock, str(self.kb / "dumps"), pack, faults_of, row_key="node:fn.s/a.py::refund", expected_sha256=sha_of(str(self.kb / "dumps"), "node:fn.s/a.py::refund", DEFAULT_FORMAT), verdict="pass", reason="looked")
        self.assertTrue(said.ok, said)
        before = self.carried("a.py")
        self.git(self.code, "mv", "a.py", "b.py")
        self.commit(self.code)
        for command, *args in ((fetch,), (map_script, "--servers", "off"), (extract,)):
            self.ok(command, *args)

        self.ok(migrate, "--ids", "--resolve-path", "s:a.py=b.py", "--apply")

        self.assertEqual(before, [("node:fn.s/a.py::refund", "pass")])
        self.assertEqual(self.carried("a.py"), [])
        self.assertEqual(self.carried("b.py"), [("node:fn.s/b.py::refund", "pass")])
        ids = [str(n["id"]) for n in codec.read(str(self.kb / "dumps")).table("node")]
        self.assertEqual(sorted(i for i in ids if ".py" in i), ["fn.s/b.py::check", "fn.s/b.py::refund", "mod.s/b.py"])

if __name__ == "__main__":
    unittest.main()
