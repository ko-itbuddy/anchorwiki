"""Since when a text that git does not follow is known to have changed: the table `note` of the format sqldump-3."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.application.refresh_uc import refresh_evidence  # noqa: E402
from kagkit.domain.chunking import chunk_markdown_sections  # noqa: E402
from kagkit.domain.model import Locator, Rows, Source  # noqa: E402
from scripts import add_source, answer, build, check, fetch, init, migrate, record, refresh  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters  # noqa: E402
from test_source_dates import git  # noqa: E402

RULE = "The fee is 3000."


def run(command, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = command.main(list(args))
    return code, out.getvalue()


class NoteCase(unittest.TestCase):
    """A KB in git whose source is a folder outside git."""

    codec_name = "sqldump-3"

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict("os.environ", {"KAG_CACHE_DIR": str(self.root / "cache")}))
        self.now = FixedClock(datetime(2024, 1, 1, 12, tzinfo=timezone.utc))
        self.enterContext(mock.patch("scripts._wiring.SystemClock", lambda: self.now))
        self.kb, self.docs = self.root / "wiki" / "kb", self.root / "docs"
        self.docs.mkdir()
        self.write("fee.md", RULE)
        self.ok(init, "--pack", "packs/code-repo", "--codec", self.codec_name)
        self.ok(add_source, "docs", str(self.docs), "--kind", "doc")
        self.ok(fetch)
        self.cite("fee", "fee.md")
        git(self.kb.parent, "init", "-q")
        self.commit("2024-01-01T12:00:00Z")

    def ok(self, command, *args: str) -> str:
        code, out = run(command, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        return out

    def write(self, name: str, text: str) -> None:
        (self.docs / name).write_text(f"# Fees\n\n{text}\n", encoding="utf-8")

    def commit(self, at: str) -> None:
        git(self.kb.parent, "add", "-A")
        git(self.kb.parent, "commit", "-qm", "c", at=at)

    def rows(self) -> Rows:
        return load_kb_context(str(self.kb), sources="skip").codec.read(str(self.kb / "dumps"))

    def notes(self) -> dict[str, str]:
        return load_kb_context(str(self.kb), sources="skip").codec.notes(str(self.kb / "dumps"))

    def at(self, moment: str) -> None:
        """From now on the commands take this for the present."""
        self.now.set(datetime.fromisoformat(moment))

    def cite(self, name: str, file: str) -> None:
        text = (self.docs / file).read_text(encoding="utf-8")
        place = next(Locator("doc", dict(c.locator)) for c in chunk_markdown_sections("docs", file, text) if "fee is" in c.text)
        anchor = make_evidence_adapters(self.kb)["doc"].anchor(Source("docs", "doc", str(self.docs)), place)
        node = {"id": f"policy_rule.{name}", "type": "policy_rule", "label": name, "summary": RULE, "origin": "agent",
                "attrs_json": json.dumps({"doc_id": file}), "confidence": "heuristic"}
        proof = {"kind": "doc", "source": "docs", "locator_json": place.to_json(), "anchor_json": anchor.to_json()}
        self.ok(record, "node", "--json", json.dumps(node), "--evidence", json.dumps(proof))


class RefreshNotesTest(NoteCase):
    def test_a_changed_text_gets_one_note_that_goes_when_the_text_is_back(self) -> None:
        self.ok(refresh)
        self.assertEqual(self.notes(), {})
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        first = (self.kb / "dumps" / "note.sql").read_bytes()
        self.assertEqual([(s.split("|")[0], at) for s, at in self.notes().items()], [("docs", "2024-01-01T12:00:00Z")])
        self.assertNotIn(b"5000", first)
        self.write("fee.md", "The fee is 7000.")
        self.at("2024-01-01T12:30:00Z")
        self.ok(refresh)
        self.assertEqual((self.kb / "dumps" / "note.sql").read_bytes(), first, "seen for the first time only once")
        self.write("fee.md", RULE)
        self.ok(refresh)
        self.assertEqual(self.notes(), {})

    def test_what_is_only_missing_here_neither_makes_nor_removes_a_note(self) -> None:
        kept = self.root / "elsewhere"
        self.docs.rename(kept)
        run(refresh, "--kb", str(self.kb))
        self.assertEqual(self.notes(), {})
        kept.rename(self.docs)
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        noted = self.notes()
        self.assertEqual(len(noted), 1)
        (self.docs / "fee.md").unlink()
        run(refresh, "--kb", str(self.kb))
        self.assertEqual(self.notes(), noted)

    def test_a_source_left_out_neither_makes_nor_removes_a_note(self) -> None:
        def refresh_only(*names: str) -> None:
            ctx = load_kb_context(str(self.kb))
            self.assertTrue(refresh_evidence(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_evidence_adapters(self.kb),
                kb_dir=str(self.kb), dump_dir=str(self.kb / "dumps"), only=names).ok)

        (self.root / "another").mkdir()
        self.ok(add_source, "another", str(self.root / "another"), "--kind", "doc")
        self.ok(fetch)
        self.write("fee.md", "The fee is 5000.")
        refresh_only("another")
        self.assertEqual(self.notes(), {})
        refresh_only("docs")
        noted = self.notes()
        self.assertEqual(len(noted), 1)
        self.write("fee.md", RULE)
        refresh_only("another")
        self.assertEqual(self.notes(), noted)

    def test_a_note_follows_the_text_not_the_number_of_the_evidence(self) -> None:
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        noted = self.notes()
        ctx, dumps = load_kb_context(str(self.kb), sources="skip"), str(self.kb / "dumps")
        rows = ctx.codec.read(dumps)
        rows.set_table("evidence", [{**e, "seq": 4} for e in rows.table("evidence")])
        ctx.codec.write(dumps, rows)
        self.ok(refresh)
        self.assertEqual(self.notes(), noted)
        rows = ctx.codec.read(dumps)
        rows.set_table("evidence", [])
        ctx.codec.write(dumps, rows)
        self.ok(refresh)
        self.assertEqual(self.notes(), {}, "nothing cites the text any more")

    def test_two_places_with_the_same_text_have_their_own_note(self) -> None:
        self.write("copy.md", RULE)
        self.cite("copy", "copy.md")
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        first = self.notes()
        self.assertEqual(len(first), 1)
        self.write("copy.md", "The fee is 5000.")
        self.ok(refresh)
        self.assertEqual(len(self.notes()), 2)
        self.assertLessEqual(first.items(), self.notes().items())

    def test_a_folder_in_git_needs_no_note(self) -> None:
        git(self.docs, "init", "-q")
        git(self.docs, "add", "-A")
        git(self.docs, "commit", "-qm", "1", at="2024-02-01T12:00:00Z")
        self.write("fee.md", "The fee is 5000.")
        git(self.docs, "commit", "-qam", "2", at="2024-03-01T12:00:00Z")
        self.ok(refresh)
        self.assertEqual(self.notes(), {})

    def stale(self) -> tuple[dict, str]:
        self.ok(build)
        _, out = run(answer, "The fee is 3000", "--kb", str(self.kb), "--format", "json")
        _, text = run(answer, "The fee is 3000", "--kb", str(self.kb))
        return json.loads(out)["stale"][0], text

    def test_an_answer_says_when_the_change_was_first_noticed(self) -> None:
        self.write("fee.md", "The fee is 5000.")
        entry, text = self.stale()
        self.assertEqual((entry["outdated_since"], entry["outdated_noticed_at"]), ("", ""), "no refresh saw it yet")
        self.assertNotIn("noticed", text)
        self.at("2024-01-01T12:20:00Z")
        self.ok(refresh)
        self.at("2024-01-01T12:25:00Z")
        self.ok(refresh)
        entry, text = self.stale()
        self.assertEqual((entry["outdated_since"], entry["outdated_noticed_at"]), ("", "2024-01-01T12:20:00Z"))
        self.assertIn("first noticed 2024-01-01", text)

    def test_a_text_that_is_recorded_again_holds_again(self) -> None:
        """Changed and noted, back again and cited anew, changed again: the first note is about another change."""
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        self.write("fee.md", RULE)
        self.at("2024-01-01T12:10:00Z")
        self.cite("fee", "fee.md")
        self.assertEqual(self.notes(), {})
        self.write("fee.md", "The fee is 5000.")
        self.assertEqual(self.stale()[0]["outdated_noticed_at"], "")
        self.at("2024-01-01T12:25:00Z")
        self.ok(refresh)
        self.assertEqual(self.stale()[0]["outdated_noticed_at"], "2024-01-01T12:25:00Z")

    def test_a_note_from_before_the_row_is_not_told_of_it(self) -> None:
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        path = self.kb / "dumps" / "note.sql"
        path.write_text(path.read_text(encoding="utf-8").replace("2024-01-01T12", "2023-05-05T12"), encoding="utf-8")
        self.assertEqual(self.stale()[0]["outdated_noticed_at"], "")

    def test_notes_of_two_clones_are_joined(self) -> None:
        self.write("copy.md", RULE)
        self.cite("copy", "copy.md")
        self.commit("2024-01-01T12:01:00Z")
        repo = self.kb.parent
        base = git(repo, "symbolic-ref", "--short", "HEAD")
        for branch, file, moment in (("one", "fee.md", "2024-01-01T12:20:00Z"), ("two", "copy.md", "2024-01-01T12:10:00Z")):
            git(repo, "checkout", "-q", "-b", branch, base)
            self.at(moment)
            for name in ("fee.md", "copy.md"):
                self.write(name, "The fee is 5000." if name == file or branch == "two" else RULE)
            self.ok(refresh)
            self.commit(moment)
        for mine, theirs in (("one", "two"), ("two", "one")):
            git(repo, "checkout", "-q", "--detach", mine)
            git(repo, "merge", "-q", "--no-edit", theirs)
            self.assertEqual(sorted(self.notes().values()), ["2024-01-01T12:10:00Z"] * 2)
            self.assertNotIn("FAIL C12", run(check, "--kb", str(self.kb))[1])
            self.ok(refresh)
            git(repo, "checkout", "-q", "-f", mine)


class OtherWaysTest(NoteCase):
    def test_a_kb_of_the_older_format_gets_none(self) -> None:
        old = self.root / "old" / "kb"
        self.kb = old
        self.ok(init, "--pack", "packs/code-repo", "--codec", "sqldump-2")
        self.ok(add_source, "docs", str(self.docs), "--kind", "doc")
        self.ok(fetch)
        self.cite("fee", "fee.md")
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        self.assertFalse((old / "dumps" / "note.sql").exists())
        self.assertNotIn("outdated_noticed_at", RefreshNotesTest.stale(self)[0])  # type: ignore[arg-type]

    def test_moving_ids_keeps_the_notes_and_the_format(self) -> None:
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        noted = self.notes()
        self.assertEqual(len(noted), 1)
        self.ok(migrate, "--ids", "--apply")
        self.assertEqual(self.notes(), noted)
        self.assertIn('"sqldump-3"', (self.kb / "kb.toml").read_text(encoding="utf-8"))

    def test_only_what_this_program_writes_is_read(self) -> None:
        self.write("fee.md", "The fee is 5000.")
        self.ok(refresh)
        path = self.kb / "dumps" / "note.sql"
        good = path.read_text(encoding="utf-8")
        for part, wrong in (("'stale'", "'lost'"), ("the original has changed", "private words"), ("docs|", "docs|x"), ("'2024-01-01T12:00:00Z'", "NULL")):
            self.assertIn(part, good)
            path.write_text(good.replace(part, wrong), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"note\.sql:1") as caught:
                self.rows()
            self.assertNotIn("private", str(caught.exception))

    @unittest.skipIf(os.name == "nt", "a link needs a right of its own there")
    def test_a_link_in_place_of_the_notes_is_refused(self) -> None:
        (self.root / "mine").write_text("private", encoding="utf-8")
        (self.kb / "dumps" / "note.sql").symlink_to(self.root / "mine")
        with self.assertRaisesRegex(ValueError, "note.sql is a link"):
            self.rows()


if __name__ == "__main__":
    unittest.main()
