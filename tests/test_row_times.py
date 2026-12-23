"""The times of rows: lines beside the rows, which git joins and nobody can hand in."""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.folders import keep_dumps_in_git  # noqa: E402
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import read_apart  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.gateway import init_kb  # noqa: E402
from kagkit.domain.model import DUMP_FORMATS, SIDE_SPECS, TABLE_SPECS, Rows  # noqa: E402
from kagkit.domain.row_time import SINCE, as_text, said_by, settle, shown, times_of  # noqa: E402
from scripts._wiring import make_codec  # noqa: E402

EARLY, LATE = "2026-01-02T03:04:05Z", "2026-01-02T03:09:00Z"
A, B = "a" * 16, "b" * 16  # two contents


def line(key: str, created: str | None = EARLY, updated: str | None = EARLY, said: str | None = None) -> str:
    values = ["NULL" if v is None else f"'{v}'" for v in (key, created, updated, said)]
    columns = ", ".join(f'"{c}"' for c in SIDE_SPECS["row_time"][0])
    return f'INSERT INTO "row_time" ({columns}) VALUES ({", ".join(values)});\n'


class TestShown(unittest.TestCase):
    def test_a_time_is_shown_with_the_offset_of_this_computer(self) -> None:
        stored = "2026-12-23T04:05:06Z"
        self.assertRegex(shown(stored), r"^2026-12-2\d \d\d:\d\d [+-]\d\d:\d\d$")
        day, clock, offset = shown(stored).split()
        self.assertEqual(as_text(datetime.fromisoformat(f"{day}T{clock}:06{offset}")), stored)
        self.assertEqual(shown(""), "an unknown time")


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
        self.assertEqual(state.format_errors, [])
        self.assertEqual({k: [t["created_at"] for t in lines] for k, lines in state.times.items()}, {
            "node:b": [EARLY], "node:a": [EARLY, LATE], "node:c": [None],
        })
        self.assertFalse(set(SIDE_SPECS) & {*TABLE_SPECS, *state.rows.to_dict(), *read_apart(self.kb)})

    def test_nobody_can_hand_one_to_a_write(self) -> None:
        for table in SIDE_SPECS:
            with self.assertRaisesRegex(ValueError, "unknown table"):
                Rows.empty().upsert(table, dict.fromkeys(SIDE_SPECS[table][0]))
            with self.assertRaisesRegex(ValueError, "unknown table"):
                Rows({table: []})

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
        keep_dumps_in_git(self.kb)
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
        with self.assertRaisesRegex(ValueError, "row_time.sql: it belongs to the format sqldump-3 .* take this file away"):
            make_codec("sqldump-2").read(str(self.dumps))


class TestSettle(unittest.TestCase):
    def test_neither_order_nor_repeats_nor_steps_matter(self) -> None:
        dice = random.Random(7)
        moments = [None, *(f"2026-01-02T03:04:0{n}Z" for n in range(4))]
        for _ in range(3000):
            lines = [
                {"row_key": "node:a", "created_at": dice.choice(moments), "updated_at": dice.choice(moments), "said": dice.choice((A, B, None))}
                for _ in range(dice.randint(1, 5))
            ]
            whole = settle("node:a", lines, A)
            mixed = [*lines, *dice.sample(lines, dice.randint(0, len(lines)))]
            dice.shuffle(mixed)
            self.assertEqual(settle("node:a", mixed, A), whole)
            cut = dice.randint(0, len(mixed))
            self.assertEqual(settle("node:a", [settle("node:a", mixed[:cut], A), *mixed[cut:]], A), whole)

    def test_a_change_of_another_content_is_not_dated(self) -> None:
        lines = [
            {"row_key": "node:a", "created_at": LATE, "updated_at": EARLY, "said": A},
            {"row_key": "node:a", "created_at": EARLY, "updated_at": LATE, "said": B},
        ]
        found = {said: (line["created_at"], line["updated_at"]) for said in (A, B, "c" * 16) for line in [settle("node:a", lines, said)]}
        self.assertEqual(found, {A: (EARLY, EARLY), B: (EARLY, LATE), "c" * 16: (EARLY, None)})

    def test_the_hash_of_a_content_never_changes(self) -> None:
        """It lies in the dumps of every KB: when this fails, new values need a prefix, as `said_by` says."""
        row = {"id": "fn.a", "type": "function", "label": "é", "summary": "s", "attrs_json": '{"b": 1, "a": [2]}', "origin": "map", "confidence": "confirmed"}
        cites = [
            {"row_key": "node:fn.a", "seq": n, "kind": "code", "source": "s", "locator_json": '{"path": "a.py", "line": 3}', "anchor_json": anchor}
            for n, anchor in ((2, '{"commit": "c1"}'), (1, '{"commit": "c1", "sha256": "ab"}'))
        ]
        self.assertEqual(said_by("node", row, cites), "c8c0af6b43f293f7")
        self.assertEqual(said_by("node", row, reversed(cites)), "c8c0af6b43f293f7")


class _Stamped(_Case):
    START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    LATER = "2026-01-02T03:09:05Z"

    def setUp(self) -> None:
        super().setUp()
        self.clock = FixedClock(self.START)
        self.codec = make_codec("sqldump-3", clock=self.clock)
        self.write(node=[self.node("a"), self.node("b")], edge=[self.edge("a", "b")], evidence=[self.cite("node:a")])
        self.clock.set(self.START + timedelta(minutes=5))

    def node(self, key: str, **more: str) -> dict:
        return {
            "id": key, "type": "function", "label": key, "summary": "", "attrs_json": "{}", "origin": "agent",
            "confidence": "heuristic", **more,
        }

    def edge(self, src: str, dst: str) -> dict:
        return {"src": src, "rel": "calls", "dst": dst, "origin": "agent", "confidence": "heuristic"}

    def cite(self, key: str, seq: int = 1, sha: str | None = "0" * 64, commit: str = "c1", line: int = 1) -> dict:
        anchor = {"commit": commit, **({"sha256": sha} if sha else {})}
        return {
            "row_key": key, "seq": seq, "kind": "code", "source": "s",
            "locator_json": json.dumps({"path": "a.py", "line": line}), "anchor_json": json.dumps(anchor),
        }

    def write(self, moved: dict | None = None, **tables: list) -> None:
        rows = self.codec.read(str(self.dumps))
        rows.upsert("source", {
            "name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}",
        })
        for table, items in tables.items():
            rows.set_table(table, items)
        self.assertEqual(self.codec.write(str(self.dumps), rows, moved=moved), ())

    def told(self, key: str) -> tuple | None:
        state = self.codec.load(str(self.dumps))
        found = times_of(state.rows, state.times, {key}).get(key)
        return found and (found["created_at"], found["updated_at"])

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.dumps.iterdir()}


class TestStamp(_Stamped):
    """`updated_at` moves when what the row says changes, and only then."""

    def test_a_new_row_has_one_moment_for_both_and_other_rows_keep_theirs(self) -> None:
        self.write(node=[self.node("a"), self.node("b"), self.node("c")])
        self.assertEqual(self.told("node:c"), (self.LATER, self.LATER))
        for key in ("node:a", "node:b", "edge:a|calls|b", "source:s"):
            self.assertEqual(self.told(key), (EARLY, EARLY), key)

    def test_only_tables_of_facts_have_times(self) -> None:
        kinds = {key.split(":", 1)[0] for key in self.codec.load(str(self.dumps)).times}
        self.assertLessEqual({"source", "node", "edge"}, kinds)
        self.assertFalse(kinds & {"evidence", "review", "chunk", "schema_migration"})

    def test_the_same_rows_again_change_no_byte(self) -> None:
        before = self.files()
        self.write()
        self.assertEqual(self.files(), before)
        self.times.write_bytes(self.times.read_bytes() + line("node:a", said=A).encode())  # a merge left two lines
        before = self.files()
        self.write()
        self.assertEqual(self.files(), before)
        self.write(node=[self.node("a"), self.node("b"), self.node("c")])  # the next change leaves one of each
        self.assertEqual({len(lines) for lines in self.codec.load(str(self.dumps)).times.values()}, {1})
        self.assertEqual(self.told("node:a"), (EARLY, EARLY))

    def test_a_row_changed_without_a_write_has_no_date_of_change_until_the_next(self) -> None:
        path = self.dumps / "node.sql"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("'b', ''", "'b', 'by hand'"), encoding="utf-8", newline="\n")
        self.assertNotEqual(path.read_text(encoding="utf-8"), text)
        self.assertEqual(self.told("node:b"), (EARLY, None))
        self.write(node=[self.node("a"), self.node("b", summary="by hand"), self.node("c")])
        self.assertEqual(self.told("node:b"), (EARLY, None))
        self.write(node=[self.node("a"), self.node("b", summary="again"), self.node("c")])
        self.assertEqual(self.told("node:b"), (EARLY, self.LATER))

    def test_a_time_in_the_future_is_left_behind_by_the_next_change(self) -> None:
        self.times.write_text(self.times.read_text(encoding="utf-8").replace(f"'node:a', '{EARLY}', '{EARLY}'", f"'node:a', '{EARLY}', '2036-01-01T00:00:00Z'"), encoding="utf-8")
        self.assertEqual(self.told("node:a"), (EARLY, "2036-01-01T00:00:00Z"))
        self.write(node=[self.node("a", summary="new"), self.node("b")])
        self.assertEqual(self.told("node:a"), (EARLY, self.LATER))

    def test_what_counts_as_a_change(self) -> None:
        for name, changed, tables in (
            ("summary", True, {"node": [self.node("a", summary="new"), self.node("b")]}),
            ("attribute", True, {"node": [self.node("a", attrs_json='{"x":1}'), self.node("b")]}),
            ("evidence added", True, {"evidence": [self.cite("node:a"), self.cite("node:a", 2, "1" * 64)]}),
            ("the same text cited twice", True, {"evidence": [self.cite("node:a"), self.cite("node:a", 2)]}),
            ("evidence gone", True, {"evidence": []}),
            ("another text", True, {"evidence": [self.cite("node:a", sha="1" * 64)]}),
            ("no hash any more", True, {"evidence": [self.cite("node:a", sha=None)]}),
            ("confidence", False, {"node": [self.node("a", confidence="confirmed"), self.node("b")]}),
            ("origin", False, {"node": [self.node("a", origin="owner"), self.node("b")]}),
            ("anchored anew", False, {"evidence": [self.cite("node:a", commit="c2", line=9)]}),
            ("renumbered", False, {"evidence": [self.cite("node:a", 4)]}),
            ("a review", False, {"review": [{
                "row_key": "node:a", "round": 1, "verdict": "pass", "row_sha256": "0" * 64, "reason": "r",
                "reviewer_checklist_version": "1", "reviewed_at": "2026-01-02T03:09:05+00:00",
            }]}),
        ):
            kept = self.files()
            with self.subTest(name):
                self.write(**tables)
                self.assertNotEqual(self.files(), kept)
                self.assertEqual(self.told("node:a"), (EARLY, self.LATER if changed else EARLY))
                self.assertEqual(self.told("node:b"), (EARLY, EARLY))
            for file, data in kept.items():
                (self.dumps / file).write_bytes(data)

    def test_evidence_without_a_hash_changes_with_its_commit(self) -> None:
        self.write(evidence=[self.cite("node:a", sha=None)])
        self.clock.set(self.START + timedelta(hours=1))
        self.write(evidence=[self.cite("node:a", sha=None, commit="c2")])
        self.assertEqual(self.told("node:a"), (EARLY, "2026-01-02T04:04:05Z"))

    def test_a_row_that_goes_takes_its_line_along_and_comes_back_as_new(self) -> None:
        kept = self.times.read_bytes()
        self.write(node=[self.node("a")], edge=[])
        self.assertEqual((self.told("node:b"), self.told("edge:a|calls|b")), (None, None))
        self.times.write_bytes(kept)  # a merge with an older branch brings the line back, not the row
        self.write(node=[self.node("a"), self.node("b")])
        self.assertEqual(self.told("node:b"), (self.LATER, self.LATER))

    def test_unknown_times_stay_unknown_until_the_row_changes(self) -> None:
        self.stamp()
        self.write(node=[self.node("a", summary="new"), self.node("b")])
        self.assertEqual((self.told("node:a"), self.told("node:b")), ((None, self.LATER), None))

    def test_a_clock_that_was_set_back_makes_no_change_older_than_the_row(self) -> None:
        self.clock.set(self.START - timedelta(days=1))
        self.write(node=[self.node("a", summary="new"), self.node("b")])
        self.assertEqual(self.told("node:a"), (EARLY, EARLY))

    def test_the_times_go_along_with_a_new_key(self) -> None:
        self.write(node=[self.node("a"), self.node("b"), self.node("c")])
        self.clock.set(self.START + timedelta(hours=1))
        self.write(
            moved={"node:z": ["node:a", "node:c"], "edge:z|calls|b": ["edge:a|calls|b"]},
            node=[self.node("b"), self.node("z")], edge=[self.edge("z", "b")], evidence=[self.cite("node:z")],
        )
        self.assertEqual((self.told("node:z"), self.told("edge:z|calls|b")), ((EARLY, self.LATER), (EARLY, EARLY)))
        self.assertEqual((self.told("node:a"), self.told("node:c")), (None, None))

    def test_a_row_that_comes_back_has_the_times_it_is_given(self) -> None:
        rows = self.codec.read(str(self.dumps))
        for key in ("back", "dim", "new"):
            rows.upsert("node", self.node(key))
        self.codec.write(str(self.dumps), rows, restored={
            "node:back": (EARLY, LATE), "node:dim": (EARLY, None), "node:a": (LATE, LATE), "node:absent": (LATE, LATE),
        })
        self.assertEqual({k: self.told(f"node:{k}") for k in ("back", "dim", "new", "a", "absent")}, {
            "back": (EARLY, LATE), "dim": (EARLY, None), "new": (self.LATER, self.LATER), "a": (EARLY, EARLY), "absent": None,
        })

    def test_a_refused_row_gets_no_line(self) -> None:
        rows = self.codec.read(str(self.dumps))
        rows.upsert("node", self.node("leaky", summary="key ghp_" + "Ab3" * 12))
        self.assertEqual(len(self.codec.write(str(self.dumps), rows)), 1)
        self.assertIsNone(self.told("node:leaky"))

    def test_a_quote_in_a_key_is_read_back(self) -> None:
        self.write(node=[self.node("a"), self.node("b"), self.node("it's")])
        self.assertEqual(self.told("node:it's"), (self.LATER, self.LATER))

    def test_a_write_in_an_older_format_makes_no_times(self) -> None:
        old = self.tmp / "old"
        self.init(old, "sqldump-2")
        codec = make_codec("sqldump-2", clock=self.clock)
        rows = codec.read(str(old / "dumps"))
        rows.upsert("node", self.node("a"))
        codec.write(str(old / "dumps"), rows)
        self.assertEqual({p.name for p in (old / "dumps").iterdir()}, {f"{t}.sql" for t in DUMP_FORMATS["sqldump-2"]})


class TestMerge(_Stamped):
    """Two people write into clones of one KB at two moments, and git joins them."""

    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        mine = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false")
        return subprocess.run(["git", *mine, *args], cwd=self.kb, capture_output=True, text=True, encoding="utf-8", check=False)

    def commit(self, branch: str, at: datetime, **tables: list) -> None:
        self.git("checkout", "-q", "-B", branch, "base")
        self.clock.set(at)
        self.write(**tables)
        self.git("add", "-A")
        done = self.git("commit", "-qm", branch)
        self.assertEqual(done.returncode, 0, done.stderr)

    def merged_both_ways(self, one: dict, two: dict) -> dict:
        """What is told of all rows after `two`, five minutes later than `one`, met it: the same either way."""
        self.git("init", "-q", "-b", "base")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.commit("one", self.START + timedelta(minutes=5), **one)
        self.commit("two", self.START + timedelta(minutes=10), **two)
        told = []
        for mine, theirs in (("one", "two"), ("two", "one")):
            self.git("checkout", "-q", "--detach", mine)
            done = self.git("merge", "-q", "--no-edit", theirs)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            state = self.codec.load(str(self.dumps))
            self.assertEqual((state.format_errors, max(map(len, state.times.values())) > 1), ([], True))
            told.append({k: (t["created_at"], t["updated_at"]) for k, t in times_of(state.rows, state.times).items()})
            self.write(source=[{"name": "s", "kind": "code", "location": "../t", "main_branch": "main", "settings_json": "{}"}])
            state = self.codec.load(str(self.dumps))
            self.assertEqual({k: len(lines) for k, lines in state.times.items()}, dict.fromkeys([*told[-1], SINCE], 1))
            after = {k: (t["created_at"], t["updated_at"]) for k, t in times_of(state.rows, state.times).items()}
            self.assertEqual({**after, "source:s": None}, {**told[-1], "source:s": None})
            self.git("checkout", "-q", "-f", mine)
        self.assertEqual(told[0], told[1])
        return told[0]

    LATEST = "2026-01-02T03:14:05Z"

    def test_both_drew_the_same_row(self) -> None:
        both = {"node": [self.node("a"), self.node("b"), self.node("m")]}
        told = self.merged_both_ways(both, both)
        self.assertEqual((told["node:m"], told["node:b"]), ((self.LATER, self.LATEST), (EARLY, EARLY)))

    def test_both_made_the_same_change(self) -> None:
        both = {"node": [self.node("a", summary="new"), self.node("b")]}
        self.assertEqual(self.merged_both_ways(both, both)["node:a"], (EARLY, self.LATEST))

    def test_a_line_that_comes_back_without_its_row_shows_nothing_and_goes(self) -> None:
        """One takes a relation away, the other gives new evidence to the one whose line stands next to it."""
        gone, stays = self.edge("a", "b"), self.edge("b", "a")
        self.write(edge=[gone, stays])
        cited = [e for e in self.codec.read(str(self.dumps)).table("evidence") if e["row_key"] != "edge:b|calls|a"]
        told = self.merged_both_ways({"edge": [stays]}, {"evidence": [*cited, self.cite("edge:b|calls|a")]})
        self.assertEqual((told["edge:b|calls|a"], told.get("edge:a|calls|b")), ((self.LATER, self.LATEST), None))


if __name__ == "__main__":
    unittest.main()
