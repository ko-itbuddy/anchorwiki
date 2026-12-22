"""The times of rows: lines beside the rows, which git joins and nobody can hand in."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import read_apart  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.gateway import init_kb  # noqa: E402
from kagkit.domain.model import DUMP_FORMATS, SIDE_SPECS, TABLE_SPECS, Rows  # noqa: E402
from kagkit.domain.row_time import as_text  # noqa: E402
from scripts._wiring import make_codec  # noqa: E402

EARLY, LATE = "2026-01-02T03:04:05Z", "2026-01-02T03:09:00Z"


def line(key: str, created: str | None = EARLY, updated: str | None = EARLY, reason: str | None = None) -> str:
    said = ["NULL" if v is None else f"'{v}'" for v in (key, created, updated, None, None, reason, None)]
    columns = ", ".join(f'"{c}"' for c in SIDE_SPECS["row_time"][0])
    return f'INSERT INTO "row_time" ({columns}) VALUES ({", ".join(said)});\n'


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.codec = make_codec("sqldump-3")
        self.kb = self.tmp / "kb"
        self.init(self.kb, "sqldump-3")
        self.dumps = self.kb / "dumps"
        self.times = self.dumps / "row_time.sql"

    def init(self, kb: Path, name: str) -> None:
        init_kb(
            LocalFS(ROOT), TomlPackLoader(), make_codec(name), FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc)),
            kb_dir=str(kb), pack_rel="packs/code-repo", pack_abs=str(ROOT / "packs" / "code-repo"), codec_name=name,
        )

    def stamp(self, *lines: str) -> None:
        self.times.write_text("".join(lines), encoding="utf-8", newline="\n")


class TestLinesBesideTheRows(_Case):
    def test_they_are_read_apart_from_the_rows_in_any_order(self) -> None:
        self.stamp(line("node:b"), line("node:a"), line("node:a", LATE, LATE), line("node:c", None, None))
        state = self.codec.load(str(self.dumps))
        self.assertEqual([t["row_key"] for t in state.times], ["node:b", "node:a", "node:a", "node:c"])
        self.assertEqual((state.times[3]["created_at"], state.format_errors), (None, []))
        self.assertFalse(set(SIDE_SPECS) & {*TABLE_SPECS, *state.rows.to_dict(), *read_apart(self.kb)})

    def test_nobody_can_hand_one_to_a_write(self) -> None:
        for table in SIDE_SPECS:
            with self.assertRaisesRegex(ValueError, "unknown table"):
                Rows.empty().upsert(table, dict.fromkeys(SIDE_SPECS[table][0]))
            with self.assertRaisesRegex(ValueError, "unknown table"):
                Rows({table: []})

    def test_a_write_of_rows_leaves_them_as_they_are(self) -> None:
        self.stamp(line("node:b"), line("node:a"))
        before = self.times.read_bytes()
        rows = self.codec.read(str(self.dumps))
        rows.upsert("concept", {"key": "k", "phrase": "p", "confidence": "heuristic"})
        self.codec.write(str(self.dumps), rows)
        self.assertEqual(self.times.read_bytes(), before)
        self.assertEqual(self.codec.read(str(self.dumps)).to_dict(), rows.to_dict())

    def test_they_count_for_the_fingerprint(self) -> None:
        bare = self.codec.fingerprint(str(self.dumps))
        self.stamp(line("node:a"))
        self.assertNotEqual(self.codec.fingerprint(str(self.dumps)), bare)
        self.assertEqual(self.codec.load(str(self.dumps)).fingerprint, self.codec.fingerprint(str(self.dumps)))

    def test_what_is_no_time_is_named_by_place_and_never_repeated(self) -> None:
        for wrong in ("2026-01-02T03:04:05+09:00", "2026-01-02T03:04:05.5Z", "2026-02-30T03:04:05Z", "2026-01-02", "private words"):
            self.stamp(line("node:a"), line("node:b", wrong))
            with self.assertRaisesRegex(ValueError, r"row_time\.sql:2: created_at is no time like") as caught:
                self.codec.read(str(self.dumps))
            self.assertNotIn(wrong, str(caught.exception))
            self.assertTrue(any("row_time.sql:2" in e for e in self.codec.check_format(str(self.dumps))))
        self.stamp(line(""))
        with self.assertRaisesRegex(ValueError, "row_key must not be empty"):
            self.codec.read(str(self.dumps))
        self.stamp(line("node:a").replace('"updated_at"', '"changed_at"'))
        with self.assertRaisesRegex(ValueError, "the columns are not"):
            self.codec.read(str(self.dumps))

    def test_a_moment_is_written_in_utc_and_whole_seconds(self) -> None:
        seoul = datetime(2026, 1, 2, 12, 4, 5, 999, tzinfo=timezone(timedelta(hours=9)))
        self.assertEqual(as_text(seoul), EARLY)

    def test_an_interrupted_write_with_times_is_finished_by_this_format_only(self) -> None:
        journal = self.kb / ".state" / "dumps-journal"
        journal.mkdir(parents=True)
        (journal / "row_time.sql").write_text(line("node:a"), encoding="utf-8")
        (journal / "COMMIT").write_text("row_time.sql", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not what this program writes"):
            make_codec("sqldump-2").read(str(self.dumps))
        self.assertTrue((journal / "row_time.sql").exists())
        self.assertEqual(len(self.codec.load(str(self.dumps)).times), 1)

    def test_an_older_format_gets_none_of_it(self) -> None:
        old = self.tmp / "old"
        self.init(old, "sqldump-2")
        self.assertEqual({p.name for p in (old / "dumps").iterdir()}, {f"{t}.sql" for t in DUMP_FORMATS["sqldump-2"]})
        self.stamp(line("node:a"))
        with self.assertRaisesRegex(ValueError, "unknown dump table file: row_time.sql"):
            make_codec("sqldump-2").read(str(self.dumps))


class TestMerge(_Case):
    """Two people wrote the same row at two moments."""

    def git(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        mine = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
        return subprocess.run(["git", *mine, *args], cwd=cwd or self.kb, capture_output=True, text=True, check=False)

    def commit(self) -> None:
        self.assertEqual(self.git("add", "-A").returncode, 0)
        done = self.git("commit", "-qm", "x")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_git_keeps_the_lines_of_both_whichever_way_and_without_a_checkout(self) -> None:
        self.git("init", "-q", "-b", "one")
        self.stamp(line("node:a"), line("node:z"))
        self.commit()
        self.git("branch", "two")
        for branch, at in (("one", EARLY), ("two", LATE)):
            self.git("checkout", "-q", branch)
            self.stamp(line("node:a", updated=at), line("node:m", at, at), line("node:z"))
            if branch == "one":
                self.stamp(line("node:a"), line("node:m", at, at), line("node:z"))
            self.commit()
        told = {}
        for mine, theirs in (("one", "two"), ("two", "one")):
            self.git("checkout", "-q", "--detach", mine)
            merged = self.git("merge", "-q", "--no-edit", theirs)
            self.assertEqual(merged.returncode, 0, merged.stdout + merged.stderr)
            state = self.codec.load(str(self.dumps))
            self.assertEqual(state.format_errors, [])
            told[mine] = {tuple(t.values()) for t in state.times}
            self.assertEqual({t["created_at"] for t in state.times if t["row_key"] == "node:m"}, {EARLY, LATE})
        self.assertEqual(told["one"], told["two"])
        on_a_server = self.git("merge-tree", "--write-tree", "one", "two")
        self.assertEqual(on_a_server.returncode, 0, on_a_server.stdout + on_a_server.stderr)


if __name__ == "__main__":
    unittest.main()
