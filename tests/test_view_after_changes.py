"""After any change of rows, sources or program, the view of a question is what a view built from nothing would be."""

from __future__ import annotations

import json
import random
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402,F401
from kagkit.adapters.cache import view_cache  # noqa: E402
from kagkit.adapters.store import following, living  # noqa: E402
from kagkit.adapters.store.living import LivingDatabase  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.application import view_uc  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.record_date import all_times  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_history, make_vcs_by_kind, make_view  # noqa: E402
from test_fresh_read import commit_push  # noqa: E402
from test_living_database import one_file, with_a_changed_letter  # noqa: E402
from test_sync_of_rows import told  # noqa: E402
from test_view_reuse import _KeptCase  # noqa: E402
from tests.hashes import read_of  # noqa: E402

GROUPS = ("group_row", "group_word", "group_member", "group_size")


def everything(place: Path) -> dict:
    with closing(sqlite3.connect(place)) as conn:
        more = {t: sorted(conn.execute(f"SELECT * FROM {t}"), key=repr) for t in GROUPS}
        info = dict(conn.execute("SELECT key, value FROM build_info WHERE key <> 'content_hash'"))
    return told(place) | more | {"info": info}


class ViewAfterChanges(_KeptCase):
    def setUp(self) -> None:
        super().setUp()
        self.version = 0
        self.given: list[bool] = []
        holds = LivingDatabase.holds

        def counted(database: LivingDatabase, fingerprint: str):
            found = holds(database, fingerprint)
            self.given.append(found is not None)
            return found

        for where, name, new in (
            (following, "WHOLE", 0), (living, "WHOLE", 0), (LivingDatabase, "holds", counted),  # this wiki is small: one row is a large part of it
            (living, "_program", lambda: f"program {self.version}"), (view_cache, "program_id", lambda: f"program {self.version}"),
        ):
            patch = mock.patch.object(where, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def view(self, kept: bool) -> dict:
        """Every table of both stores and every finding; `kept`: with what earlier commands left on the machine."""
        with command_scope(), tempfile.TemporaryDirectory() as work:
            ctx = load_kb_context(str(self.kb), sources="skip")
            cfg = ctx.cfg if kept else replace(ctx.cfg, cache="null")
            stores, cache, notes = make_view(cfg, ctx.kb_dir, Path(work))
            view, errors = view_uc.open_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache, history=make_history(), peers=ctx.peers)
            self.assertEqual(errors, [])
            with closing(sqlite3.connect(notes.path)) as conn:
                found = sorted(conn.execute("SELECT * FROM finding"))
            return {"full": everything(view.full.db_path), "current": everything(view.current.db_path), "found": found,
                    "meta": (view.warned, view.addresses, view.links, view.timed, view.groups, view.left_out, view.not_compared)}

    def compare(self, said: str) -> None:
        after, anew = self.view(kept=True), self.view(kept=False)
        for part in ("full", "current"):
            for table in anew[part]:
                self.assertEqual(after[part][table], anew[part][table], f"{said}: {part} {table}")
        self.assertEqual(after["found"], anew["found"], said)
        self.assertEqual(after["meta"], anew["meta"], said)

    def node(self, name: str, text: str) -> int:
        row = {"id": f"rule.{name}", "type": "policy_rule", "label": f"rule {name}", "summary": text, "confidence": "heuristic", "origin": "agent",
               "attrs_json": json.dumps({"doc_id": "guide.md", "section": "Refund rule"})}
        return self.cli("record", "node", "--json", json.dumps(row), "--evidence", "notes:guide.md:Refund rule").returncode

    def written(self) -> list[str]:
        ctx = load_kb_context(str(self.kb), sources="skip")
        return [n["id"] for n in ctx.codec.read(str(ctx.dump_dir)).table("node") if n["id"].startswith("rule.")]

    def step(self, r: random.Random) -> str:
        kind = r.choice(["row", "row", "row", "delete", "review", "doc", "doc", "code", "rename", "gone", "program", "build"])
        code, name = self.author / "code", f"f{r.randrange(4)}"
        if kind == "row":
            self.node(r.choice("abcdefgh"), f"refund of {r.randrange(40)} days")
        elif kind in ("delete", "review") and (there := self.written()):
            key = f"node:{r.choice(there)}"
            if kind == "delete":
                self.ok("delete", key, "--reason", "not needed", "--apply")
            else:
                self.cli("review", "add", "--row-key", key, *read_of(self.kb, key), "--verdict", r.choice(["pass", "refuted"]), "--reason", "read")
        elif kind == "doc":
            (self.notes / "guide.md").write_text(f"# Refund rule\n\nThe refund window is {r.choice(['thirty', 'ten'])} days.\n", encoding="utf-8")
        elif kind == "code":
            commit_push(self.author, {f"code/{name}.py": f"def {name}(a):\n    return a + {r.randrange(9)}\n"}, "code")
        elif kind in ("rename", "gone") and (files := sorted(code.glob("f*.py"))):
            if kind == "rename":
                (code / "old").mkdir(exist_ok=True)
                files[0].replace(code / "old" / files[0].name)
            else:
                files[0].unlink()
            commit_push(self.author, {}, kind)
        elif kind == "program":
            self.version += 1
        elif kind == "build":
            for script in ("fetch", "extract", "ingest", "build"):
                self.ok(script)
        return kind

    def test_random_changes(self) -> None:
        for seed in (1, 2):
            r, done = random.Random(seed), []
            for n in range(12):
                done.append(self.step(r))
                self.ok("fetch")
                self.compare(f"seed {seed}: {done}")
        self.assertGreater(self.given.count(True), 5, "the rows are to come from the living database here")
        self.assertIn(False, self.given)

    def test_the_rows_are_those_of_the_files(self) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")
        for change in ("one", "two"):
            self.assertEqual(self.node("a", change), 0)
            asked = []

            def known(state: str):
                asked.append(LivingDatabase(next(self.machine.glob("views/*/.rows")), ctx.pack).holds(compute_fingerprint(ctx.pack.raw_fingerprint, state)))
                return asked[-1]

            read, held = ctx.codec.load(str(ctx.dump_dir)), ctx.codec.load(str(ctx.dump_dir), known)
            self.assertIsNotNone(asked[0])
            self.assertEqual(held.rows.to_dict(), read.rows.to_dict())
            self.assertEqual((held.uids, held.fingerprint, held.notes), (read.uids, read.fingerprint, read.notes))
            self.assertEqual(held.dates, all_times(read.rows, read.times))

    def test_a_link_or_a_moved_deletion_makes_the_files_be_read(self) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")

        def asked() -> bool:
            calls: list[str] = []
            ctx.codec.load(str(ctx.dump_dir), calls.append)
            return bool(calls)

        self.assertEqual(self.node("a", "one"), 0)
        self.assertTrue(asked())
        moved = self.kb / "id-migration-1.json"
        moved.write_text('{"nodes": {}}', encoding="utf-8")
        self.assertTrue(asked(), "nothing is deleted")
        moved.unlink()
        self.ok("delete", "node:rule.a", "--reason", "x", "--apply")
        self.assertTrue(asked())
        moved.write_text('{"nodes": {}}', encoding="utf-8")
        with mock.patch("kagkit.adapters.codec.sqldump.deleted.without_deleted", lambda base, rows, lines: (rows, {})):
            self.assertFalse(asked())
        moved.unlink()
        self.node("b", "kind 'ext.kb' of a link")
        source = self.kb / "dumps" / "node.sql"
        source.write_text(source.read_text(encoding="utf-8").replace("'policy_rule'", "'ext.item'"), encoding="utf-8")
        self.assertFalse(asked())

    def test_a_damaged_living_database_gives_no_rows(self) -> None:
        self.assertEqual(self.node("a", "one"), 0)
        place = next(self.machine.glob("views/*/.rows/rows.db"))
        place.write_bytes(with_a_changed_letter(one_file(place), "sqlite_autoindex_node_1"))
        self.given.clear()
        self.compare("damaged")
        self.assertEqual(self.given, [False])


if __name__ == "__main__":
    unittest.main()
