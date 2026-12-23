"""`migrate.py --times`: a KB of the older format gets the times that its git history tells exactly."""

from __future__ import annotations

import ast
import contextlib
import io
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.gateway import init_kb  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.row_time import COMMIT_DATE, SINCE, precision, times_of  # noqa: E402
from kagkit.domain.source_date import EXACT, UNKNOWN  # noqa: E402
from scripts import migrate  # noqa: E402
from scripts._wiring import make_codec  # noqa: E402
from test_record_dates import key, node, proof  # noqa: E402
from test_source_dates import git  # noqa: E402

DAY = "{}T03:00:00Z"  # noon in the zone of the commits


class TimesMigrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "core.autocrlf", "false")
        self.kb = self.repo / "kb"
        self.init("sqldump-2")
        self.commit("2020-01-01")

    def init(self, name: str) -> None:
        init_kb(
            LocalFS(ROOT), TomlPackLoader(), make_codec(name), FixedClock(datetime(2020, 1, 1, tzinfo=timezone.utc)),
            kb_dir=str(self.kb), pack_rel="packs/code-repo", pack_abs=str(ROOT / "packs" / "code-repo"), codec_name=name,
        )

    def write(self, nodes: list[dict], evidence: list[dict], day: str = "", codec: str = "sqldump-2", kb: Path | None = None) -> None:
        dumps = str((kb or self.kb) / "dumps")
        writer = make_codec(codec, clock=FixedClock(datetime(2026, 5, 1, tzinfo=timezone.utc)))
        rows = writer.read(dumps)
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", nodes)
        rows.set_table("evidence", evidence)
        writer.write(dumps, rows)
        if day:
            self.commit(day)

    def commit(self, day: str) -> None:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", day, at=f"{day}T12:00:00+09:00")

    def three_rows(self) -> None:
        """`a` changed once, `b` did not; `c` is no longer there."""
        self.write([node(), node("b"), node("c")], [proof(), proof("b")], "2021-01-01")
        self.write([node(summary="two"), node("b", confidence="confirmed")], [proof(), proof("b", commit="c2")], "2022-01-01")

    def migrate(self, *more: str, kb: Path | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = migrate.main(["--times", "--kb", str(kb or self.kb), *more])
        return code, out.getvalue()

    def files(self, kb: Path | None = None) -> dict[str, bytes]:
        kb = kb or self.kb
        return {p.name: p.read_bytes() for p in [kb / "kb.toml", *(kb / "dumps").iterdir()]}

    def told(self, name: str, kb: Path | None = None) -> tuple:
        state = make_codec("sqldump-3").load(str((kb or self.kb) / "dumps"))
        line = times_of(state.rows, state.times).get(key(name), {})
        return line.get("created_at"), line.get("updated_at")

    def test_the_commits_tell_when_a_row_came_and_changed(self) -> None:
        self.three_rows()
        before = self.files()
        code, said = self.migrate()
        self.assertEqual((code, self.files()), (0, before), said)
        self.assertIn("preview migrate --times both=2 one=0", said)
        code, said = self.migrate("--apply")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.told("a"), (DAY.format("2021-01-01"), DAY.format("2022-01-01")))
        self.assertEqual(self.told("b"), (DAY.format("2021-01-01"), DAY.format("2021-01-01")))
        after = self.files()
        self.assertEqual({n for n in after if after[n] != before.get(n)}, {"kb.toml", "row_time.sql", ".gitattributes"})
        self.assertIn(b'codec = "sqldump-3"', after["kb.toml"])
        self.assertIn(b"row_time.sql merge=union", after[".gitattributes"])

        code, said = self.migrate("--apply")
        self.assertEqual((code, self.files()), (0, after), said)
        self.assertIn("nothing to do", said)

    def test_two_computers_write_the_same_bytes(self) -> None:
        self.three_rows()
        other = self.repo.parent / "other"
        git(self.repo.parent, "-c", "core.autocrlf=false", "clone", "-q", "--no-local", self.repo.as_uri(), str(other))
        git(other, "remote", "set-url", "origin", "https://example.invalid/kb.git")
        for kb in (self.kb, other / "kb"):
            code, said = self.migrate("--apply", kb=kb)
            self.assertEqual(code, 0, said)
        self.assertEqual(self.files(), self.files(other / "kb"))

    def test_a_date_of_a_commit_is_told_from_a_time(self) -> None:
        self.three_rows()
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.write([node(summary="two"), node("b"), node("d")], [proof(), proof("b")], codec="sqldump-3")
        times = make_codec("sqldump-3").load(str(self.kb / "dumps")).times
        self.assertIn(SINCE, times)
        self.assertEqual(self.told("d"), ("2026-05-01T00:00:00Z",) * 2)
        self.assertEqual([precision(at, times) for at in (self.told("a")[1], self.told("d")[1], None)], [COMMIT_DATE, EXACT, UNKNOWN])

    def test_what_was_there_when_the_history_began_has_no_date(self) -> None:
        git(self.repo, "checkout", "-q", "--orphan", "again")
        self.write([node()], [proof()], "2021-01-01")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.assertEqual(self.told("a"), (None, DAY.format("2022-01-01")))

    def test_a_shallow_clone_and_no_history_give_no_date_and_say_so(self) -> None:
        self.three_rows()
        shallow = self.repo.parent / "shallow"
        git(self.repo.parent, "clone", "-q", "--depth", "1", self.repo.as_uri(), str(shallow))
        git(shallow, "remote", "set-url", "origin", "https://example.invalid/kb.git")
        code, said = self.migrate("--apply", kb=shallow / "kb")
        self.assertEqual((code, self.told("a", shallow / "kb")), (0, (None, None)), said)
        self.assertIn("--unshallow", said)
        code, said = self.migrate("--apply", "--unknown")
        self.assertEqual((code, self.told("a")), (0, (None, None)), said)
        self.assertIn("both=0 one=0", said)

    def test_it_stops_before_dumps_that_are_not_committed(self) -> None:
        self.three_rows()
        self.write([node(summary="three"), node("b")], [proof(), proof("b")])
        before = self.files()
        code, said = self.migrate("--apply")
        self.assertEqual((code, self.files()), (1, before))
        self.assertIn("commit them first", said)

    def test_a_kb_of_the_first_format_moves_its_ids_first(self) -> None:
        config = self.kb / "kb.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('"sqldump-2"', '"sqldump"'), encoding="utf-8")
        code, said = self.migrate("--apply")
        self.assertEqual(code, 1)
        self.assertIn("--ids --apply", said)

    def test_the_rules_for_git_attributes_that_are_there_stay(self) -> None:
        own = self.kb / "dumps" / ".gitattributes"
        own.write_text("*.sql text eol=lf\n", encoding="utf-8")
        self.commit("2021-01-01")
        self.assertEqual(self.migrate("--apply")[0], 0)
        self.assertEqual(own.read_text(encoding="utf-8").splitlines()[:2], ["*.sql text eol=lf", "row_time.sql merge=union"])

    def test_nobody_else_hands_times_to_the_codec(self) -> None:
        callers = set()
        for path in [*(ROOT / "kagkit").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]:
            for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "begin_times":
                    callers.add(path.relative_to(ROOT).as_posix())
        self.assertEqual(callers, {"kagkit/application/times_uc.py"})
        self.assertFalse(hasattr(Rows.empty(), "times"))


if __name__ == "__main__":
    unittest.main()
