"""Deletions in the dumps: written, joined by git both ways, in a work tree and on a server, and restored."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.check_uc import CheckResult, run_checks  # noqa: E402
from gungye_wiki.application.gateway import init_kb  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.application.times_check_uc import times_and_deletions  # noqa: E402
from gungye_wiki.application.removal_uc import Removal, delete_rows, list_deletions, purge_rows, restore_rows  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.removal import Deletions  # noqa: E402
from gungye_wiki.domain.row_time import times_of  # noqa: E402
from gungye_wiki.domain.stale_note import Seen, subject_of  # noqa: E402
from scripts import add_source, build, delete, extract, fetch, migrate, query, record, restore  # noqa: E402
from scripts import map as map_script  # noqa: E402
from scripts._wiring import load_kb_context, make_records, make_vcs_by_kind  # noqa: E402
from tests.test_map_kb import commit, git, run  # noqa: E402
from tests.test_removal import edge, ends, key_of, node, proof, rows_of, verdict  # noqa: E402
from tests.hashes import sha_of  # noqa: E402
from tests.living_codec import WikiCodec, read_rows, whole_state, write_rows  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
START = datetime(2026, 12, 2, 3, 4, 5, tzinfo=timezone.utc)
X = "node:x"


class Clock:
    """Each look is a minute later."""

    def __init__(self) -> None:
        self.at = START

    def now(self) -> datetime:
        self.at += timedelta(minutes=1)
        return self.at


class _KB(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kb = self.tmp / "kb"
        self.clock = Clock()
        self.codec = WikiCodec(clock=self.clock)
        init_kb(
            LocalFS(ROOT), TomlPackLoader(), self.codec, FixedClock(START), kb_dir=str(self.kb), pack_rel="packs/code-repo",
            pack_abs=str(ROOT / "packs" / "code-repo"))
        self.dumps = str(self.kb / "dumps")

    def start(self, nodes: str = "a g m x z", edges: str = "", **more: list[dict[str, Any]]) -> None:
        self.put(rows_of(nodes, edges, **more))

    def put(self, wanted: Rows, by_hand: tuple = ()) -> None:
        """Writes these rows as a tool does that read the KB before."""
        rows = read_rows(self.codec, self.dumps)
        for table in ("source", "node", "edge", "evidence", "review"):
            rows.set_table(table, wanted.table(table))
        self.assertEqual(write_rows(self.codec, self.dumps, rows, by_hand), ())

    def draw(self, *nodes: dict[str, Any], edges: str = "", without: str = "") -> None:
        rows = read_rows(self.codec, self.dumps)
        for one in nodes:
            rows.upsert("node", one)
        for one in edges.split():
            rows.upsert("edge", edge(one))
        if without:
            rows.set_table("node", [n for n in rows.table("node") if n["id"] != without])
        write_rows(self.codec, self.dumps, rows)

    def done(self, out: Removal) -> Removal:
        self.assertTrue(out.ok, out.error)
        return out

    def delete(self, *keys: str, **more: Any) -> Removal:
        return self.done(delete_rows(self.codec, self.dumps, PACK, self.clock, keys, reason="why", apply=True, **more))

    def restore(self, *keys: str) -> Removal:
        return self.done(restore_rows(self.codec, self.dumps, PACK, self.clock, keys, faults_of, apply=True))

    def purge(self, *keys: str) -> Removal:
        return self.done(purge_rows(self.codec, self.dumps, self.clock, keys, apply=True))

    def nodes(self) -> str:
        return " ".join(n["id"] for n in read_rows(self.codec, self.dumps).table("node"))

    def edges(self) -> str:
        return ends(read_rows(self.codec, self.dumps))

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(Path(self.dumps).iterdir()) if p.is_file()}


class TestCommands(_KB):
    def test_a_deletion_and_a_restore_give_the_rows_and_their_times_back(self) -> None:
        self.start(edges="a>x x>m", evidence=[proof(X), proof(key_of("a>x"))])
        self.draw(node("x", "changed"))
        before = whole_state(self.codec, self.dumps)
        told = times_of(before.rows, before.times)
        self.assertNotEqual(told[X]["created_at"], told[X]["updated_at"])
        done = self.delete(X)
        self.assertEqual(done.with_them, (key_of("a>x"), key_of("x>m")))
        self.assertEqual((self.nodes(), self.edges()), ("a g m z", ""))
        self.assertNotIn(b"changed", self.files()["node.sql"])
        self.draw(node("a", "another write"))
        self.assertEqual(self.restore(X).with_them, done.with_them)
        after = whole_state(self.codec, self.dumps)
        now = times_of(after.rows, after.times)
        for key in (X, *done.with_them):
            self.assertEqual(now[key], told[key])
        self.assertEqual(after.rows.get("node", ("x",))["summary"], "changed")
        self.assertEqual(len(after.rows.table("evidence")), 2)

    def test_a_preview_writes_nothing(self) -> None:
        self.start()
        before = self.files()
        self.assertFalse(self.done(delete_rows(self.codec, self.dumps, PACK, self.clock, [X], reason="why")).applied)
        self.assertEqual(self.files(), before)
        self.delete(X)
        before = self.files()
        self.assertFalse(self.done(restore_rows(self.codec, self.dumps, PACK, self.clock, [X], faults_of)).applied)
        self.assertFalse(self.done(purge_rows(self.codec, self.dumps, self.clock, [X])).applied)
        self.assertEqual(self.files(), before)

    def test_a_writer_that_knows_nothing_of_deletions_cannot_drop_one(self) -> None:
        self.start()
        self.delete(X)
        lines = self.files()["deleted_row.sql"]
        write_rows(self.codec, self.dumps, Rows({"source": rows_of().table("source")}))
        self.assertEqual((self.nodes(), self.files()["deleted_row.sql"]), ("", lines))
        self.draw(node("a"), node("x"), edges="a>x")  # and none draws the row again
        self.assertEqual((self.nodes(), self.edges(), self.files()["deleted_row.sql"]), ("a", "", lines))
        self.assertFalse([name for name in ("node.sql", "edge.sql") if b"'x'" in self.files()[name]])

    def test_a_person_is_told_what_was_deleted(self) -> None:
        self.start()
        self.delete(X)
        before = self.files()
        for rows, by_hand in ((rows_of("a g m x z"), ("node", ("x",))), (rows_of("a g m x z", "a>x"), ("edge", ("a", "imports", "x")))):
            with self.assertRaisesRegex(ValueError, r"node:x was deleted at 2026-12-0\d \d\d:\d\d [+-]\d\d:\d\d; .*scripts/restore.py node:x"):
                self.put(rows, (by_hand,))
        self.assertEqual(self.files(), before)
        self.purge(X)
        with self.assertRaisesRegex(ValueError, "for good"):
            self.put(rows_of("a g m x z"), (("node", ("x",)),))

    def test_the_older_text_of_a_restored_row_is_purged_by_the_command(self) -> None:
        self.start()
        self.draw(node("x", "oldwords"))
        kb = ("--kb", str(self.kb))
        for command, *args in ((delete, X, "--reason", "why"), (restore, X)):
            self.assertEqual(run(command.main, *args, "--apply", *kb)[0], 0)
        self.draw(node("x", "corrected"))
        self.assertIn("1 older text(s) of it are in earlier deletions", run(delete.main, X, "--reason", "why", *kb)[1])
        code, out, err = run(delete.main, "--purge", X, "--apply", *kb)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("the row itself stays", out)
        self.assertFalse([name for name, data in self.files().items() if b"oldwords" in data])
        self.assertEqual((self.nodes(), whole_state(self.codec, self.dumps).deletions.status(X)), ("a g m x z", "live"))

    def test_a_tool_that_takes_a_restored_row_leaves_no_complaint(self) -> None:
        def lost() -> list[str]:
            state = whole_state(self.codec, self.dumps)
            return state.deletions.lost(state.rows)

        self.start(edges="a>x")
        self.delete(key_of("a>x"))
        self.restore(key_of("a>x"))
        rows = read_rows(self.codec, self.dumps)
        rows.set_table("edge", [])
        write_rows(self.codec, self.dumps, rows)
        self.assertEqual(lost(), [])
        before = self.files()
        write_rows(self.codec, self.dumps, rows)
        self.assertEqual(self.files(), before)
        self.draw(edges="a>x")  # the code is back
        self.assertEqual((self.edges(), lost()), ("a>x", []))

    def test_the_list_of_deletions(self) -> None:
        self.start(edges="a>x")
        kb = ("--kb", str(self.kb))
        self.assertIn("ok delete 0 of 0", run(delete.main, "--list", *kb)[1])
        self.delete(X)
        self.delete("node:m")
        self.purge("node:m")
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "c")):
            subprocess.run(["git", "-c", "user.name=Invented Name", "-c", "user.email=t@example.invalid", *args], cwd=self.kb, check=True, capture_output=True)
        self.delete("node:z")
        self.restore(self.delete("node:g").keys[0])
        code, out, err = run(delete.main, "--list", *kb)
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertRegex(lines[0], r"^2026-\d\d-\d\d \d\d:\d\d [+-]\d\d:\d\d  node:z")
        self.assertEqual([line.split("  ")[1].split(" ")[0] for line in lines[:-1:2]], ["node:z", "node:m", "node:x"])
        self.assertIn("restorable | by unknown or not committed yet | why", lines[1])
        self.assertIn("purged | by Invented Name | no reason is kept", lines[3])
        self.assertIn("restorable, 1 rows with it | by Invented Name | why", lines[5])
        self.assertIn("1 of 3 deletions, the newest first; --limit 3 shows all", run(delete.main, "--list", "--limit", "1", *kb)[1])

    def test_the_list_counts_what_a_merge_brought_beside_a_deletion(self) -> None:
        """Another branch wrote on: a restore brings that back too, so the list says it. Who deleted the row stays known."""
        self.start()
        self.delete(X)
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "c")):
            subprocess.run(["git", "-c", "user.name=Invented Name", "-c", "user.email=t@example.invalid", *args], cwd=self.kb, check=True, capture_output=True)
        lines = Path(self.dumps, "edge.sql"), Path(self.dumps, "node.sql")
        self.start(nodes="a g m z w", edges="a>w")
        for path in lines:  # as the other branch has it: the row is there, with a relation that is new
            path.write_text(path.read_text(encoding="utf-8").replace("'w'", "'x'"), encoding="utf-8")
        found = list_deletions(self.codec, self.dumps, make_records(Path(self.dumps)))
        self.assertEqual([(g.key, g.who, g.reason, g.state, g.hung) for g in found], [(X, "Invented Name", "why", "restorable", 1)])
        self.assertEqual(set(self.restore(X).with_them), {"edge:a|imports|x"})

    def test_recording_what_was_deleted_ends_with_a_sentence(self) -> None:
        self.start(edges="a>x a>m")
        self.delete(X)
        (self.tmp / "app").mkdir()
        git(self.tmp / "app", "init", "-b", "main")
        commit(self.tmp / "app", {"a.py": "x = 1\n"})
        self.assertEqual(run(add_source.main, "app", "../app", "--kind", "code", "--branch", "main", "--kb", str(self.kb))[0], 0)
        for table, row in (("node", node("x")), ("edge", edge("a>x"))):
            code, out, err = run(record.main, table, "--json", json.dumps({**row, "confidence": "heuristic"}), "--kb", str(self.kb),
                                 "--evidence", "app:a.py:1")
            self.assertEqual((code, out, err.count("\n")), (1, "", 1), err)
            self.assertIn("scripts/restore.py node:x", err)

    def notes(self) -> dict[str, str]:
        with self.codec.look(self.dumps) as unit:
            return unit.notes()

    def test_the_note_of_a_cited_text_goes_with_its_last_reader(self) -> None:
        """A note has no text and is worked out anew by the next refresh, so a deletion does not keep it."""
        self.start(evidence=[proof(X), proof("node:m")])
        rows = read_rows(self.codec, self.dumps)
        cited = {subject_of(e) for e in rows.table("evidence")}
        self.assertEqual(len(cited), 1)  # both rows cite the same text
        write_rows(self.codec, self.dumps, rows, seen=Seen(differs=frozenset(cited)))
        noted = self.notes()
        self.assertEqual(set(noted), cited)
        self.delete(X)
        self.assertEqual(self.notes(), noted)
        self.delete("node:m")
        self.assertEqual(self.notes(), {})
        self.restore(X)
        self.assertEqual(self.notes(), {})
        write_rows(self.codec, self.dumps, read_rows(self.codec, self.dumps), seen=Seen(differs=frozenset(cited)))
        self.assertEqual(set(self.notes()), cited)

    def test_a_restored_row_keeps_its_first_date(self) -> None:
        self.start()
        first = self.codec.record_dates(self.dumps, [X], self.clock.now())[X]
        self.delete(X)
        self.restore(X)
        self.assertEqual(self.codec.record_dates(self.dumps, [X], self.clock.now())[X], first)

    def test_the_state_of_a_key_and_since_when(self) -> None:
        def state(key: str) -> tuple[str, str | None]:
            return whole_state(self.codec, self.dumps).deletions.state_of(key)

        self.start(edges="a>x a>m")
        self.assertEqual((state(X), state("node:nobody")), (("live", None), ("live", None)))
        self.delete(X)
        first = state(X)
        self.assertEqual((first[0], state(key_of("a>x")), state(key_of("a>m"))), ("deleted", first, ("live", None)))
        self.assertRegex(first[1] or "", r"^2026-12-\d\dT")
        self.restore(X)
        self.assertEqual((state(X), state(key_of("a>x"))), (("live", None), ("live", None)))
        self.delete(X)
        again = state(X)
        self.assertGreater(again[1] or "", first[1] or "")
        self.purge(X)
        purged = state(X)
        self.assertEqual(purged[0], "purged")
        self.assertGreater(purged[1] or "", again[1] or "")  # its line keeps no other date

    def test_a_restored_row_is_reviewed_again_and_others_stay_confirmed(self) -> None:
        def judge(key: str, said: str) -> bool:
            return add_review_verdict(self.codec, self.clock, self.dumps, PACK, faults_of, row_key=key, expected_sha256=sha_of(self.dumps, key), verdict=said, reason="looked").ok

        def confirmed() -> list[str]:
            return [n["id"] for n in read_rows(self.codec, self.dumps).table("node") if n["confidence"] == "confirmed"]

        self.start()
        for n in "mx":  # drawn anew: unconfirmed, so that only a review can confirm it
            self.draw({**node(n), "confidence": "heuristic"})
            write_rows(self.codec, self.dumps, self.with_proof(n))
            self.assertTrue(judge(f"node:{n}", "pass"))
            self.assertTrue(promote_row(self.codec, self.dumps, PACK, faults_of, f"node:{n}").ok)
        self.assertTrue({"m", "x"} <= set(confirmed()))
        self.delete(X)
        self.restore(X)
        self.assertEqual(("m" in confirmed(), "x" in confirmed()), (True, False))
        self.assertFalse(promote_row(self.codec, self.dumps, PACK, faults_of, X).ok)  # the old pass does not count
        for _ in range(2):
            self.assertTrue(judge(X, "refuted"))
        self.delete(X)
        self.restore(X)
        self.assertEqual([r["verdict"] for r in read_rows(self.codec, self.dumps).table("review") if r["row_key"] == X], ["refuted"] * 2)
        self.assertFalse(judge(X, "pass"))  # it says what was refuted
        self.draw({**node("x"), "confidence": "heuristic", "label": "said in another way"})
        write_rows(self.codec, self.dumps, self.with_proof("x"))
        self.assertTrue(judge(X, "pass"))
        self.assertTrue(promote_row(self.codec, self.dumps, PACK, faults_of, X).ok)

    def with_proof(self, n: str) -> Rows:
        rows = read_rows(self.codec, self.dumps)
        rows.upsert("evidence", proof(f"node:{n}"))
        return rows

    def test_a_review_and_evidence_by_hand_belong_to_their_row(self) -> None:
        self.start(edges="a>x a>m")
        for of, by_hand in (("a>m", ("review", (key_of("a>m"), 1))), ("a>x", ("evidence", (key_of("a>x"), 1)))):
            self.put(rows_of("a g m x z", "a>x a>m", **{by_hand[0]: [verdict(key_of(of), 1) if by_hand[0] == "review" else proof(key_of(of))]}), (by_hand,))
        self.delete(X)
        rows = rows_of("a g m z", "a>m", review=[verdict(X, 1)])
        with self.assertRaisesRegex(ValueError, "node:x was deleted at"):
            self.put(rows, (("review", (X, 1)),))

    def test_the_commands_as_a_person_types_them(self) -> None:
        self.start(edges="a>x")
        kb = ("--kb", str(self.kb))
        code, out, err = run(delete.main, X, "--reason", "why", *kb)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"would delete {X}\n  with it: {key_of('a>x')}\n  with it: reviews 0, places of evidence 0, links to concepts 0\nok delete preview: nothing was written", out)
        code, out, err = run(delete.main, X, "--reason", "why", "--apply", *kb)
        self.assertEqual((code, err, self.nodes()), (0, "", "a g m z"))
        self.assertIn("ok delete 1 written, store built", out)
        store = load_kb_context(str(self.kb), sources="skip").store
        self.assertNotIn("x", [n["id"] for n in store.load_all().table("node")])
        self.assertIn(f"would restore {X}", run(restore.main, X, *kb)[1])
        self.assertEqual((run(restore.main, X, "--apply", *kb)[0], self.edges()), (0, "a>x"))
        self.assertEqual(run(restore.main, X, "--apply", *kb)[::2], (1, f"FAIL restore {X} is there already\n"))
        run(delete.main, X, "--reason", "why", "--apply", *kb)
        code, out, _ = run(delete.main, "--purge", X, "--apply", *kb)
        self.assertEqual((code, "Not reached: the history of git" in out), (0, True))
        self.assertEqual(run(delete.main, "node:nobody", "--reason", "why", *kb)[::2], (1, "FAIL delete row not found: node:nobody\n"))

    def test_a_reason_may_not_hold_what_no_row_may_hold(self) -> None:
        self.start()
        before = self.files()
        value = "abc" + "123" * 4
        for reason, said in (("pass" + f"word = {value}", "--reason is refused"), (" ", "--reason must say why")):
            out = delete_rows(self.codec, self.dumps, PACK, self.clock, [X], reason=reason, apply=True)
            self.assertIn(said, out.error)
            self.assertNotIn(value, out.error)
        self.assertEqual(self.files(), before)

    def test_a_purge_leaves_the_text_in_no_file(self) -> None:
        self.start(edges="a>x")
        self.delete(X)
        self.assertIn(b"text of x", self.files()["deleted_row_field.sql"])
        self.assertIn(b"x.py", self.files()["deleted_row_field.sql"])
        self.assertEqual(self.purge(X).with_them, (key_of("a>x"),))
        self.assertFalse([name for name, data in self.files().items() if b"text of x" in data or b"'why'" in data or b"x.py" in data])
        self.assertIn("purged", restore_rows(self.codec, self.dumps, PACK, self.clock, [X], faults_of, apply=True).error)

    def test_a_decision_comes_back_into_force_only_with_a_word(self) -> None:
        def valid(name: str) -> dict[str, Any]:
            return node(name, kind="decision", state="valid", decided_on="2026-01-05", decided_by="product owner")

        self.start("", node=[valid("new"), valid("old")], edge=[edge("new>old", "replaces")],
                   evidence=[proof("node:new"), proof("node:old"), proof(key_of("new>old", "replaces"))])
        before = self.files()
        out = delete_rows(self.codec, self.dumps, PACK, self.clock, ["node:new"], reason="why", apply=True)
        self.assertIn("brings old back into force; say so: --reinstates old", out.error)
        wrong = delete_rows(self.codec, self.dumps, PACK, self.clock, ["node:new"], reason="why", reinstates=["none"], apply=True)
        self.assertEqual((wrong.ok, self.files()), (False, before))
        seen = self.done(delete_rows(self.codec, self.dumps, PACK, self.clock, ["node:new"], reason="why"))
        self.assertEqual(seen.decisions, ("new: valid -> not there", "old: replaced by new -> valid"))
        self.delete("node:new", reinstates=["old"])
        self.assertEqual(self.restore("node:new").decisions, ("new: not there -> valid", "old: valid -> replaced by new"))

    def test_a_damaged_line_is_named_and_not_repeated(self) -> None:
        self.start()
        self.delete(X)
        for table, old, new in (("deleted_row", "'node:x', 1,", "'node:x', 0,"), ("deleted_row", "'node:x'", "'term:x'"),
                                ("deleted_row_migration", ", 0, '", ", 'a', '"), ("deleted_row_field", "'text of x'", "'text of x'q'"),
                                ("deleted_row_field", "'node', 'node:x'", "'nodes', 'node:x'"),
                                ("deleted_row_field", "'str', 'text of x'", "'list', 'text of x'")):
            with self.subTest(new):
                path = Path(self.dumps) / f"{table}.sql"
                good = path.read_text(encoding="utf-8")
                self.assertIn(old, good)
                line = good[:good.index(old)].count("\n") + 1
                path.write_text(good.replace(old, new, 1), encoding="utf-8", newline="\n")
                try:
                    with self.assertRaisesRegex(ValueError, rf"{table}\.sql:{line}: ") as caught:
                        read_rows(self.codec, self.dumps)
                    self.assertNotIn("text of", str(caught.exception))
                finally:
                    path.write_text(good, encoding="utf-8", newline="\n")


class TestTools(_KB):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache")}))
        self.code = self.tmp / "code"
        self.code.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.code / "a.py").write_text("def check(o):\n    return o\n\n\ndef refund(o):\n    return check(o)\n", encoding="utf-8")
        self.commit()
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\ns = "a test without a language server"\n')
        self.ok(add_source, "s", str(self.code), "--kind", "code", "--branch", "main")
        self.draw_all()
        self.refund = "node:fn.s/a.py::refund"

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=self.code, check=True, capture_output=True)

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def ok(self, command: Any, *args: str) -> str:
        code, out, err = run(command.main, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, out + err)
        return out

    def draw_all(self) -> str:
        return self.ok(fetch) + self.ok(map_script, "--servers", "off") + self.ok(extract)

    def c19(self) -> CheckResult:
        ctx = load_kb_context(str(self.kb), sources="read")
        results = run_checks(
            fs=ctx.fs, codec=ctx.codec, store=None, pack=ctx.pack, check_rows=faults_of, kb_dir=str(self.kb), dump_dir=self.dumps, now=ctx.clock.now(),
            code_vcs=make_vcs_by_kind()["code"])
        return next(r for r in results if r.name.startswith("C19"))

    def test_a_deleted_row_is_not_drawn_again_and_nothing_else_changes(self) -> None:
        before = read_rows(self.codec, self.dumps)
        self.assertTrue([e for e in before.table("edge") if e["rel"] == "calls"])
        self.ok(delete, self.refund, "--reason", "why", "--apply")
        after = self.files()
        self.assertNotIn("looks like", self.draw_all())
        self.assertEqual(self.files(), after)
        self.ok(restore, self.refund, "--apply")
        now = read_rows(self.codec, self.dumps)
        for table in ("node", "edge", "evidence"):
            self.assertEqual(*([{k: v for k, v in r.items() if k != "confidence"} for r in rows.table(table)] for rows in (now, before)))

    def move(self) -> str:
        """The file moves after the deletion; what the tools say of it."""
        self.git("mv", "a.py", "b.py")
        self.commit()
        return self.draw_all()

    def test_a_deletion_follows_the_file_that_a_person_says_moved(self) -> None:
        self.ok(delete, self.refund, "--reason", "why", "--apply")
        said = self.move()
        new = "node:fn.s/b.py::refund"
        self.assertIn(f"WARN extract {new} looks like {self.refund}, which was deleted, and a.py is gone. Did the file move?", said)
        self.assertIn(f"WARN map {new} looks like", self.ok(map_script, "--servers", "off"))
        found = self.c19()
        self.assertEqual((found.ok, found.warning, new in found.detail), (True, True, True))
        self.assertIn(new[5:], self.nodes())  # nothing is decided by itself
        out = self.ok(migrate, "--ids", "--resolve-path", "s:a.py=b.py", "--apply")
        self.assertIn(f"still deleted at its new place: {new}", out)
        self.assertNotIn("refund", self.nodes())
        self.assertNotIn("looks like", self.draw_all())
        self.assertNotIn("refund", self.nodes())
        self.assertIn(f"{self.refund} is {new} now", run(restore.main, self.refund, "--kb", str(self.kb))[2])
        self.ok(restore, new, "--apply")
        self.assertEqual(self.nodes().count("refund"), 1)
        self.assertNotIn("looks like", self.c19().detail)

    def test_a_purged_row_is_named_by_its_name_alone_and_moves_too(self) -> None:
        self.ok(delete, self.refund, "--reason", "why", "--apply")
        self.ok(delete, "--purge", self.refund, "--apply")
        said = self.move()
        self.assertIn(f"looks like {self.refund}", said)
        self.assertNotIn("to keep it", said)
        self.ok(migrate, "--ids", "--resolve-path", "s:a.py=b.py", "--apply")
        self.draw_all()
        self.assertNotIn("refund", self.nodes())

    def test_a_deletion_goes_along_when_nothing_else_of_the_file_moves(self) -> None:
        keys = [f"node:{i}" for i in self.nodes().split() if "/a.py" in i]
        self.ok(delete, *keys, "--reason", "why", "--apply")
        self.move()
        self.ok(migrate, "--ids", "--resolve-path", "s:a.py=b.py", "--apply")
        self.draw_all()
        self.assertEqual([i for i in self.nodes().split() if ".py" in i], [])

    def test_no_other_function_is_taken_for_the_deleted_one(self) -> None:
        self.ok(delete, self.refund, "--reason", "why", "--apply")
        (self.code / "c.py").write_text((self.code / "a.py").read_text(encoding="utf-8"), encoding="utf-8")
        self.commit()
        self.assertNotIn("looks like", self.draw_all() + self.c19().detail)  # a copy: the old file is still there
        (self.code / "a.py").unlink()
        (self.code / "c.py").write_text("def refund(o):\n    return 'another'\n", encoding="utf-8")
        self.commit()
        self.draw_all()
        self.assertNotIn("looks like", self.ok(extract) + self.c19().detail)  # the old file is gone, the text is another

    def test_a_purge_leaves_the_text_nowhere_on_this_computer(self) -> None:
        word = "zebrawort"

        def places() -> set[str]:
            return {p.name for p in self.tmp.rglob("*") if p.is_file() and word.encode() in p.read_bytes()}

        self.draw(node("x", word))
        self.ok(build)
        self.ok(query, word)
        self.ok(delete, X, "--reason", "why", "--apply")
        self.assertEqual(len(places()), 2, places())  # the deletion, and the kept answers
        out = self.ok(delete, "--purge", X, "--apply")
        self.assertEqual(places(), set())
        self.assertIn("cleared on this computer", out)
        self.assertIn("what other computers keep of this KB", out)


class TestChecks(_KB):
    """What a deletion holds is looked at as any row is, and C19 names what does not agree."""

    def look(self, name: str) -> CheckResult:
        results = run_checks(fs=LocalFS(ROOT), codec=self.codec, store=None, pack=PACK, check_rows=faults_of, kb_dir=str(self.kb), dump_dir=self.dumps, now=self.clock.now())
        return next(r for r in results if r.name.startswith(name))

    def times(self, change: Callable[[str], str]) -> None:
        path = Path(self.dumps) / "row_time.sql"
        path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")

    def test_a_value_that_may_not_be_stored_is_found_in_a_deletion(self) -> None:
        self.start()
        value = "abc" + "123" * 4
        with mock.patch("gungye_wiki.adapters.codec.sqldump.refuse_rows", lambda given, *_: (given, ())), \
                mock.patch("gungye_wiki.domain.removal._worded", lambda content: content):  # as an older program left both the row and its line
            self.draw(node("x", "pass" + f"word = {value}"))
            self.assertFalse(self.look("C14").ok)
            self.delete(X)
        found = self.look("C14")
        self.assertIn("dumps/deleted_row.sql, deletion of node:x: node.summary", found.detail)
        self.assertEqual((found.ok, value in found.detail), (False, False))
        self.purge(X)
        self.assertTrue(self.look("C14").ok)

    def test_a_kb_in_order_passes(self) -> None:
        self.start(edges="a>x")
        self.delete(X)
        self.assertEqual((self.look("C19").ok, self.look("C6").ok), (True, True))
        self.restore(X)
        self.assertTrue(self.look("C19").ok)

    def test_a_row_beside_its_deletion_is_named_until_a_write(self) -> None:
        self.start(edges="a>x")
        old = self.files()
        self.delete(X)
        (Path(self.dumps) / "edge.sql").write_bytes(old["edge.sql"])
        found = self.look("C19")
        self.assertEqual((found.ok, self.look("C6").ok), (False, True))
        self.assertIn(f"{key_of('a>x')} stands beside the deletion of node:x", found.detail)
        self.assertIn("restore.py node:x keeps it", found.detail)
        self.draw(node("m", "another write"))
        self.assertTrue(self.look("C19").ok)

    def test_a_row_beside_a_purge_mark_is_not_promised_back(self) -> None:
        self.start()
        old = self.files()
        self.delete(X)
        held = self.files()["deleted_row.sql"]
        self.purge(X)
        (Path(self.dumps) / "node.sql").write_bytes(old["node.sql"])
        with (Path(self.dumps) / "deleted_row.sql").open("ab") as lines:
            lines.write(held)
        found = self.look("C19")
        self.assertIn("nothing restores it", found.detail)
        self.assertIn("the deletions of node:x still hold text that a purge took", found.detail)
        self.assertNotIn("restore.py", found.detail)
        self.draw(node("m", "another write"))
        self.assertTrue(self.look("C19").ok)

    def test_a_key_that_is_nowhere_is_named(self) -> None:
        self.start()
        self.delete(X)
        without = {name: self.files()[name] for name in ("node.sql", "node_module.sql")}  # a row is its line and that of its type
        self.restore(X)
        for name, data in without.items():
            (Path(self.dumps) / name).write_bytes(data)
        found = self.look("C19")
        self.assertIn("node:x is in no live table and not deleted by its count: restore.py node:x", found.detail)
        self.delete(X)
        self.assertTrue(self.look("C19").ok)

    def test_the_file_that_joins_the_lines_must_be_there(self) -> None:
        self.start()
        path = Path(self.dumps) / ".gitattributes"
        path.write_text(path.read_text(encoding="utf-8").replace("deleted_row.sql merge=union\n", ""), encoding="utf-8")
        found = self.look("C19")
        self.assertEqual((found.ok, "lacks deleted_row.sql merge=union" in found.detail), (False, True))
        self.assertIn("scripts/migrate.py --merge-lines", found.detail)

    def line(self) -> str:
        return next(x for x in self.files()["row_time.sql"].decode().splitlines() if "'node:a'" in x)

    def test_times_that_cannot_be(self) -> None:
        self.start("a")
        created = self.line().split("'")[3]
        self.times(lambda text: text.replace(f"'{created}', '{created}'", f"'{created}', '2026-01-01T00:00:00Z'"))
        self.assertIn("updated_at is before created_at", self.look("C19").detail)

    def test_what_is_only_unclear_is_counted(self) -> None:
        self.start("a")
        before, line = self.files()["row_time.sql"].decode(), self.line()
        created, said = line.split("'")[3], line.rsplit("'", 2)[1]
        for new, told in (
            (line.replace(created, "2027-01-01T00:00:00Z"), "1 rows with a time in the future"),
            (line.replace(said, "0" * 16), "1 rows whose date is of another content"),
            ("", "1 rows without a known time"),
            (f"{line}\n{line.replace(created, '2026-01-01T00:00:00Z')}", "1 rows with lines of both sides of a merge"),
        ):
            with self.subTest(told):
                self.times(lambda _, new=new: before.replace(f"{line}\n", new and f"{new}\n"))
                found = self.look("C19")
                self.assertEqual((found.ok, found.warning), (True, True))
                self.assertIn(told, found.detail)


class TestMerges(_KB):
    """Two people work on clones of one KB. `both` joins the branches one and two in all four ways."""

    LINES, ROWS, TIMES = "dumps/deleted_row.sql", "dumps/node.sql", "dumps/row_time.sql"
    MINE = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false")

    def git(self, *args: str, code: int | None = 0) -> str:
        done = subprocess.run(["git", *self.MINE, *args], cwd=self.kb, capture_output=True, text=True, encoding="utf-8", check=False)
        if code is not None:
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "c", "--allow-empty")

    def branch(self, name: str) -> None:
        """What is there at the first call is where every branch starts."""
        if not (self.kb / ".git").exists():
            self.git("init", "-q", "-b", "base")
            (self.kb / ".gitignore").write_text(".state/\n*.db*\n", encoding="utf-8")
            self.commit()
        else:
            self.commit()
            self.git("checkout", "-q", "base")
        self.git("checkout", "-q", "-b", name)

    def both(self, tree: str = "", server: str = "") -> Iterator[Deletions]:
        """Merges both ways; `tree` and `server` name the files at which a merge stops in a work tree and in a
        bare repository that reads no .gitattributes. Gives the deletions after each merge in the work tree that ended."""
        self.commit()
        for mine, theirs in (("one", "two"), ("two", "one")):
            with self.subTest(f"{mine} <- {theirs}"):
                self.git("checkout", "-q", "-f", "-B", f"{mine}-{theirs}", mine)
                self.git("clean", "-qfd")
                self.git("merge", "-q", "--no-edit", theirs, code=None)
                stops = self.git("diff", "--name-only", "--diff-filter=U").split()
                self.assertEqual(" ".join(sorted(stops)), tree)
                state = None if stops else whole_state(self.codec, self.dumps)
                if stops:
                    self.git("merge", "--abort")  # first, so that a failure below leaves no half merge behind
                self.on_a_server(mine, theirs, tree, server, state)
                if not stops:
                    self.assertEqual(self.git("status", "--porcelain"), "")
                    yield state.deletions

    def on_a_server(self, mine: str, theirs: str, tree_stops: str, stops: str, state: Any) -> None:
        bare = self.tmp / f"{mine}-{theirs}.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(self.kb), str(bare)], check=True, capture_output=True)
        # Some versions of git (2.43) read .gitattributes from HEAD in a bare repository, others not at all: ask the one that runs.
        asked = subprocess.run(
            ["git", "-C", str(bare), "check-attr", "merge", self.LINES], capture_output=True, text=True, check=True).stdout
        if asked.strip().endswith(": union"):
            stops = tree_stops
        done = subprocess.run(
            ["git", *self.MINE, "-C", str(bare), "merge-tree", "--write-tree", "--name-only", "--no-messages", mine, theirs],
            capture_output=True, text=True, check=False)
        tree, *stopped = done.stdout.split()
        found = set(stopped)
        if not asked.strip().endswith(": union") and self.LINES in stops.split():
            found = {self.LINES if (f.startswith("dumps/deleted_row_") and f.endswith(".sql")) else f for f in found}
        self.assertEqual(" ".join(sorted(found)), stops, done.stderr)
        if not stopped and state is not None:
            out = self.tmp / f"{mine}-{theirs}.server"
            data = subprocess.run(["git", "-C", str(bare), "archive", tree], capture_output=True, check=True).stdout
            with tarfile.open(fileobj=io.BytesIO(data)) as packed:
                packed.extractall(out, filter="data")
            there = whole_state(self.codec, str(out / "dumps"))
            self.assertEqual((there.rows.to_dict(), there.deletions.lines()), (state.rows.to_dict(), state.deletions.lines()))

    def two(self, edges: str = "") -> None:
        self.start(edges=edges)
        self.branch("one")

    def test_a_tool_takes_the_deleted_row_away(self) -> None:  # r1
        self.two()
        self.delete(X)
        self.branch("two")
        self.draw(without="x")
        for known in self.both():
            self.assertEqual((known.status(X), self.nodes()), ("deleted", "a g m z"))
            self.draw(node("x"))
            self.assertEqual(self.nodes(), "a g m z")

    def test_an_id_moved_on_the_other_branch(self) -> None:  # r2
        self.two()
        self.delete(X)
        self.branch("two")
        rows = read_rows(self.codec, self.dumps)
        rows.set_table("node", [{**n, "id": "c2"} if n["id"] == "x" else n for n in rows.table("node")])
        (self.kb / "id-migration-1.json").write_text(json.dumps(
            {"outcomes": [{"table": "node", "key": ["x"], "outcome": "mapped", "to": "node:c2"}], "held": {}}), encoding="utf-8")
        write_rows(self.codec, self.dumps, rows, moved={"node:c2": [X]})
        for known in self.both():
            self.assertEqual((self.nodes(), known.status("node:c2")), ("a g m z", "deleted"))
            self.draw(node("m", "another write"))
            self.assertNotIn(b"'c2'", self.files()["node.sql"])
            self.restore("node:c2")
            self.assertEqual(self.nodes(), "a c2 g m z")

    def test_a_restored_row_that_was_confirmed_meets_a_deletion(self) -> None:
        """It came back unconfirmed, and that is a change of its line: a person decides."""
        self.two()
        self.delete(X)
        self.restore(X)
        self.branch("two")
        self.delete(X)
        self.assertEqual(list(self.both(self.ROWS, f"{self.LINES} {self.ROWS}")), [])

    def test_counts_that_disagree_lose_nothing(self) -> None:  # r3, T2
        self.start()
        self.draw({**node("x"), "confidence": "heuristic"})
        self.branch("one")
        for _ in range(2):
            self.delete(X)
            self.restore(X)
        self.branch("two")
        self.delete(X)
        for known in self.both(server=self.LINES):
            self.assertEqual((self.nodes(), known.lost(read_rows(self.codec, self.dumps))), ("a g m z", [X]))
            self.restore(X)
            self.assertEqual(self.nodes(), "a g m x z")

    def test_an_edit_the_deletion_has_not_seen_is_decided_by_a_person(self) -> None:  # r4, T4
        self.two()
        self.delete(X)
        self.branch("two")
        self.draw(node("x", "text of the other"))
        self.assertEqual(list(self.both(self.ROWS, f"{self.ROWS} {self.TIMES}")), [])
        self.git("checkout", "-q", "one")
        self.git("merge", "-q", "--no-edit", "two", code=1)
        self.git("checkout", "--theirs", self.ROWS)
        self.commit()
        self.assertEqual(self.nodes(), "a g m z")
        self.draw(node("a", "another write"))
        self.restore(X)
        self.assertEqual(read_rows(self.codec, self.dumps).get("node", ("x",))["summary"], "text of the other")

    def test_a_restore_beside_the_deletion_of_another_row(self) -> None:  # r7
        self.start()
        self.delete(X)
        self.branch("one")
        self.restore(X)
        self.branch("two")
        # g, not a: in node_module.sql (ordered by row number) the line of a stands next to that of x, and two neighbouring changes conflict
        self.delete("node:g")
        for known in self.both():
            self.assertEqual((self.nodes(), known.status(X)), ("a m x z", "live"))

    def test_a_purge_against_a_restore_and_an_edit(self) -> None:  # r10, T7
        self.start()
        self.delete(X)
        self.branch("one")
        self.purge(X)
        self.branch("two")
        self.restore(X)
        self.draw(node("x", "text of the other"))
        for known in self.both(server=self.LINES):
            self.assertEqual((self.nodes(), known.status(X), known.unclean()), ("a g m z", "purged", [X]))
            self.draw(node("m", "another write"))
            self.assertFalse([n for n, data in self.files().items() if b"text of x" in data or b"text of the other" in data])

    def c19(self) -> str:
        ok, said, warning = times_and_deletions(LocalFS(self.kb), self.codec, whole_state(self.codec, self.dumps), self.dumps, None)
        return "" if ok else said

    def test_a_deletion_against_a_tool_that_takes_the_row(self) -> None:
        self.start()
        self.draw({**node("x"), "confidence": "heuristic"})
        self.delete(X)
        self.restore(X)
        self.branch("one")
        self.draw(without="x")
        self.branch("two")
        self.delete(X)
        for known in self.both(server=self.LINES):
            self.assertEqual((self.nodes(), known.status(X)), ("a g m z", "deleted"))
            self.draw({**node("x"), "confidence": "heuristic"})  # the code is back
            self.assertEqual((self.nodes(), self.c19()), ("a g m z", ""))
            self.assertIn("restorable; a tool took it too", run(delete.main, "--list", "--kb", str(self.kb))[1])

    def test_a_purge_of_older_text_against_a_later_deletion(self) -> None:
        self.start()
        self.draw({**node("x", "oldwords"), "confidence": "heuristic"})
        self.delete(X)
        self.branch("one")
        self.restore(X)
        self.draw({**node("x", "clean"), "confidence": "heuristic"})
        self.purge(X)
        self.branch("two")
        self.restore(X)
        self.delete(X)
        for known in self.both(server=self.LINES):
            for _ in range(2):
                self.assertIn(f"delete.py --purge {X} --apply", self.c19())
                self.draw(node("m", "another write"))
            self.restore(X)
            self.assertIn(f"delete.py --purge {X} --apply", self.c19())
            self.purge(X)
            self.assertEqual((read_rows(self.codec, self.dumps).get("node", ("x",))["summary"], self.c19()), ("clean", ""))
            self.assertFalse([n for n, data in self.files().items() if b"oldwords" in data])

    def test_both_delete_the_row(self) -> None:  # r11
        self.two()
        self.delete(X)
        self.branch("two")
        self.draw(edges="a>x")
        self.delete(X)
        for known in self.both(server=self.LINES):
            self.assertEqual((self.nodes(), known.top(X)), ("a g m z", 1))
            self.restore(X)
            self.assertEqual((self.nodes(), self.edges()), ("a g m x z", "a>x"))

    def test_a_relation_was_added_to_the_deleted_row(self) -> None:  # T1
        self.two()
        self.delete(X)
        self.branch("two")
        self.draw(edges="a>x")
        for _ in self.both():
            self.assertEqual((self.edges(), list(whole_state(self.codec, self.dumps).beside)), ("", [X]))
            self.draw(node("m", "another write"))
            self.assertEqual((self.edges(), whole_state(self.codec, self.dumps).beside), ("", {}))
            self.assertNotIn(b"INSERT", self.files()["edge.sql"])
            self.restore(X)
            self.assertEqual(self.edges(), "a>x")

    def test_a_reverted_restore(self) -> None:  # T3
        self.start()
        self.delete(X)
        self.branch("one")
        self.restore(X)
        self.commit()
        # g, not a: in node_module.sql (ordered by row number) the line of a stands next to that of x, and two neighbouring changes conflict
        self.delete("node:g")
        self.commit()
        self.git("revert", "--no-edit", "HEAD~1")
        self.assertEqual((self.nodes(), whole_state(self.codec, self.dumps).deletions.status(X)), ("a m z", "deleted"))
        self.restore(X)
        self.assertEqual(self.nodes(), "a m x z")


if __name__ == "__main__":
    unittest.main()
