"""`update.py`: the steps a KB needs, only for what changed, with the same rows as the single commands."""

from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from scripts import add_source, build, extract, fetch, ingest, refresh, update  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from hosted import HOST  # noqa: E402
from test_fresh_read import CODE_V1, CODE_V2, GitKBCase, commit_push, git as run_git  # noqa: E402
from test_map_kb import API, WEB, KbCase, git, run  # noqa: E402
from test_map_write import CLOCK, PACK, commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

TOOL = "def rate(x):\n    return x\n\n\ndef total(x):\n    return rate(x)\n"
GUIDE = "# Guide\n\nThe window is thirty days.\n"
STEPS = ("fetch", "evidence", "ingest", "map", "extract", "build", "check")


@NEEDS_PARSERS
class TestUpdate(KbCase):
    def setUp(self) -> None:
        super().setUp()
        self.states.clear()  # every language server answers
        (self.root / "tool").mkdir()
        git(self.root / "tool", "init", "-b", "main")
        commit(self.root / "tool", {"rates.py": TOOL})
        (self.root / "docs").mkdir()
        (self.root / "docs" / "guide.md").write_text(GUIDE, encoding="utf-8")
        for name, *more in (("tool", "--kind", "code", "--branch", "main"), ("docs", "--kind", "doc")):
            done = run(add_source.main, name, f"../{name}", "--kb", str(self.kb), *more)
            self.assertEqual(done[0], 0, done)

    def update(self, *args: str, stop: str = "") -> tuple[str, str]:
        """An invented KB has checks that no new KB passes: the run is complete when `check` is its last step."""
        code, out, err = run(update.main, "--kb", str(self.kb), *args)
        done = [line[1:line.index("]")] for line in out.splitlines() if line.startswith("[") and not line.startswith("[load")]
        self.assertEqual(done, list(STEPS[: STEPS.index(stop or "check") + 1]), (out, err))
        self.assertEqual(code, 1, (out, err))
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

    def test_each_kind_of_change(self) -> None:
        self.update()
        tool, web, docs = self.root / "tool", self.root / "web", self.root / "docs" / "guide.md"

        def remove() -> None:
            git(tool, "rm", "-q", "more.py")
            git(tool, "commit", "-qm", "x")

        def by_hand() -> None:
            row = {"id": "mod.window", "type": "module", "label": "w", "summary": "", "attrs_json": '{"path": "w"}'}
            self.assertEqual(self.record("node", row)[2], "")

        for name, change, read in (
            ("python", lambda: commit(tool, {"rates.py": TOOL + "\n\ndef late(x):\n    return total(x)\n"}), {"tool"}),
            ("a file more", lambda: commit(tool, {"more.py": "def more():\n    return 1\n"}), {"tool"}),
            ("a file less", remove, {"tool"}),
            ("typescript", lambda: commit(web, {"src/orders.ts": "// moved\n" + WEB}), {"web"}),
            ("a document", lambda: docs.write_text(GUIDE.replace("thirty", "forty"), encoding="utf-8"), {"docs"}),
            ("two at once", lambda: (commit(tool, {"rates.py": TOOL}), docs.write_text("# Other\n\nText.\n", encoding="utf-8")), {"tool", "docs"}),
            ("a fact written by hand", by_hand, set()),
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
        rows = self.rows()
        late = "fn.tool/rates.py::late"
        chunks = {c["chunk_id"] for c in rows.table("chunk") if "def late" in c["text"]}
        self.assertTrue(chunks)  # extract links the pieces that this run's ingest made
        self.assertIn(late, {c["node_id"] for c in rows.table("chunk_node") if c["chunk_id"] in chunks})
        self.assertIn("calls", json.loads(rows.get("node", ("idx.tool/",))["attrs_json"])["methods"])  # and knows this run's map
        self.assertFalse(run(build.main, "--kb", str(self.kb))[0])
        self.assertIn("ok C4_store_fresh", self.update()[0])

    def test_rows_that_came_another_way_are_read_again(self) -> None:
        self.update()
        codec = SqlDumpCodec()
        rows = codec.read(self.dumps)
        rows.set_table("chunk", [c for c in rows.table("chunk") if c["source"] != "docs"])  # as a merge may leave them
        rows.set_table("chunk_node", [])
        codec.write(self.dumps, rows)
        out, _ = self.update()
        self.assertIn("docs", self.step(out, "fetch"))
        self.assertTrue([c for c in self.rows().table("chunk") if c["source"] == "docs"])

    def test_it_stops_at_the_first_failure_and_goes_on(self) -> None:
        self.update()
        before = self.copy("single")
        commit(self.root / "api", {"src/main/java/Orders.java": API.replace("one(", "single(")})
        commit(self.root / "tool", {"rates.py": TOOL + "# x\n\n\ndef late():\n    return 1\n"})
        self.states["java"] = "missing"
        out, err = self.update(stop="map")
        self.assertIn("exit 1", self.step(out, "map"))
        self.assertIn("STOPPED at map. Stored: fetch, evidence, ingest", err)
        self.assertIn("Not run: extract, build, check", err)
        self.states.clear()
        out, _ = self.update()
        self.assertIn("to read again: api, tool", self.step(out, "fetch"))
        self.same_as_single_commands(before)

    def test_what_a_person_or_a_review_said_stays(self) -> None:
        self.update()
        keys = [f"node:fn.tool/rates.py::{name}" for name in ("rate", "total")]
        for key in keys:
            self.assertTrue(add_review_verdict(SqlDumpCodec(), CLOCK, self.dumps, PACK, row_key=key, verdict="pass", reason="x").ok)
            self.assertTrue(promote_row(SqlDumpCodec(), self.dumps, PACK, key).ok)
        own = {"id": "mod.own", "type": "module", "label": "Own", "summary": "mine", "attrs_json": '{"path": "own"}', "origin": "owner"}
        self.assertEqual(self.record("node", own)[2], "")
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
        codec, rows = SqlDumpCodec(), self.rows()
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
                mock.patch.object(update, "shutil", mock.Mock(which=lambda name: "uv")), \
                mock.patch.object(update, "subprocess", mock.Mock(run=again)):
            self.assertEqual(run(update.main, "--kb", str(self.kb))[0], 7)
            command = again.call_args.args[0]
            self.assertEqual((command[:2], command[-2:]), (["uv", "run"], ["--kb", str(self.kb)]))
            with mock.patch.dict(update.os.environ, {update._AGAIN: "1"}):
                code, _, err = run(update.main, "--kb", str(self.kb))
            self.assertEqual((code, "parsers are missing" in err, again.call_count), (1, True, 1))

    def test_a_kb_without_sources(self) -> None:
        SqlDumpCodec().write(self.dumps, SqlDumpCodec().read(self.dumps).empty())
        self.assertIn("STOPPED at fetch. Stored: nothing", self.update(stop="fetch")[1])


class TestOrigin(GitKBCase):
    def run_update(self) -> str:
        cp = self.cli("update")
        self.assertIn("[check]", cp.stdout, cp.stderr)
        return cp.stdout

    def test_it_reads_what_was_pushed_and_stops_without_origin(self) -> None:
        self.register()
        self.run_update()
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        self.assertIn("to read again: app", self.run_update())
        self.assertIn("amount - 1", self.dumps())
        self.assertIn("to read again: none", self.run_update())
        before = self.dumps()
        run_git(self.user, "remote", "set-url", "origin", f"{HOST}gone.git")
        cp = self.cli("update")
        self.assertEqual((cp.returncode, "FAIL update" in cp.stderr, self.dumps()), (4, True, before))
        self.assert_no_leftovers()

    def test_a_rewritten_history_is_read_again(self) -> None:
        self.register()
        self.run_update()
        run_git(self.author, "commit", "-q", "--amend", "-m", "the same files, another commit")
        run_git(self.author, "push", "-qf", "origin", "HEAD:main")
        tip = run_git(self.author, "rev-parse", "HEAD")
        self.assertIn("app", self.run_update().partition("to read again: ")[2].splitlines()[0])
        self.assertIn(tip, self.dumps())
        self.assertIn(CODE_V1.splitlines()[0], self.dumps())
        self.assertIn("to read again: none", self.run_update())


if __name__ == "__main__":
    unittest.main()
