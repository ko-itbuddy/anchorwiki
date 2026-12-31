"""Upgrading a KB with the old ids whose rows about Java were written by hand: what is held, and choosing."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (str(ROOT), str(ROOT / "tests")):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import tests  # noqa: E402, F401 - settings of its own
from test_id_migration import _KB, CODE, _Case, commit, git, snapshot  # noqa: E402

from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application.check_uc import run_checks  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.application.migrate_uc import IdMigration, new_table, migrate_ids, still_held  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, SIDE_SPECS  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.row_time import evidence_by_key, said_by, times_of  # noqa: E402
from scripts import migrate as migrate_cli  # noqa: E402
from scripts._wiring import (  # noqa: E402
    make_code_analyzers,
    make_definition_reader,
    make_evidence_adapters,
    make_vcs_by_kind,
)
from tests.living_codec import WikiCodec, plant_rows, whole_state, write_rows  # noqa: E402

SERVICE = (
    "package order;\npublic class OrderService {\n    @Deprecated\n    public void place(String id) {\n"
    "        new Notifier().send(id);\n    }\n}\n"
)
NOTIFIER = "package order;\npublic class Notifier {\n    public void send(String id) { }\n}\n"
PLACE, SEND = "fn.OrderService.place", "fn.Notifier.send"
NEW_PLACE, NEW_SEND = "fn.api/src/OrderService.java::OrderService.place(String)", "fn.api/src/Notifier.java::Notifier.send(String)"
CALL = f"edge:{PLACE}|calls|{SEND}"
NEW_CALL = f"edge:{NEW_PLACE}|calls|{NEW_SEND}"


class _Java(_KB):
    @command_scope()
    def migrate(self, *, apply: bool = True, reader: object = None, **options: object) -> IdMigration:
        vcs = make_vcs_by_kind()["code"]
        return migrate_ids(
            self.fs, self.fs, self.codec, self.pack, vcs, vcs,
            make_evidence_adapters(self.dir)["code"], make_code_analyzers(self.pack), faults_of,
            kb_dir=str(self.dir), dump_dir=self.dumps, apply=apply,
            definitions=reader or make_definition_reader(), **options,
        )

    def write(self, table: str, row: dict, key: str, source: str, path: str, line: int) -> None:
        """A row as a program with the old ids lets an agent write it."""
        rows = self.rows()
        rows.upsert(table, row)
        sha = git(self.root / source, "rev-parse", "HEAD").strip()
        rows.upsert("evidence", {
            "row_key": key, "seq": 1, "kind": "code", "source": source,
            "locator_json": json.dumps({"line": line, "line_end": line, "path": path}, sort_keys=True, separators=(",", ":")),
            "anchor_json": json.dumps({"commit": sha, "sha256": "0" * 64}, sort_keys=True, separators=(",", ":")),
        })
        write_rows(self.codec, self.dumps, rows)

    def function(self, node_id: str, path: str, line: int, source: str = "api") -> None:
        name = node_id.rsplit(".", 1)[-1]
        self.write("node", {
            "id": node_id, "type": "function", "label": name, "summary": f"what {name} does",
            "attrs_json": json.dumps({"path": path, "symbol": name}, sort_keys=True, separators=(",", ":")),
            "origin": "agent", "confidence": "heuristic",
        }, f"node:{node_id}", source, path, line)

    def call(self, src: str, dst: str, path: str, line: int, source: str = "api") -> None:
        row = {"src": src, "rel": "calls", "dst": dst, "origin": "agent", "confidence": "heuristic"}
        self.write("edge", row, f"edge:{src}|calls|{dst}", source, path, line)

    def ids(self) -> set[str]:
        return {str(n["id"]) for n in self.rows().table("node") if n["type"] == "function"}

    def calls(self) -> set[str]:
        return {f"edge:{e['src']}|{e['rel']}|{e['dst']}" for e in self.rows().table("edge") if e["rel"] == "calls"}


class TestUpgradeChoices(_Case):
    def java(self, *, twice: bool = False) -> _Java:
        """One Java source, two functions and the call between them; `twice`: a second source like it."""
        kb = _Java(self.tmp)
        for name in ("api", "old-api") if twice else ("api",):
            commit(self.tmp / name, {"src/OrderService.java": SERVICE, "src/Notifier.java": NOTIFIER})
            kb.source(name, self.tmp / name)
        kb.function(PLACE, "src/OrderService.java", 4)
        kb.function(SEND, "src/Notifier.java", 3)
        kb.call(PLACE, SEND, "src/OrderService.java", 5)
        return kb

    def held(self, kb: _Java) -> list[str]:
        return still_held(kb.fs, str(kb.dir), kb.rows(), CODE)

    def test_the_one_definition_at_the_recorded_place_moves_by_itself(self) -> None:
        kb = self.java()
        done = self.applied(kb)
        self.assertEqual(done.held, {})
        self.assertEqual((kb.ids(), kb.calls()), ({NEW_PLACE, NEW_SEND}, {NEW_CALL}))
        attrs = json.loads(kb.rows().get("node", (NEW_PLACE,))["attrs_json"])
        self.assertEqual(attrs, {"path": "src/OrderService.java", "symbol": "OrderService.place(String)"})

    def test_two_that_fit_are_offered_and_never_picked(self) -> None:
        kb = self.java(twice=True)
        held = self.applied(kb).held
        self.assertEqual(set(held), {f"node:{PLACE}", f"node:{SEND}", CALL})
        self.assertEqual(held[f"node:{SEND}"], f"ambiguous: {NEW_SEND}, {NEW_SEND.replace('.api/', '.old-api/')}")
        self.assertEqual(
            held[CALL], f"its start {PLACE}: held itself, choose there; its end {SEND}: held itself, choose there"
        )

    def test_a_relation_follows_the_choices_of_the_same_command(self) -> None:
        kb = self.java(twice=True)
        done = self.applied(kb, resolve={f"node:{PLACE}": [NEW_PLACE], f"node:{SEND}": [NEW_SEND]})
        self.assertEqual(done.held, {})
        self.assertEqual((kb.ids(), kb.calls()), ({NEW_PLACE, NEW_SEND}, {NEW_CALL}))

    def test_choosing_later_brings_nothing_back_as_held(self) -> None:
        kb = self.java(twice=True)
        self.assertEqual(len(kb.migrate().held), 3)
        self.assertEqual(len(self.held(kb)), 3)
        first = kb.migrate(resolve={f"node:{PLACE}": [NEW_PLACE]})
        self.assertEqual(set(first.held), {f"node:{SEND}", CALL})
        self.assertEqual(self.held(kb), sorted(first.held))
        between = snapshot(kb.rows())
        again = kb.migrate()  # the copy of `place` that the held call needs is no row to choose for
        self.assertEqual((set(again.held), again.applied, snapshot(kb.rows())), (set(first.held), 0, between))
        kb.review(f"node:{NEW_PLACE}")
        kb.promote(f"node:{NEW_PLACE}")
        last = self.applied(kb, resolve={f"node:{SEND}": [NEW_SEND]})
        self.assertEqual((last.held, self.held(kb)), ({}, []))
        self.assertEqual((kb.ids(), kb.calls()), ({NEW_PLACE, NEW_SEND}, {NEW_CALL}))
        self.assertEqual(kb.rows().get("node", (NEW_PLACE,))["confidence"], "confirmed")  # not judged anew

    def test_a_copy_that_was_changed_since_is_a_row_again(self) -> None:
        kb = self.java(twice=True)
        kb.migrate(resolve={f"node:{PLACE}": [NEW_PLACE]})
        rows = kb.rows()
        rows.upsert("node", dict(rows.get("node", (PLACE,)), summary="a person wrote more"))
        write_rows(kb.codec, kb.dumps, rows)
        self.assertIn(f"node:{PLACE}", kb.migrate(apply=False).held)

    def test_a_relation_recorded_anew_and_confirmed_keeps_its_standing(self) -> None:
        kb = self.java(twice=True)
        kb.migrate(resolve={f"node:{PLACE}": [NEW_PLACE]})
        kb.function(NEW_SEND, "src/Notifier.java", 3)
        kb.call(NEW_PLACE, NEW_SEND, "src/OrderService.java", 5)
        kb.review(NEW_CALL)
        kb.promote(NEW_CALL)
        self.assertEqual(self.applied(kb, resolve={f"node:{SEND}": [NEW_SEND]}).held, {})
        self.assertEqual(kb.rows().get("edge", (NEW_PLACE, "calls", NEW_SEND))["confidence"], "confirmed")
        self.assertEqual(kb.calls(), {NEW_CALL})

    def test_a_confirmed_row_that_was_chosen_for_is_listed_as_lowered(self) -> None:
        kb = self.java(twice=True)
        for key in (f"node:{PLACE}", f"node:{SEND}", CALL):
            kb.review(key)
            kb.promote(key)
        done = self.applied(kb, resolve={f"node:{PLACE}": [NEW_PLACE], f"node:{SEND}": [NEW_SEND]})
        self.assertEqual(done.lowered, tuple(sorted((f"node:{NEW_PLACE}", f"node:{NEW_SEND}", NEW_CALL))))
        self.assertEqual([r["row_key"] for r in kb.rows().table("review") if r["row_key"] == NEW_CALL], [NEW_CALL])

    def test_a_file_no_reader_knows_is_held_with_the_form(self) -> None:
        kb = self.java()
        commit(self.tmp / "api", {"src/tool.go": "func run() {}\n"})
        kb.function("fn.tool.run", "src/tool.go", 1)
        self.assertEqual(
            kb.migrate(apply=False).held["node:fn.tool.run"],
            "definition-not-found: the new id looks like fn.api/src/tool.go::<full name of run>",
        )

    def test_a_machine_made_end_says_which_end_is_open(self) -> None:
        """Tools made both functions, so neither has a line of its own; only the relation is held."""
        kb = self.reused_ids()
        rows = kb.rows()
        first = next(e for e in rows.table("evidence") if e["row_key"] == "node:fn.tools.purge")
        rows.upsert("node", {
            "id": "rule.keep", "type": "function", "label": "keep", "summary": "", "attrs_json": "{}",
            "origin": "agent", "confidence": "heuristic",
        })
        rows.upsert("edge", {**rows.table("edge")[0], "src": "rule.keep", "rel": "calls", "dst": "fn.tools.purge",
                             "origin": "agent", "confidence": "heuristic"})
        for key in ("node:rule.keep", "edge:rule.keep|calls|fn.tools.purge"):
            rows.upsert("evidence", dict(first, row_key=key))
        write_rows(kb.codec, kb.dumps, rows)
        key = "edge:rule.keep|calls|fn.tools.purge"
        held = kb.migrate(apply=False).held
        self.assertNotIn("node:fn.tools.purge", held)
        self.assertEqual(
            held[key], "its end fn.tools.purge: ambiguous: fn.alpha/tools.py::purge, fn.beta/tools.py::purge"
        )
        done = kb.migrate(apply=False, resolve={key: ["fn.beta/tools.py::purge"]})
        self.assertNotIn(key, done.held)

    def test_a_wrong_line_offers_the_ids_and_a_wrong_name_the_form(self) -> None:
        kb = self.java()
        kb.function(PLACE, "src/OrderService.java", 1)
        kb.function("fn.OrderService.gone", "src/OrderService.java", 4)
        held = kb.migrate(apply=False).held
        self.assertEqual(held[f"node:{PLACE}"], f"definition-not-found at the recorded line: choose from {NEW_PLACE}")
        self.assertEqual(
            held["node:fn.OrderService.gone"],
            "definition-not-found: the new id looks like fn.api/src/OrderService.java::<full name of gone>",
        )

    def test_without_the_parsers_the_command_and_the_form_are_named(self) -> None:
        kb, reader = self.java(), make_definition_reader()
        with mock.patch.object(type(reader), "missing", lambda _: "uv run --extra map"):
            held = kb.migrate(apply=False, reader=reader).held
        self.assertEqual(
            held[f"node:{PLACE}"],
            "definition-not-looked-up: start this command with `uv run --extra map` to see the ids; "
            "the new id looks like fn.api/src/OrderService.java::<full name of place>",
        )

    def test_a_python_row_is_not_made_ambiguous_by_java(self) -> None:
        """The old rule gives no id to Java code, so a tool's row cannot mean it."""
        kb = self.reused_ids()
        kb.__class__ = _Java
        commit(self.tmp / "api", {"tools.java": "class tools {\n    void purge() { }\n}\n"})
        kb.source("api", self.tmp / "api")
        self.assertNotIn(".java", str(kb.migrate(apply=False).held))

    def test_one_number_everywhere_and_a_preview_writes_nothing(self) -> None:
        kb = self.java(twice=True)
        before = {p: p.read_bytes() for p in kb.dir.rglob("*") if p.is_file()}

        def run(*options: str) -> str:
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                self.assertEqual(migrate_cli.main(["--ids", "--kb", str(kb.dir), *options]), 0)
            return shown.getvalue()

        with mock.patch.object(migrate_cli, "load_kb_context", lambda *a, **k: _context(kb)):
            text = run()
            self.assertEqual({p: p.read_bytes() for p in kb.dir.rglob("*") if p.is_file()}, before)
            self.assertEqual(text.count("\nheld: ") + text.startswith("held: "), 3)
            self.assertIn(" held=3\n", text)
            run("--apply")
        c2 = next(r for r in run_checks(
            fs=kb.fs, codec=kb.codec, store=None, pack=kb.pack, check_rows=faults_of, kb_dir=str(kb.dir), dump_dir=kb.dumps,
        ) if r.name == "C2_migrations")
        self.assertEqual((c2.ok, c2.detail), (True, "1 (held=3: rows that wait for a choice)"))


class TestTablesTellTheirOrder(_Case):
    def test_each_names_those_before_it_and_a_way_back_hides_none(self) -> None:
        folder = self.tmp / "tables"
        folder.mkdir()
        fs = LocalFS(ROOT)
        names = []
        for fingerprint in ("aa", "bb", "aa", "bb"):  # there, back, and both again: the dumps are the same as before
            path, after = new_table(fs, str(folder), fingerprint)
            self.assertEqual(after, sorted(names))
            fs.write_json(path, {"after": after})
            names.append(Path(path).name)
        self.assertEqual(names, ["id-migration-aa.json", "id-migration-bb.json", "id-migration-aa-2.json", "id-migration-bb-2.json"])
        # The dumps were taken back from git and the same run made again: nothing came after it.
        self.assertEqual(Path(new_table(fs, str(folder), "bb")[0]).name, "id-migration-bb-2.json")

    def test_a_run_writes_it(self) -> None:
        kb = TestUpgradeChoices.java(self)  # type: ignore[arg-type]
        (kb.dir / "id-migration-00.json").write_text("{}", encoding="utf-8")  # of a program that did not say it
        self.assertTrue(kb.migrate().ok)
        told = {p.name: json.loads(p.read_text(encoding="utf-8")).get("after") for p in kb.dir.glob("id-migration-*.json")}
        self.assertEqual(told.pop("id-migration-00.json"), None)
        self.assertEqual(list(told.values()), [["id-migration-00.json"]])


class TestTimesGoAlong(_Case):
    """In a KB with times, rows that a merge brought under old ids keep theirs when they move."""

    EARLY, LATE = "2026-01-02T03:04:05Z", "2026-02-02T03:04:05Z"

    def kb(self) -> _Java:
        kb = TestUpgradeChoices.java(self)  # type: ignore[arg-type]
        kb.codec = WikiCodec(clock=FixedClock(datetime(2026, 5, 1, tzinfo=timezone.utc)))
        return kb

    def stamped(self, kb: _Java, at: dict[str, str]) -> None:
        head = ", ".join(f'"{c}"' for c in SIDE_SPECS["row_time"][0])
        rows = kb.rows()
        cites = evidence_by_key(rows)
        said = {k: said_by(t, r, cites.get(k, ())) for t in ("node", "edge") for r in rows.table(t) for k in [row_key_for_row(t, r)]}
        Path(kb.dumps, "row_time.sql").write_text("".join(
            f"""INSERT INTO "row_time" ({head}) VALUES ('{key}', '{when}', '{when}', '{said[key]}');\n""" for key, when in sorted(at.items())
        ), encoding="utf-8")

    def times(self, kb: _Java) -> dict[str, tuple[str, str]]:
        state = whole_state(kb.codec, kb.dumps)
        found = times_of(state.rows, state.times)
        return {k: (t["created_at"], t["updated_at"]) for k, t in found.items() if k.startswith(("node:fn", "edge:fn"))}

    def test_ids(self) -> None:
        kb = self.kb()
        self.stamped(kb, {f"node:{PLACE}": self.EARLY, f"node:{SEND}": self.LATE, CALL: self.LATE})
        done = kb.migrate()
        self.assertEqual((done.ok, done.held), (True, {}), done.errors)
        self.assertEqual(self.times(kb), {
            f"node:{NEW_PLACE}": (self.EARLY, self.EARLY), f"node:{NEW_SEND}": (self.LATE, self.LATE), NEW_CALL: (self.LATE, self.LATE),
        })
        self.assertIn(f'codec = "{DEFAULT_FORMAT}"', (kb.dir / "kb.toml").read_text(encoding="utf-8"))
        rows = kb.rows()  # another branch still has the call under its old name
        rows.set_table("edge", [dict(e, src=PLACE) for e in rows.table("edge")])
        rows.set_table("evidence", [dict(e, row_key=e["row_key"].replace(NEW_CALL, f"edge:{PLACE}|calls|{NEW_SEND}")) for e in rows.table("evidence")])
        plant_rows(kb.dumps, rows)
        self.stamped(kb, {f"node:{NEW_PLACE}": self.EARLY, f"node:{NEW_SEND}": self.EARLY, f"edge:{PLACE}|calls|{NEW_SEND}": self.LATE})
        done = kb.migrate()
        self.assertTrue(done.ok, done.errors)
        self.assertEqual(self.times(kb)[NEW_CALL], (self.LATE, self.LATE))

    def test_a_moved_file(self) -> None:
        kb = self.kb()
        self.assertTrue(kb.migrate().ok)
        self.stamped(kb, {f"node:{NEW_PLACE}": self.EARLY, f"node:{NEW_SEND}": self.LATE, NEW_CALL: self.EARLY})
        moved = NEW_SEND.replace("src/", "lib/")
        kb.function(moved, "lib/Notifier.java", 3)  # as extraction or the map draws it after the move
        done = kb.migrate(resolve_paths=(("api", "src/Notifier.java", "lib/Notifier.java"),))
        self.assertTrue(done.ok, done.errors)
        self.assertEqual(self.times(kb), {
            f"node:{NEW_PLACE}": (self.EARLY, self.EARLY),
            f"node:{moved}": (self.LATE, "2026-05-01T00:00:00Z"),
            f"edge:{NEW_PLACE}|calls|{moved}": (self.EARLY, self.EARLY),
        })


def _context(kb: _Java) -> object:
    return mock.Mock(fs=kb.fs, codec=kb.codec, pack=kb.pack, check_rows=faults_of, kb_dir=kb.dir, dump_dir=Path(kb.dumps))


if __name__ == "__main__":
    unittest.main()
