"""`update.py`: the steps a KB needs, only for what changed, with the same rows as the single commands."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec, passages_here, rows_here  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.store.unit import LivingChange  # noqa: E402
from gungye_wiki.adapters.vcs.dump_history import GitDumpHistory  # noqa: E402
from gungye_wiki.application.check_uc import C3, C6, C7, C8, C9, C10, CheckResult  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.application.update_uc import not_begun  # noqa: E402
from gungye_wiki.adapters.grouper.child import ChildRun  # noqa: E402
from gungye_wiki.domain.grouping import GroupingFailed  # noqa: E402
from gungye_wiki.domain.model import SIDE_SPECS  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from scripts import add_source, build, check, extract, fetch, ingest, init, refresh, review, update  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from hosted import HOST  # noqa: E402
from test_fresh_read import CODE_V1, CODE_V2, GitKBCase, commit_push, git as run_git  # noqa: E402
from test_map_kb import API, WEB, KbCase, git, run  # noqa: E402
from test_map_write import CLOCK, PACK, commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402
from tests.hashes import read_of, sha_of  # noqa: E402
from tests.closed_here import CLOSES, NEVER_CLOSED, open_again, shut  # noqa: E402

SIDE_FILES = [f"{table}.sql" for table in SIDE_SPECS]
TOOL = "def rate(x):\n    return x\n\n\ndef total(x):\n    return rate(x)\n"
NOT_LINKED = ("note record {} is stored but not linked: no neighbour, no everyday words, no question. Give the same call one of "
              "--to, --from or --alone, and --say and --ask\n")
BY_FILE = """import sys
sys.path.insert(0, {root!r})
from gungye_wiki.adapters.grouper.child import answer
from gungye_wiki.domain.grouping import Group
from gungye_wiki.domain.node_id import place_of


class ByFile:
    name, version = "by-file", "1"

    def group(self, nodes, edges):
        files = {{}}
        for n in nodes:
            files.setdefault(place_of(n.id)[2], []).append(n.id)
        return [Group(f, f, tuple(ids)) for f, ids in files.items() if f]


raise SystemExit(answer(lambda name: ByFile(), *sys.argv[2:5]))
"""
GUIDE = "# Guide\n\nThe window is thirty days.\n"
STEPS = ("fetch", "evidence", "ingest", "map", "extract", "group", "build", "check")


@NEEDS_PARSERS
class TestUpdate(KbCase):
    def setUp(self) -> None:
        super().setUp()
        self.states.clear()  # every language server answers
        now = FixedClock(datetime.now(timezone.utc))  # two ways to the same rows are compared, their times too
        self.enterContext(mock.patch("scripts._wiring.SystemClock", lambda: now))
        (self.root / "tool").mkdir()
        git(self.root / "tool", "init", "-b", "main")
        commit(self.root / "tool", {"rates.py": TOOL})
        (self.root / "docs").mkdir()
        (self.root / "docs" / "guide.md").write_text(GUIDE, encoding="utf-8")
        for name, *more in (("tool", "--kind", "code", "--branch", "main"), ("docs", "--kind", "doc")):
            done = run(add_source.main, name, f"../{name}", "--kb", str(self.kb), *more)
            self.assertEqual(done[0], 0, done)

    def update(self, *args: str, stop: str = "", code: int = 0) -> tuple[str, str]:
        """The run is complete when `check` is its last step; an invented KB has nothing yet for two of the checks."""
        ended, out, err = run(update.main, "--kb", str(self.kb), *args)
        done = [line[1:line.index("]")] for line in out.splitlines() if line.startswith("[") and not line.startswith("[load")]
        self.assertEqual(done, list(STEPS[: STEPS.index(stop or "check") + 1]), (out, err))
        self.assertEqual(ended, code, (out, err))
        return out, err

    def step(self, out: str, name: str) -> str:
        return next(line for line in out.splitlines() if line.startswith(f"[{name}]"))

    def stored(self, kb: Path) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (kb / "dumps").glob("*.sql")}

    def same_as_single_commands(self, before: Path) -> None:
        for command in (fetch, refresh, ingest, map_cli, extract, build):
            done = run(command.main, "--kb", str(before))
            self.assertEqual(done[0], 0, (command.__name__, done))
        self.assertEqual(self.stored(self.kb), self.stored(before))

    def copy(self, name: str) -> Path:
        return Path(shutil.copytree(self.kb, self.root / name))

    def test_a_new_kb_and_then_nothing_to_do(self) -> None:
        before = self.copy("single")
        self.update()
        self.same_as_single_commands(before)
        started, files = len(self.started), {p: p.stat().st_mtime_ns for p in [*(self.kb / "dumps").iterdir(), self.kb / "kb.db"]}
        with mock.patch("scripts.update.ingest_sources", side_effect=AssertionError), \
                mock.patch("scripts.update.extract_sources", side_effect=AssertionError), \
                mock.patch("scripts.update.refresh_evidence", side_effect=AssertionError), \
                mock.patch("scripts.update.build_kb", side_effect=AssertionError):
            out, _ = self.update()
        self.assertIn("to read again: none", self.step(out, "fetch"))
        self.assertEqual({p: p.stat().st_mtime_ns for p in files}, files)
        self.assertFalse([s for s in self.started[started:] if s.account])  # no language server was started

    def begun(self, name: str) -> tuple[str, str]:
        """The line of one check, when it is called alone and in an update."""
        alone = next(x for x in run(check.main, "--kb", str(self.kb))[1].splitlines() if name in x)
        return alone, next(x for x in run(update.main, "--kb", str(self.kb))[1].splitlines() if name in x)

    def test_what_has_not_begun_is_not_yet_and_never_ok(self) -> None:
        out, _ = self.update()
        self.assertRegex(self.step(out, "check"), r"^\[check\] NOT YET, .*2 check\(s\) had nothing to check")
        for name, step in ((C9, "promote.py"), (C10, "record.py concept_rel")):
            alone, here = self.begun(name)
            self.assertTrue(here.startswith(f"NOT YET: {name}, nothing was checked here; "), here)
            self.assertIn(step, here)
            self.assertEqual(alone, here)
        self.assertEqual(run(check.main, "--kb", str(self.kb))[0], 0)

    def records(self) -> GitDumpHistory:
        return GitDumpHistory(Path(self.dumps))

    def test_what_the_history_of_the_kb_had_is_lost_and_not_new(self) -> None:
        self.update()
        git(self.kb, "init", "-b", "main")
        (self.kb / ".gitignore").write_text(".state\nkb.db*\n", encoding="utf-8")
        commit(self.kb, {})
        self.assertIn("NOT YET", self.update()[0])
        codec = WikiCodec()
        new = codec.read(self.dumps)
        relation = {"src": "partial_refund", "rel": "isA", "dst": "payment", "evidence": "", "confidence": "heuristic"}
        review_row = {"row_key": "concept:payment", "round": 1, "verdict": "pass", "row_sha256": "0" * 64, "reason": "read it",
                      "reviewer_checklist_version": "2", "reviewed_at": "2026-01-05T00:00:00+00:00"}
        for lost, other, tables in ((C10, C9, {"concept_rel": [relation]}), (C9, C10, {"review": [review_row]})):
            with self.subTest(lost):
                rows = new.copy()
                for table, held in tables.items():
                    rows.set_table(table, held)
                codec.write(self.dumps, rows)
                commit(self.kb, {})
                codec.write(self.dumps, new)
                commit(self.kb, {})
                out, _ = self.update(code=1)
                self.assertIn(f"FAIL {lost} empty input", out)
                self.assertIn(f"NOT YET: {other}", out)
                code, alone, _ = run(check.main, "--kb", str(self.kb))
                self.assertEqual(code, 1)
                self.assertIn(f"FAIL {lost} empty input", alone)
                git(self.kb, "reset", "-q", "--hard", "HEAD~2")
        self.assertIn("NOT YET", self.update()[0])

    def test_without_a_repository_the_rows_themselves_tell_of_a_loss(self) -> None:
        self.update()
        kept = WikiCodec().read(self.dumps)
        empty = [CheckResult(name, False, "empty input", empty=True) for name in (C3, C6, C7, C8, C9, C10)]
        bare = kept.copy()
        for table in ("evidence", "review", "concept_rel", "edge"):
            bare.set_table(table, [])
        fact = next(n for n in kept.table("node") if n["type"] == "function")
        for grade, waits in (("heuristic", {C3, C6, C7, C8, C9, C10}), ("tool-checked", {C9, C10}), ("confirmed", {C10})):
            with self.subTest(grade):
                rows = bare.copy()
                rows.set_table("node", [{**fact, "confidence": grade}])
                self.assertEqual(set(not_begun(rows, empty, self.records())), waits)
        rows.set_table("node", [])
        self.assertEqual(set(not_begun(rows, empty, self.records(), timed=["concept_rel:a|isA|b"])), {C3, C6, C7, C8, C9})

    def test_what_was_lost_is_a_failure(self) -> None:
        self.update()
        codec = WikiCodec()
        kept = codec.read(self.dumps)
        empty = {name: CheckResult(name, False, "empty input", empty=True) for name in (C9, C10)}
        key = row_key_for_row("node", next(n for n in kept.table("node") if n["type"] == "function"))
        for verdict, waits in (("unresolved", {C9, C10}), ("pass", {C10})):
            with self.subTest(verdict):
                codec.write(self.dumps, kept)
                done = run(review.main, "add", "--row-key", key, *read_of(self.kb, key), "--verdict", verdict, "--reason", "read it", "--kb", str(self.kb))
                self.assertEqual(done[0], 0, done)
                self.assertEqual(set(not_begun(codec.read(self.dumps), empty.values(), self.records())), waits)
                out, _ = self.update(code=0 if C9 in waits else 1)
                self.assertEqual({name for name in (C9, C10) if f"NOT YET: {name}" in out}, waits)
        self.assertIn(f"FAIL {C9} no fact is confirmed now", out)  # a review that passed is there, and no confirmed row
        self.assertNotIn(f"FAIL {C10}", out)  # beside a failure, what has not begun is still no failure
        self.assertRegex(self.step(out, "check"), "exit 1")
        rows = kept.copy()
        rows.set_table("concept_rel", [{"src": "a", "rel": "synonym", "dst": "b", "evidence": "", "confidence": "heuristic"}])
        self.assertEqual(set(not_begun(rows, empty.values(), self.records())), {C9})  # relations, but no isA among them
        self.assertEqual(set(not_begun(rows, [empty[C9]], self.records())), {C9})
        self.assertEqual(
            set(not_begun(kept, [*empty.values(), CheckResult("C7_evidence_current", False, "x")], self.records())), {C9, C10})
        self.assertEqual(not_begun(kept, [CheckResult(C10, False, "cycle: a")], self.records()), {})
        self.assertEqual(not_begun(kept, [CheckResult("C3_inputs_present", False, "empty input", empty=True)], self.records()), {})

    def test_each_kind_of_change(self) -> None:
        self.update()
        tool, web, docs = self.root / "tool", self.root / "web", self.root / "docs" / "guide.md"

        def remove() -> None:
            git(tool, "rm", "-q", "more.py")
            git(tool, "commit", "-qm", "x")

        def by_hand() -> None:
            row = {"id": "mod.window", "type": "module", "label": "w", "summary": "", "attrs_json": '{"path": "w"}'}
            self.assertEqual(self.record("node", row, "", "--evidence", "docs:guide.md:Other")[2], NOT_LINKED.format("mod.window"))

        for name, change, read in (
            ("python", lambda: commit(tool, {"rates.py": TOOL + "\n\ndef late(x):\n    return total(x)\n"}), {"tool"}),
            ("a file more", lambda: commit(tool, {"more.py": "def more():\n    return 1\n"}), {"tool"}),
            ("a file less", remove, {"tool"}),
            ("typescript", lambda: commit(web, {"src/orders.ts": "// moved\n" + WEB}), {"web"}),
            ("a document", lambda: docs.write_text(GUIDE.replace("thirty", "forty"), encoding="utf-8"), {"docs"}),
            ("two at once", lambda: (commit(tool, {"rates.py": TOOL}), docs.write_text("# Other\n\nText.\n", encoding="utf-8")), {"tool", "docs"}),
            ("a fact written by hand", by_hand, {"docs"}),
        ):
            with self.subTest(name):
                change()
                before = self.copy(f"single-{name}")
                out, _ = self.update()
                again = self.step(out, "fetch").partition("to read again: ")[2]
                self.assertEqual(set(again.split(", ")) - {"none"}, read)
                if "tool" in read:
                    self.assertIn(f"read {', '.join(sorted(read))}: ", self.step(out, "extract"))
                self.same_as_single_commands(before)

    def test_each_step_sees_what_the_one_before_stored(self) -> None:
        self.update()
        commit(self.root / "tool", {"rates.py": TOOL + "\n\ndef late(x):\n    return total(x)\n"})
        self.update()
        rows = rows_here(self.kb)
        late = "fn.tool/rates.py::late"
        chunks = {c["chunk_id"] for c in rows.table("chunk") if "def late" in c["text"]}
        self.assertTrue(chunks)  # extract links the pieces that this run's ingest made
        self.assertIn(late, {c["node_id"] for c in rows.table("chunk_node") if c["chunk_id"] in chunks})
        self.assertIn("calls", json.loads(rows.get("node", ("idx.tool/",))["attrs_json"])["methods"])  # and knows this run's map
        self.assertFalse(run(build.main, "--kb", str(self.kb))[0])
        self.assertIn("ok C4_store_fresh", self.update()[0])

    def test_rows_of_another_command_after_the_build_are_no_fault(self) -> None:
        self.update()
        guide = self.root / "docs" / "guide.md"
        real, others = update.check_results, ["one.md", "two.md"]

        def meanwhile(*args, **named):
            if others:
                (self.root / "docs" / others.pop()).write_text("# More\n\nWritten by somebody else.\n", encoding="utf-8")
                self.assertEqual(run(ingest.main, "--kb", str(self.kb))[0], 0)
            return real(*args, **named)

        guide.write_text(GUIDE + "\n\n## Late\n\nA late passage.\n", encoding="utf-8")
        with mock.patch.object(update, "check_results", meanwhile):
            out, _ = self.update()
        self.assertEqual(out.count("another command stored rows after the build"), 2, out)
        self.assertIn("ok C4_store_fresh", out)

    def test_rows_that_came_another_way_are_read_again(self) -> None:
        self.update()
        codec = WikiCodec()
        rows = codec.read(self.dumps)
        rows.set_table("chunk", [c for c in rows.table("chunk") if c["source"] != "docs"])  # as a merge may leave them
        rows.set_table("chunk_node", [])
        codec.write(self.dumps, rows)
        out, _ = self.update()
        self.assertIn("docs", self.step(out, "fetch"))
        self.assertTrue([c for c in self.rows().table("chunk") if c["source"] == "docs"])

    def failed(self, out: str) -> dict[str, str]:
        """What the last lines name: "source (step)" -> the rest."""
        lines = out.partition("NOT UP TO DATE")[2].splitlines()[1:]
        return dict(line.strip().split(": ", 1) for line in lines)

    def test_a_missing_server_holds_up_only_what_needs_it(self) -> None:
        self.update()
        self.bind()
        self.update()
        before, links = self.copy("single"), self.edges("requests")
        self.assertTrue(links)  # from web to api
        commit(self.root / "api", {"src/main/java/Orders.java": API.replace("one(", "single(")})
        commit(self.root / "web", {"src/orders.ts": "// moved\n" + WEB})
        commit(self.root / "tool", {"rates.py": TOOL + "# x\n\n\ndef late():\n    return 1\n"})
        self.states["java"] = "missing"
        out, _ = self.update(code=1)
        self.assertIn("FAILED", self.step(out, "map"))
        failed = self.failed(out)
        self.assertEqual(set(failed), {"api (map)", "web (map)"})
        self.assertRegex(failed["api (map)"], r"\| more: uv run --extra map --extra ddl scripts/map.py --kb \S+ --source api$")
        self.assertIn("lead to api, which could not be read", failed["web (map)"])
        self.assertEqual(self.edges("requests"), links)  # nothing is lost because a server is away
        self.assertIsNotNone(self.rows().get("node", ("fn.tool/rates.py::late",)))
        self.assertIn("ok C4_store_fresh", out)
        self.assertRegex(out, r"C15_sources_indexed.*api")  # the old rows are not shown as new
        self.states.clear()
        out, _ = self.update()
        self.assertIn("to read again: api, web", self.step(out, "fetch"))
        self.assertEqual(self.failed(out), {})
        self.same_as_single_commands(before)

    def test_a_server_source_that_is_away_costs_no_link(self) -> None:
        self.update()
        self.bind()
        self.update()
        links, stored = self.edges("requests"), self.stored(self.kb)
        self.assertTrue(links)
        (self.root / "api").rename(self.root / "away")
        out, _ = self.update(code=4)
        self.assertEqual(set(self.failed(out)), {"api (fetch)"})  # web did not change: nothing to say about it
        self.assertEqual(self.stored(self.kb), stored)
        commit(self.root / "web", {"src/orders.ts": "// moved\n" + WEB})
        out, _ = self.update(code=4)
        self.assertEqual(set(self.failed(out)), {"api (fetch)", "web (map)"})
        self.assertEqual(self.edges("requests"), links)
        (self.root / "away").rename(self.root / "api")
        out, _ = self.update()
        self.assertEqual((self.failed(out), set(self.edges("requests"))), ({}, set(links)))

    def test_a_refused_piece_is_named_until_it_is_gone(self) -> None:
        self.update()
        guide, token = self.root / "docs" / "guide.md", "ghp_" + "a1B2" * 9
        guide.write_text(GUIDE + f"\n# Key\n\nUse {token} here.\n\n# More\n\nNew text.\n", encoding="utf-8")
        commit(self.root / "tool", {"rates.py": TOOL + "\n\ndef late():\n    return 1\n"})
        for _ in range(2):  # it is not taken for read the second time
            out, err = self.update(code=1)
            self.assertEqual(set(self.failed(out)), {"docs (ingest)"})
            self.assertIn("guide.md:", self.failed(out)["docs (ingest)"])
            self.assertNotIn(token, out + err + str(self.stored(self.kb)))
            self.assertIn("docs", self.step(out, "fetch"))
        self.assertIn("New text.", {c["text"] for c in rows_here(self.kb).table("chunk")})
        self.assertIsNotNone(self.rows().get("node", ("fn.tool/rates.py::late",)))
        guide.write_text(GUIDE, encoding="utf-8")
        self.assertNotIn("NOT UP TO DATE", self.update()[0])
        self.assertIn("to read again: none", self.update()[0])

    @unittest.skipUnless(CLOSES, NEVER_CLOSED)
    def test_an_unreadable_file_keeps_its_pieces(self) -> None:
        more = self.root / "docs" / "more.md"
        more.write_text("# More\n\nOne.\n", encoding="utf-8")
        self.update()
        guide = self.root / "docs" / "guide.md"
        shut(guide)
        self.addCleanup(open_again, guide)
        more.write_text("# More\n\nTwo.\n", encoding="utf-8")
        out, _ = self.update(code=1)
        self.assertIn("guide.md cannot be read", self.failed(out)["docs (ingest)"])
        texts = {c["text"] for c in rows_here(self.kb).table("chunk") if c["source"] == "docs"}
        self.assertEqual(texts, {"The window is thirty days.", "Two."})
        open_again(guide)
        self.assertNotIn("NOT UP TO DATE", self.update()[0])

    def test_a_source_that_is_away_and_one_that_breaks_a_step(self) -> None:
        self.update()
        (self.root / "docs").rename(self.root / "away")
        commit(self.root / "tool", {"rates.py": TOOL + "\n\ndef late():\n    return 1\n"})
        commit(self.root / "shop", {"routes/web.php": "<?php\n"})
        real = update.extract_sources

        def extract_sources(*args, source_filter, **more):
            if "shop" in source_filter:
                raise RuntimeError("cannot be parsed")
            return real(*args, source_filter=source_filter, **more)

        with mock.patch.object(update, "extract_sources", extract_sources):
            out, _ = self.update(code=4)
        self.assertEqual(set(self.failed(out)), {"docs (fetch)", "shop (extract)"})
        self.assertIn("FAIL C7_evidence_current source 'docs' was not checked", out)
        self.assertTrue([c for c in self.rows().table("chunk") if c["source"] == "docs"])
        self.assertIsNotNone(self.rows().get("node", ("fn.tool/rates.py::late",)))
        (self.root / "away").rename(self.root / "docs")
        out, _ = self.update()
        self.assertIn("to read again: docs, shop", self.step(out, "fetch"))

    def test_groups_are_calculated_when_the_rows_changed(self) -> None:
        self.assertIn("not needed", self.step(self.update()[0], "group"))
        self.name_grouper("by-file")
        script = self.root / "by_file.py"
        script.write_text(BY_FILE.format(root=str(ROOT)), encoding="utf-8")
        real, runs = ChildRun, []

        class Counted(real):
            def __init__(self, _script, name, seconds):
                super().__init__(script, name, seconds)

            def __call__(self, nodes, edges, seed=0):
                runs.append(len(nodes))
                return super().__call__(nodes, edges, seed)

        with mock.patch.object(update, "ChildRun", Counted), mock.patch.object(update, "make_grouper"):
            out, _ = self.update()
            self.assertIn("by-file@1: groups=", self.step(out, "group"))
            self.assertIn("ok C21_groups", out)
            before, runs[:] = self.stored(self.kb), []
            out, _ = self.update()
            self.assertIn("are current", self.step(out, "group"))
            self.assertIn("to read again: none", self.step(out, "fetch"))
            self.assertEqual((runs, self.stored(self.kb)), ([0], before))
            held = lambda: {e["dst"] for e in self.rows().table("edge") if e["rel"] == "groups"}  # noqa: E731
            one = "fn.api/src/main/java/Orders.java::Orders.one(Long)"
            self.assertIn(one, held())
            commit(self.root / "api", {"src/main/java/Orders.java": API.replace(" one(", " single(")})
            self.update()
            self.assertIn(one.replace("::Orders.one", "::Orders.single"), held())
            self.assertNotIn(one, held())
            script.write_text(BY_FILE.format(root=str(ROOT)).replace('"by-file", "1"', '"by-file", "2"'), encoding="utf-8")
            self.assertIn("by-file@2", self.step(self.update()[0], "group"))

    def test_a_grouping_that_fails_holds_up_nothing(self) -> None:
        self.update()
        before = self.stored(self.kb)
        self.name_grouper("by-table")
        for said, trouble in {
            "exit 9": lambda *a, **k: mock.Mock(side_effect=GroupingFailed("'by-table' ended with exit 9")),
            "longer than 0.01 s": lambda script, name, seconds: ChildRun(script, name, 0.01),
        }.items():
            with self.subTest(said), mock.patch.object(update, "ChildRun", trouble):
                out, _ = self.update(code=1)
                self.assertIn(said, self.failed(out)["the KB (group)"])
                self.assertIn("scripts/group.py --kb", out)
                self.assertEqual(self.stored(self.kb), before)
        self.name_grouper("of-another-computer")
        out, _ = self.update()  # the algorithm of a teammate: all the rest is done
        self.assertIn("WARN the groups were not calculated anew: unknown grouper adapter", out)
        self.assertNotIn("NOT UP TO DATE", out)
        self.assertEqual(self.stored(self.kb), before)
        self.name_grouper("none")
        self.assertIn("to read again: none", self.step(self.update()[0], "fetch"))  # no source was at fault

    def name_grouper(self, name: str) -> None:
        config = self.kb / "kb.toml"
        lines = [x for x in config.read_text(encoding="utf-8").splitlines() if not x.startswith("grouper")]
        config.write_text("\n".join([f'grouper = "{name}"', *lines]) + "\n", encoding="utf-8")

    def test_a_kb_that_is_not_sound_stops_the_run(self) -> None:
        self.update()
        before = self.stored(self.kb)
        commit(self.root / "tool", {"rates.py": TOOL + "\n\ndef late():\n    return 1\n"})
        with mock.patch.object(LivingChange, "keep", side_effect=ValueError("row does not survive a dump round trip")):
            out, err = self.update(stop="evidence", code=1)
        self.assertIn("STOPPED at evidence: the KB itself is not sound. Stored: fetch. Not run: ingest, map", err)
        self.assertEqual(self.stored(self.kb), before)
        with mock.patch.object(update, "build_kb", side_effect=OSError("disk full")):
            self.assertIn("STOPPED at build", self.update(stop="build", code=1)[1])
        self.assertIn("tool", self.step(self.update()[0], "fetch"))  # nothing was taken for done

    def test_a_kb_cannot_bring_its_own_word_that_nothing_changed(self) -> None:
        self.update()
        kept = [p for p in (self.root / "cache").rglob("*.json") if '"docs":' in p.read_text(encoding="utf-8")]
        self.assertTrue(kept)
        self.assertFalse([p for p in self.kb.rglob("*") if p.is_file() and p.name == "update.json"])
        (self.root / "docs" / "guide.md").write_text("# Guide\n\nChanged.\n", encoding="utf-8")
        for path in kept:  # what an earlier version read from here, and what this one keeps elsewhere
            shutil.copy(path, self.kb / ".state" / "update.json")
            shutil.copy(path, self.kb / ".state" / path.name)
        self.assertIn("docs", self.step(self.update()[0], "fetch"))
        self.assertIn("Changed.", {c["text"] for c in rows_here(self.kb).table("chunk")})
        self.kb = self.copy("elsewhere")  # the same KB in another place is another KB
        self.dumps = str(self.kb / "dumps")
        self.assertIn("to read again: api, docs, shop, tool, web", self.step(self.update()[0], "fetch"))

    def test_what_a_person_or_a_review_said_stays(self) -> None:
        self.update()
        keys = [f"node:fn.tool/rates.py::{name}" for name in ("rate", "total")]
        for key in keys:
            self.assertTrue(add_review_verdict(WikiCodec(), CLOCK, self.dumps, PACK, faults_of, row_key=key, expected_sha256=sha_of(self.dumps, key), verdict="pass", reason="x").ok)
            self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, key).ok)
        own = {"id": "mod.own", "type": "module", "label": "Own", "summary": "mine", "attrs_json": '{"path": "own"}', "origin": "owner"}
        self.assertEqual(self.record("node", own, "", "--evidence", "docs:guide.md:Guide")[2], NOT_LINKED.format("mod.own"))
        reviews, mine = self.rows().table("review"), self.rows().get("node", ("mod.own",))
        commit(self.root / "tool", {"rates.py": TOOL.replace("return x\n", "return x + 1\n")})
        out, _ = self.update()
        rows = self.rows()
        self.assertEqual([rows.get("node", (k[5:],))["confidence"] for k in keys], ["heuristic", "confirmed"])
        self.assertIn(f"no longer confirmed, its text changed: {keys[0]}", out)
        self.assertEqual((rows.table("review"), rows.get("node", ("mod.own",))), (reviews, mine))
        self.assertRegex(out.splitlines()[-1], r"^left for a person or a model: open gaps \d+ \(\d+ a model may fill\), unreviewed rows \d+, stale evidence \d+$")

    def test_only_a_kb_with_a_map_gets_one(self) -> None:
        done = run(add_source.main, "tool", "../tool", "--kb", str(self.kb), "--kind", "code", "--branch", "main")
        self.assertEqual(done[0], 0, done)
        codec, rows = WikiCodec(), self.rows()
        rows.set_table("source", [s for s in rows.table("source") if s["name"] in ("tool", "docs")])
        codec.write(self.dumps, rows)
        self.assertIn("not needed", self.step(self.update()[0], "map"))
        self.map()  # someone asks for one: from now on it is kept up to date
        commit(self.root / "tool", {"rates.py": "# moved\n" + TOOL})
        self.assertIn("tool has one", self.step(self.update()[0], "map"))
        self.assertIn("--no-map", self.step(self.update("--no-map")[0], "map"))

    def test_parsers_are_fetched_only_for_a_map_and_only_once(self) -> None:
        again = mock.Mock(return_value=mock.Mock(returncode=7))
        with mock.patch.object(update.importlib.util, "find_spec", lambda name: None), \
                mock.patch.object(update, "on_path", lambda name: "uv"), \
                mock.patch.object(update, "subprocess", mock.Mock(run=again)):
            self.assertEqual(run(update.main, "--kb", str(self.kb))[0], 7)
            command = again.call_args.args[0]
            self.assertEqual((command[:2], command[-2:]), (["uv", "run"], ["--kb", str(self.kb)]))
            with mock.patch.dict(update.os.environ, {update._AGAIN: "1"}):
                code, out, _ = run(update.main, "--kb", str(self.kb))
            self.assertEqual((code, again.call_count), (1, 1))
            self.assertIn("parsers are missing", self.failed(out)["the KB (map)"])  # and the other steps ran

    def test_a_kb_without_sources(self) -> None:
        WikiCodec().write(self.dumps, WikiCodec().read(self.dumps).empty())
        self.assertIn("STOPPED at fetch: the KB itself is not sound. Stored: nothing", self.update(stop="fetch", code=1)[1])


class TestUnitsOfTheCodec(unittest.TestCase):
    def test_a_failing_unit_is_the_codecs_fault_and_the_block_is_not(self) -> None:
        sound = update.SoundCodec(WikiCodec())
        with tempfile.TemporaryDirectory() as tmp:
            dumps = str(Path(tmp) / "dumps")
            with self.assertRaises(update.Unsound):
                with sound.look(dumps, "no_such_table"):
                    pass
            with self.assertRaises(update.Unsound):
                with sound.look(dumps, "source") as unit:
                    unit.find("source", kind="code")  # no index on it
            for opened in (sound.look(dumps), sound.change(dumps)):
                with self.assertRaises(KeyError):
                    with opened:
                        raise KeyError("of the caller")


class TestBeginnings(unittest.TestCase):
    """A KB of documents, of code, and of a folder that gives nothing: the first update of each."""

    def begin(self, name: str, kind: str, files: dict[str, str]) -> tuple[Path, int, str]:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(tmp / "cache"), GUNGYE_WIKI_CONFIG_DIR=str(tmp / "settings")))
        source = tmp / name
        source.mkdir()
        git(source, "init", "-b", "main")
        commit(source, files)
        kb = tmp / "wiki" / "kb"
        for main, args in ((init.main, ("--pack", "packs/code-repo")), (add_source.main, (name, str(source), "--kind", kind))):
            done = run(main, *args, "--kb", str(kb))
            self.assertEqual(done[0], 0, done)
        return kb, *self.again(kb)

    def again(self, kb: Path) -> tuple[int, str]:
        code, out, err = run(update.main, "--kb", str(kb), "--no-map")
        return code, out + err

    def test_documents_only(self) -> None:
        kb, code, out = self.begin("rules", "doc", {"a.md": "# Rules\n\n## Return\n\nTwo weeks.\n"})
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)
        for name in (C9, C10):
            self.assertIn(f"NOT YET: {name}", out)
        self.assertEqual(run(check.main, "--kb", str(kb))[0], 0)
        git(kb.parent, "init", "-b", "main")
        (kb / ".gitignore").write_text(".state\nkb.db*\n", encoding="utf-8")
        codec, dumps = WikiCodec(), str(kb / "dumps")
        new = codec.read(dumps)
        self.assertEqual([n["id"] for n in new.table("node")], ["document.rules/a.md"])
        for table in ("node", "evidence"):
            new.set_table(table, [])
        rows = new.copy()
        rows.set_table("evidence", [{"row_key": "concept:x", "seq": 1, "kind": "doc", "source": "rules", "locator_json": "{}", "anchor_json": "{}"}])
        rows.set_table("concept", [*rows.table("concept"), {"key": "x", "phrase": "x", "confidence": "heuristic"}])
        for state in (rows, new):  # there was evidence once
            codec.write(dumps, state)
            commit(kb.parent, {})
        code, out, _ = run(check.main, "--kb", str(kb))
        self.assertEqual(code, 1, out)
        for name in ("C3_inputs_present", "C7_evidence_current", "C8_evidence_servable"):
            self.assertIn(f"FAIL {name} empty input", out)

    def test_code_only(self) -> None:
        _, code, out = self.begin("app", "code", {"a.py": "def go():\n    return 1\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("ok C3_inputs_present", out)

    def test_a_source_that_gives_nothing_fails(self) -> None:
        for name, kind, said in (("pictures", "doc", "chunks=0 from pictures"), ("tool", "code", "nodes=0 from tool")):
            with self.subTest(name):
                _, code, out = self.begin(name, kind, {"a.bin": "x"})
                self.assertEqual(code, 1, out)
                self.assertRegex(out, f"FAIL C3_inputs_present .*{said}")
                self.assertNotIn("ok C6_referential_integrity", out)


class TestOrigin(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.tmp / "cache")))
        config = self.kb / "kb.toml"  # with a cache: without one everything is read each time
        config.write_text(config.read_text(encoding="utf-8").replace('cache = "null"\n', ""), encoding="utf-8")

    def run_update(self) -> str:
        cp = self.cli("update")
        self.assertIn("[check]", cp.stdout, cp.stderr)
        return cp.stdout

    def said(self) -> str:
        """What the SQL files say, and the passages with the texts that this computer has beside them."""
        return self.dumps() + passages_here(self.kb)

    def test_it_reads_what_was_pushed_and_goes_on_without_one_origin(self) -> None:
        self.register()
        notes = self.tmp / "notes"
        notes.mkdir()
        (notes / "a.md").write_text("# A\n\nFirst.\n", encoding="utf-8")
        self.ok("add_source", "notes", str(notes), "--kind", "doc")
        self.run_update()
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        self.assertIn("to read again: app", self.run_update())
        self.assertIn("amount - 1", self.said())
        self.assertIn("to read again: none", self.run_update())
        run_git(self.user, "remote", "set-url", "origin", f"{HOST}gone.git")
        (self.user / "code" / "app.py").write_text("def only_local():\n    return 0\n", encoding="utf-8")
        (notes / "a.md").write_text("# A\n\nSecond.\n", encoding="utf-8")
        cp = self.cli("update")
        self.assertEqual(cp.returncode, 4, cp.stderr)
        self.assertIn("to read again: notes\n", cp.stdout)
        for name in ("app", "guide"):
            self.assertRegex(cp.stdout, rf"\n  {name} \(fetch\): not checked, its latest state could not be read: .*fetch.py")
            self.assertIn(f"source '{name}' was not checked", cp.stdout)
        self.assertIn("Second.", self.said())
        self.assertIn("amount - 1", self.said())  # kept
        self.assertNotIn("only_local", self.said() + cp.stdout)  # local content never stands in
        self.assertEqual(self.cli("answer", "First").returncode, 4)  # nobody is told that this is fresh
        self.assert_no_leftovers()
        run_git(self.user, "remote", "set-url", "origin", f"{HOST}remote.git")
        self.assertIn("to read again: app, guide", self.run_update())

    def test_a_rewritten_history_is_read_again(self) -> None:
        self.register()
        self.run_update()
        run_git(self.author, "commit", "-q", "--amend", "-m", "the same files, another commit")
        run_git(self.author, "push", "-qf", "origin", "HEAD:main")
        tip = run_git(self.author, "rev-parse", "HEAD")
        self.assertIn("app", self.run_update().partition("to read again: ")[2].splitlines()[0])
        self.assertIn(tip, self.said())
        self.assertIn(CODE_V1.splitlines()[0], self.said())
        self.assertIn("to read again: none", self.run_update())


if __name__ == "__main__":
    unittest.main()
