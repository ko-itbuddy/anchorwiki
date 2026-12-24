"""`migrate.py --ids`: exact target keys, review hashes and evidence rows."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from hosted import HOST, use_host  # noqa: E402
from old_form import commit, git, old_extract  # noqa: E402

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402
from kagkit.application.fetch_uc import fetch_sources  # noqa: E402
from kagkit.application.extract_uc import extract_sources  # noqa: E402
from kagkit.application.ingest_uc import ingest_sources  # noqa: E402
from kagkit.application.gateway import init_kb, record_row  # noqa: E402
from kagkit.application.migrate_uc import IdMigration, listed_held, migrate_ids  # noqa: E402
from kagkit.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple  # noqa: E402
from kagkit.domain.node_id import pending_old_ids  # noqa: E402
from kagkit.domain.rekey import History, Rekey, UnaccountedError  # noqa: E402
from kagkit.domain.row_hash import compute_row_sha256, confirmed_problems, parse_row_key  # noqa: E402
from scripts._wiring import make_code_analyzers, make_evidence_adapters, make_vcs_by_kind  # noqa: E402

CODE = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
ALPHA = (
    '"""alpha tools."""\n\n\ndef purge(kind):\n    """Delete expired carts."""\n    return kind\n\n\n'
    "def sweep(kind):\n    return purge(kind)\n"
)
BETA = '"""beta tools."""\n\n\ndef purge(kind):\n    """Erase customer accounts."""\n    return [kind]\n'
ONE = 'def purge(kind):\n    """Delete expired carts."""\n    return kind\n\n\ndef sweep(kind):\n    return purge(kind)\n'
ONE_CHANGED = (
    'def purge(kind):\n    """Delete every account."""\n    return wipe(kind)\n\n\ndef sweep(kind):\n    return purge(kind)\n'
)
PURGE = "node:fn.one/tools.py::purge"
SWEEP_PURGE = "edge:fn.one/tools.py::sweep|calls|fn.one/tools.py::purge"


class _KB:
    """A throwaway KB with its source repositories."""

    def __init__(self, root: Path, pack_name: str = "code-repo") -> None:
        self.root, self.dir = root, root / "kb"
        self.fs, self.codec = LocalFS(ROOT), SqlDumpCodec()
        self.pack = TomlPackLoader().load(str(ROOT / "packs" / pack_name))
        self.clock = FixedClock(datetime(2026, 12, 1, tzinfo=timezone.utc))
        init_kb(
            self.fs, TomlPackLoader(), self.codec, self.clock, kb_dir=str(self.dir),
            pack_rel=f"packs/{pack_name}", pack_abs=str(ROOT / "packs" / pack_name), codec_name="sqldump",
        )
        self.dumps = str(self.dir / "dumps")

    def rows(self):
        return self.codec.read(self.dumps)

    def record(self, table: str, row: dict, evidence: list | None = None) -> None:
        result = record_row(self.codec, self.dumps, self.pack, table, row, evidence)
        assert result.ok, result.error

    def source(self, name: str, location: Path, kind: str = "code") -> None:
        branch = "main" if kind == "code" else None
        self.record("source", {"name": name, "kind": kind, "location": str(location), "main_branch": branch, "settings_json": "{}"})

    def review(self, key: str, verdict: str = "pass") -> None:
        self.clock = FixedClock(self.clock.now() + timedelta(minutes=1))
        result = add_review_verdict(self.codec, self.clock, self.dumps, self.pack, row_key=key, verdict=verdict, reason="checked")
        assert result.ok, result.error

    def promote(self, key: str) -> None:
        result = promote_row(self.codec, self.dumps, self.pack, key)
        assert result.ok, result.error

    def concept(self, node_id: str, key: str) -> None:
        self.record("concept", {"key": key, "phrase": f"about {key}", "confidence": "heuristic"})
        self.record("node_concept", {"node_id": node_id, "concept": key, "evidence": "hand", "confidence": "heuristic"})

    @command_scope()  # as every command of scripts/ runs
    def migrate(self, *, apply: bool = True, **options: object) -> IdMigration:
        git_vcs = make_vcs_by_kind()["code"]
        return migrate_ids(
            self.fs, self.fs, self.codec, self.pack, git_vcs, git_vcs,
            make_evidence_adapters(self.dir)["code"], make_code_analyzers(self.pack),
            kb_dir=str(self.dir), dump_dir=self.dumps, apply=apply, **options,
        )

    @command_scope()
    def ingest(self) -> None:
        vcs = make_vcs_by_kind()
        outcome = ingest_sources(
            self.fs, self.codec, self.pack, vcs, make_evidence_adapters(self.dir),
            kb_dir=str(self.dir), dump_dir=self.dumps,
        )
        assert outcome.ok, outcome.errors

    @command_scope()
    def extract(self):
        vcs = make_vcs_by_kind()
        fetch_sources(self.fs, self.codec, self.clock, vcs, kb_dir=str(self.dir), dump_dir=self.dumps)
        return extract_sources(
            self.fs, self.codec, self.clock, self.pack, vcs, make_evidence_adapters(self.dir),
            analyzers=make_code_analyzers(self.pack), kb_dir=str(self.dir), dump_dir=self.dumps,
        )

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted((self.dir / "dumps").iterdir())}

    def tables(self) -> list[Path]:
        return sorted(self.dir.glob("id-migration-*.json"))


def evidence(rows, key: str) -> list[tuple]:
    found = []
    for item in rows.table("evidence"):
        if item["row_key"] == key:
            locator = json.loads(item["locator_json"])
            found.append((item["seq"], item["source"], locator["path"], locator["line"], locator["line_end"]))
    return sorted(found)


def reviews(rows, key: str) -> list[tuple]:
    return sorted((r["round"], r["verdict"], r["row_sha256"]) for r in rows.table("review") if r["row_key"] == key)


def sha(rows, key: str) -> str:
    table, parts = parse_row_key(key)
    return compute_row_sha256(table, rows.get(table, parts), [e for e in rows.table("evidence") if e["row_key"] == key])


def snapshot(rows) -> dict:
    return {(t, row_pk_tuple(t, r)): r for t in TABLE_ORDER for r in rows.table(t)}


class _Case(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        use_host(self, self.tmp)

    def applied(self, kb: _KB, **options: object) -> IdMigration:
        """Apply, then apply again: the second run must change nothing."""
        first = kb.migrate(**options)
        self.assertTrue(first.ok, first.errors)
        after = snapshot(kb.rows())
        second = kb.migrate(**{k: v for k, v in options.items() if k == "hold_unreadable"})
        self.assertTrue(second.ok, second.errors)
        self.assertEqual((second.applied, snapshot(kb.rows())), (0, after))
        self.assertIn('codec = "sqldump-2"', (kb.dir / "kb.toml").read_text(encoding="utf-8"))
        return first

    def reused_ids(self) -> _KB:
        """Two sources extracted one at a time: `fn.tools.purge` named one function, then another."""
        kb = _KB(self.tmp)
        alpha, beta = self.tmp / "alpha", self.tmp / "beta"
        commit(alpha, {"tools.py": ALPHA})
        commit(beta, {"tools.py": BETA})
        kb.source("alpha", alpha)
        old_extract(kb.dumps, {"alpha": alpha})
        kb.concept("fn.tools.purge", "carts")
        kb.review("node_concept:fn.tools.purge|carts")
        kb.promote("node_concept:fn.tools.purge|carts")
        kb.source("beta", beta)
        old_extract(kb.dumps, {"beta": beta})
        return kb

    def two_copies(self, variant: str) -> _KB:
        """A second source renamed every id, leaving reviewed rows on the old ones."""
        kb = _KB(self.tmp)
        one, two = self.tmp / "one", self.tmp / "two"
        commit(one, {"tools.py": ONE})
        commit(two, {"mailer.py": "def mail(to):\n    return to\n"})
        kb.source("one", one)
        old_extract(kb.dumps, {"one": one})
        kb.review("node:fn.tools.purge")
        kb.promote("node:fn.tools.purge")
        line = hashlib.sha256(b"    return purge(kind)").hexdigest()
        head = git(one, "rev-parse", "HEAD")
        kb.record(
            "evidence",
            {
                "row_key": "edge:fn.tools.sweep|calls|fn.tools.purge", "seq": 2, "kind": "code", "source": "one",
                "locator_json": {"path": "tools.py", "line": 7, "line_end": 7, "symbol": "sweep"},
                "anchor_json": {"commit": head, "sha256": line},
            },
        )
        kb.source("two", two)
        if variant == "changed":
            commit(one, {"tools.py": ONE_CHANGED})
        old_extract(kb.dumps, {"one": one, "two": two})
        if variant == "refuted":
            kb.review("node:fn.one.tools.purge", "refuted")
        return kb


class MigrationTest(_Case):
    def test_an_id_two_sources_could_have_made_is_held(self) -> None:
        kb, key = self.reused_ids(), "node_concept:fn.tools.purge|carts"
        before = reviews(kb.rows(), key)
        result = self.applied(kb)
        rows = kb.rows()
        self.assertEqual(set(result.held), {key})
        self.assertEqual(
            result.held[key], "its code fn.tools.purge: ambiguous: fn.alpha/tools.py::purge, fn.beta/tools.py::purge"
        )
        self.assertEqual(
            [(r["node_id"], r["confidence"]) for r in rows.table("node_concept")], [("fn.tools.purge", "heuristic")]
        )
        self.assertEqual(reviews(rows, key), before)
        self.assertEqual(evidence(rows, "node:fn.alpha/tools.py::purge"), [(1, "alpha", "tools.py", 4, 6)])
        self.assertEqual(evidence(rows, "node:fn.beta/tools.py::purge"), [(1, "beta", "tools.py", 4, 6)])
        self.assertEqual(rows.get("node", ("fn.alpha/tools.py::purge",))["summary"], "Delete expired carts.")
        self.assertEqual(rows.get("node", ("fn.beta/tools.py::purge",))["summary"], "Erase customer accounts.")

    def test_old_ids_that_come_back_are_found_and_repaired(self) -> None:
        kb = self.reused_ids()
        self.applied(kb)
        migrated = snapshot(kb.rows())
        self.assertEqual(
            pending_old_ids(kb.rows(), CODE, listed_held(kb.fs, str(kb.dir))), ([], ["fn.tools.purge"])
        )
        old_extract(kb.dumps, {"alpha": self.tmp / "alpha", "beta": self.tmp / "beta"})  # a clone with the old ids
        self.assertIn("mod.alpha.tools", pending_old_ids(kb.rows(), CODE)[0])
        checks = {c.name: c for c in run_checks(fs=kb.fs, codec=kb.codec, store=None, pack=CODE, kb_dir=str(kb.dir), dump_dir=kb.dumps)}
        self.assertFalse(checks["C2_migrations"].ok)
        self.assertIn("migrate.py --ids", checks["C2_migrations"].detail)
        blocked = kb.extract()
        self.assertEqual((blocked.ok, blocked.exit_code), (False, 1))
        self.assertIn("migrate.py --ids", blocked.errors[0])
        self.applied(kb)
        self.assertEqual(snapshot(kb.rows()), migrated)

    def test_a_passed_row_beats_the_newer_automatic_row(self) -> None:
        kb = self.two_copies("changed")
        key = "node:fn.one/tools.py::purge"
        self.assertEqual(kb.rows().get("node", ("fn.one.tools.purge",))["summary"], "Delete every account.")
        result = self.applied(kb)
        rows = kb.rows()
        node = rows.get("node", ("fn.one/tools.py::purge",))
        self.assertEqual((node["summary"], node["confidence"]), ("Delete expired carts.", "heuristic"))
        self.assertEqual(reviews(rows, key), [(1, "pass", sha(rows, key))])
        self.assertEqual(evidence(rows, key), [(1, "one", "tools.py", 1, 3)])
        self.assertIn(key, result.lowered)

    def test_two_different_passed_rows_are_both_held(self) -> None:
        kb = self.two_copies("changed")
        old, new = "node:fn.tools.purge", "node:fn.one.tools.purge"
        kb.review(new)
        kb.promote(new)
        before = {key: (reviews(kb.rows(), key), evidence(kb.rows(), key), sha(kb.rows(), key)) for key in (old, new)}
        result = self.applied(kb)
        rows = kb.rows()
        for key in (old, new):
            self.assertEqual(result.held[key], "two reviewed rows differ")
            self.assertEqual((reviews(rows, key), evidence(rows, key), sha(rows, key)), before[key])
            self.assertEqual(rows.get("node", (key[5:],))["confidence"], "heuristic")

    def test_a_refused_value_stops_the_migration_before_anything_is_written(self) -> None:
        kb = self.two_copies("same")
        rows = kb.rows()
        refused_value = "pass" + 'word = "' + "q7Lm2Zr9" + "Tx4Vb8" + '"'
        rows.upsert("node", dict(rows.get("node", ("fn.tools.purge",)), summary=refused_value, origin="agent"))
        kb.codec._write_locked(Path(kb.dumps), rows)
        files = kb.files()
        result = kb.migrate()
        self.assertFalse(result.ok)
        self.assertTrue(result.refused)
        self.assertEqual((kb.files(), kb.tables()), (files, []))

    def test_a_write_that_differs_from_the_plan_fails_and_names_the_rows(self) -> None:
        kb, _ = self.name_only_call()
        before = kb.rows()
        write = kb.codec.write

        def refusing(dump_dir: str, rows, **_):
            planned = Rows({t: list(rows.table(t)) for t in TABLE_ORDER})
            # The gateway leaves a new node out and keeps the row that was to be deleted.
            gone = "one/b.py::purge"
            planned.set_table("node", [n for n in planned.table("node") if n["id"] != f"fn.{gone}"])
            planned.set_table("edge", [e for e in planned.table("edge") if gone not in e["dst"]])
            planned.set_table("evidence", [e for e in planned.table("evidence") if gone not in e["row_key"]])
            planned.upsert("edge", next(e for e in before.table("edge") if e["rel"] == "calls"))
            for node in before.table("node"):
                if node["id"] in ("fn.a.go", "fn.b.purge"):
                    planned.upsert("node", node)
            return write(dump_dir, planned)

        with mock.patch.object(kb.codec, "write", side_effect=refusing):
            result = kb.migrate()
        self.assertEqual((result.ok, result.exit_code), (False, 1))
        self.assertIn("node:fn.one/b.py::purge", result.errors[0])
        self.assertIn("edge:fn.a.go|calls|fn.b.purge", result.errors[0])
        table = json.loads(Path(result.table_path).read_text(encoding="utf-8"))
        self.assertNotIn("outcomes", table)
        self.assertIn("node:fn.one/b.py::purge", table["unapplied"])

    def test_the_latest_verdict_wins_and_hand_evidence_survives(self) -> None:
        kb = self.two_copies("refuted")
        result = self.applied(kb)
        rows = kb.rows()
        current = sha(rows, PURGE)
        self.assertEqual(reviews(rows, PURGE), [(1, "pass", current), (2, "refuted", current)])
        self.assertEqual(rows.get("node", ("fn.one/tools.py::purge",))["confidence"], "heuristic")
        self.assertEqual(result.lowered, (PURGE,))
        self.assertEqual(evidence(rows, PURGE), [(1, "one", "tools.py", 1, 3)])
        self.assertEqual(evidence(rows, SWEEP_PURGE), [(1, "one", "tools.py", 7, 7), (2, "one", "tools.py", 7, 7)])

    def test_every_old_key_has_exactly_one_outcome(self) -> None:
        kb = self.two_copies("refuted")
        old = snapshot(kb.rows())
        self.assertTrue(kb.migrate().ok)
        outcomes = json.loads(kb.tables()[0].read_text(encoding="utf-8"))["outcomes"]
        keys = [(o["table"], tuple(o["key"])) for o in outcomes]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), set(old))
        history = History(lambda *_: None, lambda *_: set(), lambda *_: False, lambda *_: False, list)
        rekey = Rekey(kb.rows(), CODE, history)
        rekey.carry()
        rekey.fate.pop(next(iter(rekey.fate)))
        with self.assertRaises(UnaccountedError):
            rekey.check_accounted()

    def test_a_shallow_clone_or_a_lost_commit_writes_nothing(self) -> None:
        kb = self.two_copies("changed")
        shallow = self.tmp / "shallow"
        git(self.tmp, "clone", "-q", "--depth", "1", f"{HOST}one", str(shallow))
        rows = kb.rows()
        rows.upsert("source", dict(rows.get("source", ("one",)), location=str(shallow)))
        kb.codec.write(kb.dumps, rows)
        files = kb.files()
        result = kb.migrate()
        self.assertEqual((result.ok, result.exit_code), (False, 4))
        self.assertIn("recorded commits not readable", result.errors[0])
        self.assertEqual((kb.files(), kb.tables()), (files, []))

    def test_commits_gone_for_good_are_held_only_when_asked(self) -> None:
        kb = self.two_copies("refuted")
        rows = kb.rows()
        for item in rows.table("evidence"):
            anchor = json.loads(item["anchor_json"])
            if item["source"] == "one":
                rows.upsert("evidence", dict(item, anchor_json=json.dumps(dict(anchor, commit="0" * 40))))
        kb.codec.write(kb.dumps, rows)
        self.assertEqual(kb.migrate().exit_code, 4)
        result = self.applied(kb, hold_unreadable=frozenset({"one"}))
        self.assertEqual(result.held["node:fn.tools.purge"], "commit-unreadable")
        self.assertEqual(pending_old_ids(kb.rows(), CODE, frozenset(result.held))[0], [])

    def test_definition_not_found_is_held_and_can_be_retried(self) -> None:
        kb = self.two_copies("refuted")
        other = self.tmp / "want"
        shutil.copytree(kb.dir, other)
        want = _copy_of(kb, other)
        self.assertTrue(want.migrate().ok)
        key = "node:fn.tools.purge"
        rows = kb.rows()
        good = next(e for e in rows.table("evidence") if e["row_key"] == key)
        locator = json.loads(good["locator_json"])
        rows.upsert("evidence", dict(good, locator_json=json.dumps(dict(locator, line=2))))
        kb.codec.write(kb.dumps, rows)
        before = reviews(kb.rows(), key)
        result = self.applied(kb)
        self.assertEqual(
            result.held[key], "definition-not-found at the recorded line: choose from fn.one/tools.py::purge"
        )
        self.assertEqual(reviews(kb.rows(), key), before)
        rows = kb.rows()
        rows.upsert("evidence", good)
        kb.codec.write(kb.dumps, rows)
        self.assertEqual(self.applied(kb).held, {})
        self.assertEqual(reviews(kb.rows(), PURGE), reviews(want.rows(), PURGE))

    def moved_file(self) -> _KB:
        kb, repo = _KB(self.tmp), self.tmp / "one-repo"
        commit(repo, {"jobs/tools.py": 'def run(kind):\n    """Send weekly mail."""\n    return kind\n'})
        kb.source("one", repo)
        old_extract(kb.dumps, {"one": repo})
        kb.concept("fn.tools.run", "mail")
        (repo / "tasks").mkdir()
        git(repo, "mv", "jobs/tools.py", "tasks/tools.py")
        commit(repo, {})
        old_extract(kb.dumps, {"one": repo})
        return kb

    def test_a_moved_file_is_held_until_a_person_resolves_it(self) -> None:
        kb, key = self.moved_file(), "node_concept:fn.tools.run|mail"
        first = self.applied(kb)
        self.assertEqual(
            first.held[key], "its code fn.tools.run: ambiguous: fn.one/jobs/tools.py::run, fn.one/tasks/tools.py::run"
        )
        files = kb.files()
        refused = kb.migrate(resolve={key: ["fn.one/nowhere.py::run"]})
        self.assertFalse(refused.ok)
        self.assertEqual(kb.files(), files)
        wrong_kind = kb.migrate(resolve={key: ["mod.one/tasks/tools.py"]})
        self.assertFalse(wrong_kind.ok)
        done = self.applied(kb, resolve={key: ["fn.one/tasks/tools.py::run"]})
        self.assertEqual(done.held, {})
        self.assertEqual(
            [(r["node_id"], r["confidence"]) for r in kb.rows().table("node_concept")],
            [("fn.one/tasks/tools.py::run", "heuristic")],
        )
        self.assertEqual(pending_old_ids(kb.rows(), CODE), ([], []))

    def test_resolve_path_moves_stranded_rows(self) -> None:
        kb, repo = _KB(self.tmp), self.tmp / "repo"
        commit(repo, {"jobs/tools.py": "def run(kind):\n    return kind\n"})
        kb.source("one", repo)
        self.assertEqual(kb.extract().stranded, ())
        kb.concept("fn.one/jobs/tools.py::run", "mail")
        kb.review("node_concept:fn.one/jobs/tools.py::run|mail")
        before = reviews(kb.rows(), "node_concept:fn.one/jobs/tools.py::run|mail")
        (repo / "tasks").mkdir()
        git(repo, "mv", "jobs/tools.py", "tasks/tools.py")
        commit(repo, {})
        self.assertEqual(kb.extract().stranded, ("fn.one/jobs/tools.py::run",))
        result = kb.migrate(resolve_paths=(("one", "jobs/tools.py", "tasks/tools.py"),))
        self.assertTrue(result.ok, result.errors)
        rows = kb.rows()
        self.assertEqual(
            [(r["node_id"], r["confidence"]) for r in rows.table("node_concept")],
            [("fn.one/tasks/tools.py::run", "heuristic")],
        )
        self.assertEqual(reviews(rows, "node_concept:fn.one/tasks/tools.py::run|mail"), before)
        code = sorted(n["id"] for n in rows.table("node") if n["type"] != "source_index")
        self.assertEqual(code, ["fn.one/tasks/tools.py::run", "mod.one/tasks/tools.py"])
        self.assertEqual(evidence(rows, "node:fn.one/tasks/tools.py::run"), [(1, "one", "tasks/tools.py", 1, 2)])

    def test_two_different_hand_edits_are_both_held(self) -> None:
        kb = self.two_copies("same")
        rows = kb.rows()
        for node_id, summary in (("fn.tools.purge", "first edit"), ("fn.one.tools.purge", "second edit")):
            rows.upsert("node", dict(rows.get("node", (node_id,)), summary=summary, origin="agent", confidence="heuristic"))
        kb.codec.write(kb.dumps, rows)
        result = self.applied(kb)
        self.assertEqual(result.held["node:fn.tools.purge"], "conflicting hand edits")
        self.assertEqual(result.held["node:fn.one.tools.purge"], "conflicting hand edits")
        summaries = {n["id"]: n["summary"] for n in kb.rows().table("node")}
        self.assertEqual((summaries["fn.tools.purge"], summaries["fn.one.tools.purge"]), ("first edit", "second edit"))

    def test_a_source_dropped_from_the_kb_history_holds_protected_rows(self) -> None:
        kb = self.two_copies("same")
        rows = kb.rows()
        kb.source("gone", self.tmp / "gone")
        commit(kb.dir, {})
        kb.codec.write(kb.dumps, rows.__class__({t: [r for r in kb.rows().table(t) if not (t == "source" and r["name"] == "gone")] for t in TABLE_ORDER}))
        commit(kb.dir, {})
        result = self.applied(kb)
        self.assertIn("a source this KB used before cannot be read: gone", result.held["node:fn.tools.purge"])

    def test_an_interrupted_apply_is_finished_by_running_it_again(self) -> None:
        kb = self.two_copies("refuted")
        files = kb.files()
        with mock.patch.object(kb.codec, "write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                kb.migrate()
        self.assertEqual(kb.files(), files)
        tables = [p.name for p in kb.tables()]
        self.assertEqual(len(tables), 1)
        self.applied(kb)
        self.assertEqual([p.name for p in kb.tables()], tables)
        self.assertEqual(pending_old_ids(kb.rows(), CODE), ([], []))

    def name_only_call(self) -> tuple[_KB, Path]:
        """The old rule links `x.purge()` to the only function of that name; the analyzer does not."""
        kb, repo = _KB(self.tmp), self.tmp / "repo"
        commit(repo, {"a.py": "def go(x):\n    x.purge()\n", "b.py": "def purge():\n    return 1\n"})
        kb.source("one", repo)
        old_extract(kb.dumps, {"one": repo})
        return kb, repo

    def test_an_unconfirmed_call_is_deleted_while_the_file_is_unchanged(self) -> None:
        kb, _ = self.name_only_call()
        result = self.applied(kb)
        self.assertEqual(result.deleted, ("edge:fn.a.go|calls|fn.b.purge", "evidence:edge:fn.a.go|calls|fn.b.purge|1"))
        rows = kb.rows()
        self.assertEqual([e for e in rows.table("edge") if e["rel"] == "calls"], [])
        self.assertEqual(evidence(rows, "edge:fn.a.go|calls|fn.b.purge"), [])
        self.assertEqual(evidence(rows, "edge:fn.one/a.py::go|calls|fn.one/b.py::purge"), [])

    def test_an_unconfirmed_call_is_only_renamed_when_the_file_changed(self) -> None:
        kb, repo = self.name_only_call()
        commit(repo, {"a.py": "def go(x):\n    x.purge()\n    return x\n"})
        result = self.applied(kb)
        self.assertEqual(result.deleted, ())
        self.assertEqual(
            evidence(kb.rows(), "edge:fn.one/a.py::go|calls|fn.one/b.py::purge"), [(1, "one", "a.py", 1, 3)]
        )

    def test_a_chunk_link_stays_when_the_chunks_own_file_moved_on(self) -> None:
        kb, _ = self.name_only_call()
        rows = kb.rows()
        chunk = {
            "chunk_id": "chk.invented", "source": "one", "parent_id": None, "text": "old",
            "locator_json": "{}", "anchor_json": "{}",
        }
        rows.upsert("chunk", chunk)
        link = {"chunk_id": "chk.invented", "node_id": "fn.a.go", "origin": "extract", "confidence": "heuristic"}
        rows.upsert("chunk_node", link)
        history = History(
            lambda *_: "go", lambda *_: {("one", "a.py", "go")}, lambda *_: False,
            lambda item: "chunk_id" not in item, list,
        )
        rekey = Rekey(rows, CODE, history)
        result = rekey.settle(rekey.carry(), set())
        self.assertEqual(
            [(r["chunk_id"], r["node_id"]) for r in result.table("chunk_node")],
            [("chk.invented", "fn.one/a.py::go")],
        )

    def test_a_review_of_a_link_to_differently_merged_content_is_not_restamped(self) -> None:
        kb, old_key = self.two_copies("changed"), "node_concept:fn.tools.purge|carts"
        kb.concept("fn.tools.purge", "carts")
        kb.review(old_key)
        kb.promote(old_key)
        stamp = sha(kb.rows(), old_key)
        result = self.applied(kb)
        key = "node_concept:fn.one/tools.py::purge|carts"
        self.assertEqual(reviews(kb.rows(), key), [(1, "pass", stamp)])
        self.assertNotEqual(sha(kb.rows(), key), stamp)
        self.assertIn(key, result.lowered)

    def test_at_the_same_time_a_refusal_counts_as_later(self) -> None:
        kb = self.two_copies("refuted")
        rows = kb.rows()
        for item in rows.table("review"):
            rows.upsert("review", dict(item, reviewed_at="2026-12-01T00:00:00+00:00"))
        kb.codec.write(kb.dumps, rows)
        self.applied(kb)
        self.assertEqual([r[:2] for r in reviews(kb.rows(), PURGE)], [(1, "pass"), (2, "refuted")])

    def test_a_reference_broken_by_the_migration_is_a_new_error(self) -> None:
        kb = self.two_copies("same")
        history = History(lambda *_: None, lambda *_: set(), lambda *_: False, lambda *_: False, list)
        rekey = Rekey(kb.rows(), CODE, history)
        result = rekey.carry()
        result.set_table("node", [n for n in result.table("node") if n["type"] == "module"])
        self.assertTrue(rekey.new_errors(result))

    def test_preview_writes_nothing(self) -> None:
        kb = self.two_copies("refuted")
        files, config = kb.files(), (kb.dir / "kb.toml").read_bytes()
        result = kb.migrate(apply=False)
        self.assertTrue(result.ok and result.applied, result.errors)
        self.assertEqual((kb.files(), (kb.dir / "kb.toml").read_bytes(), kb.tables()), (files, config, []))

    def test_a_check_that_failed_before_does_not_block_a_law_kb(self) -> None:
        kb, rules = _KB(self.tmp, "policy-docs"), self.tmp / "rules"
        rules.mkdir()
        text = "# Park rules\neffective_from: 2025-01-01\nversion: v1\n\n## 제1조 (개장)\n아침 {}시에 연다.\n"
        (rules / "park.md").write_text(text.format(9), encoding="utf-8")
        kb.source("park", rules, "law")
        kb.ingest()
        self.assertTrue(kb.extract().ok)
        kb.review("node:art.park.제1조")
        kb.promote("node:art.park.제1조")
        (rules / "park.md").write_text(text.format(7), encoding="utf-8")
        kb.ingest()
        self.assertTrue(kb.extract().ok)
        self.assertEqual(set(confirmed_problems(kb.rows())), {"node:art.park.제1조"})
        before = snapshot(kb.rows())
        self.assertEqual(self.applied(kb).applied, 0)
        self.assertEqual(snapshot(kb.rows()), before)


def _copy_of(kb: _KB, directory: Path) -> _KB:
    other = object.__new__(_KB)
    other.__dict__.update(kb.__dict__, dir=directory, dumps=str(directory / "dumps"))
    return other


class ShopExampleTest(_Case):
    """The example KB in its old form, its anchors pointed at a commit of the same example code."""

    def test_migration_keeps_reviews_and_every_correct_call(self) -> None:
        kb = _KB(self.tmp)
        shop = self.tmp / "shop"
        for folder in ("code", "docs"):
            shutil.copytree(ROOT / "examples" / "shop" / folder, shop / folder)
        commit(shop / "code", {})
        shutil.rmtree(kb.dir / "dumps")
        shutil.copytree(ROOT / "tests" / "fixtures" / "shop-0.1.0", kb.dir / "dumps")
        rows = kb.rows()
        head = git(shop / "code", "rev-parse", "HEAD")
        for table in ("evidence", "chunk"):
            for item in rows.table(table):
                anchor = json.loads(item["anchor_json"])
                if "commit" in anchor:
                    rows.upsert(table, dict(item, anchor_json=json.dumps(dict(anchor, commit=head), sort_keys=True, separators=(",", ":"))))
        for name, folder in (("shop-code", "code"), ("shop-docs", "docs")):
            rows.upsert("source", dict(rows.get("source", (name,)), location=str(shop / folder)))
        kb.codec.write(kb.dumps, rows)

        key = "node:fn.shop-code/refunds.py::check_refund_window"
        old_review = reviews(kb.rows(), "node:fn.refunds.check_refund_window")
        result = self.applied(kb)
        rows = kb.rows()
        self.assertEqual((result.deleted, result.held, result.lowered), ((), {}, ()))
        self.assertEqual(reviews(rows, key), [(1, "pass", sha(rows, key))])
        self.assertNotEqual(reviews(rows, key), old_review)
        self.assertEqual(rows.get("node", (key[5:],))["confidence"], "confirmed")
        self.assertEqual(evidence(rows, key), [(1, "shop-code", "refunds.py", 12, 14)])
        self.assertEqual(confirmed_problems(rows), {})

        def short(node_id: str) -> str:
            return node_id.split("/", 1)[1]

        calls = {(short(e["src"]), short(e["dst"])) for e in rows.table("edge") if e["rel"] == "calls"}
        self.assertEqual(
            calls,
            {
                ("coupons.py::apply_coupon", "coupons.py::get_coupon_discount"),
                ("orders.py::create_order", "orders.py::Order"),
                ("refunds.py::compute_refundable_amount", "coupons.py::apply_coupon"),
                ("refunds.py::request_refund", "refunds.py::check_refund_window"),
                ("refunds.py::request_refund", "refunds.py::compute_refundable_amount"),
                ("refunds.py::request_refund", "payments.py::refund_payment"),
            },
        )
        call = "edge:fn.shop-code/refunds.py::request_refund|calls|fn.shop-code/payments.py::refund_payment"
        self.assertEqual(evidence(rows, call), [(1, "shop-code", "refunds.py", 29, 29)])


if __name__ == "__main__":
    unittest.main()
