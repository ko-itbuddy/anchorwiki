"""The first search after a change cuts a source into chunks again only when that could change something.

Every test compares the view with one that was made without anything kept, row by row.
"""

from __future__ import annotations

import random
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tests  # noqa: E402, F401 - settings of its own
from first_search_case import FirstSearchCase, checked_view  # noqa: E402
from gungye_wiki.adapters.cache import view_cache  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.store.following import FollowingStore, SeededStore  # noqa: E402
from gungye_wiki.application import view_uc  # noqa: E402
from gungye_wiki.domain.faults import RowsRefused  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, DumpFormatError, Rows  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from scripts import _wiring  # noqa: E402
from test_fresh_read import git  # noqa: E402

BOTH = ["app", "guide"]


class CutCase(FirstSearchCase):
    """`app` (code) and `guide` (documents) are read from a remote; `notes` is a plain folder, which a search never cuts."""

    def _write_kb_toml(self, pack: Path) -> None:
        super()._write_kb_toml(pack)
        toml = self.kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace('"sqldump"', f'"{DEFAULT_FORMAT}"'), encoding="utf-8")

    def index(self) -> None:
        if not any(s["name"] == "guide" for s in WikiCodec().read(str(self.kb / "dumps")).table("source")):
            self.ok("add_source", "guide", str(self.user / "docs"), "--kind", "doc", "--branch", "main")
        super().index()

    def cut(self, what: str, broken: bool = False) -> list[str]:
        """The sources that this search cut again. What it sees is what a search without anything kept sees.

        `broken`: the rows may be ones that no search accepts; then both have to say the same about them."""
        names: list[str] = []
        real, opened = view_uc.chunk_rows, view_uc.open_view

        def noted(*args, **kwargs):
            names.append(kwargs["source_filter"])
            return real(*args, **kwargs)

        def dated(fs, codec, clock, *args, **kwargs):
            view, errors = opened(fs, codec, clock, *args, **kwargs)
            if view is not None:
                folder, now = kwargs["dump_dir"], clock.now()
                with codec.look(folder) as look:
                    rows = look.everything()
                keys = [row_key_for_row(table, r) for table in ("node", "edge") for r in rows.table(table)] + ["node:none"]
                self.assertEqual(view_uc.dates_of(view, codec, folder, keys[-1:], now), codec.record_dates(folder, keys[-1:], now), what)
                nodes = [k for k in keys[:-1] if k.startswith("node:")]  # rows only: for another key the dumps may be asked
                stored = codec.record_dates(folder, keys, now)
                with mock.patch.object(codec, "record_dates", side_effect=AssertionError("the dumps were read again")):
                    self.assertEqual(view_uc.dates_of(view, codec, folder, nodes, now), {k: stored[k] for k in nodes}, what)
                self.assertEqual(view_uc.dates_of(view, codec, folder, keys, now), stored, what)
            return view, errors

        with mock.patch.object(view_uc, "chunk_rows", noted), mock.patch.object(view_uc, "open_view", dated):
            short = checked_view(self.kb, keep=True)
        self.assertEqual(short, checked_view(self.kb, keep=False), what)
        if not broken:
            self.assertNotIn("errors", short, what)
        self.seen = short
        return names

    def edit(self, change: Callable[[Rows], None]) -> None:
        codec = WikiCodec()
        rows = codec.read(str(self.kb / "dumps"))
        change(rows)
        codec.write(str(self.kb / "dumps"), rows)

    def another_word(self, word: str = "x") -> None:
        """A change that has nothing to do with the sources: the kept view does not fit any more."""
        self.edit(lambda rows: rows.upsert("concept", {"key": word, "phrase": word, "confidence": "heuristic"}))

    def by_hand(self, table: str, change: Callable[[list[str]], list[str]]) -> None:
        path = self.kb / "dumps" / f"{table}.sql"
        before = path.read_text(encoding="utf-8").splitlines(keepends=True)
        after = change(before)
        self.assertNotEqual(before, after)
        path.write_text("".join(after), encoding="utf-8", newline="\n")

    def numbers_of(self, source: str) -> list[str]:
        """The row numbers of the passages of a source: the files with the values of a passage name it by them."""
        text = (self.kb / "dumps" / "chunk.sql").read_text(encoding="utf-8")
        return [line.rsplit("'", 2)[1] for line in text.splitlines() if f", '{source}', " in line]

    def take_out(self, choose: Callable[[list[str]], int]) -> None:
        """Takes one passage out by hand: its line, and the lines of the other files that hold values of it."""
        taken: list[str] = []

        def change(lines: list[str]) -> list[str]:
            at = choose(lines)
            taken.append(lines[at].rsplit("'", 2)[1])
            return lines[:at] + lines[at + 1 :]

        self.by_hand("chunk", change)
        of_it = f"VALUES ('{taken[0]}', "
        for path in sorted((self.kb / "dumps").glob("chunk_*.sql")):
            if of_it in path.read_text(encoding="utf-8"):
                self.by_hand(path.stem, lambda lines: [line for line in lines if of_it not in line])

    def there(self, chunk_id: str) -> bool:
        return any(chunk_id == row.get("chunk_id") for table in self.seen["full"] for row in table)


def first_of(source: str) -> Callable[[list[str]], int]:
    return lambda lines: next(i for i, line in enumerate(lines) if f", '{source}', " in line)


def old_chunk(source: str, confidence: str) -> Callable[[Rows], None]:
    """A chunk that the source no longer has, and a link from it."""
    def change(rows: Rows) -> None:
        chunk = next(c for c in rows.table("chunk") if c["source"] == source)
        rows.upsert("chunk", {**chunk, "chunk_id": "old", "text": "def gone(): ..."})
        rows.upsert("chunk_node", {"chunk_id": "old", "node_id": rows.table("node")[0]["id"], "origin": "agent", "confidence": confidence})

    return change


class CutTest(CutCase):
    def test_a_kept_view_knows_the_dates_of_its_nodes(self) -> None:
        self.another_word()
        self.cut("made")
        with mock.patch.object(view_uc, "build_view", side_effect=AssertionError("the kept view was not used")):
            self.assertNotIn("errors", checked_view(self.kb, keep=True))
        self.edit(lambda rows: rows.upsert("node", {**rows.table("node")[0], "summary": "said otherwise"}))
        self.by_hand("node", lambda lines: [x.replace("said otherwise", "by hand") for x in lines])
        self.cut("changed by hand")
        self.cut("the same, kept")

    def test_a_changed_row_cuts_nothing_again(self) -> None:
        self.another_word()
        self.assertEqual(self.cut("a new word"), [])
        self.another_word("y")
        self.assertEqual(self.cut("what was left alone is still known"), [])

    def test_a_commit_is_cut_until_it_is_ingested(self) -> None:
        self.push({"docs/guide.md": "# Refund rule\n\nThe refund window is ten days.\n"})
        for turn in ("first", "again"):  # the chunks in the KB are older than the source: nothing is settled
            self.another_word(turn)
            self.assertIn("guide", self.cut(turn))
        self.index()
        self.cut("ingested")
        self.another_word("later")
        self.assertEqual(self.cut("settled"), [])

    def test_a_chunk_that_was_taken_out_by_hand_comes_back(self) -> None:
        self.take_out(first_of("app"))
        self.assertEqual(self.cut("a line less"), ["app"])

    def test_a_chunk_that_was_renamed_by_hand_gets_its_id_back(self) -> None:
        rows = WikiCodec().read(str(self.kb / "dumps"))
        old = next(c["chunk_id"] for c in rows.table("chunk") if c["source"] == "app")
        for table in ("chunk", "chunk_node"):
            if any(old in row.values() for row in rows.table(table)):
                self.by_hand(table, lambda lines: [x.replace(f"'{old}'", f"'{old}0'") for x in lines])
        self.assertEqual(self.cut("another id"), ["app"])
        self.assertTrue(self.there(old))

    def test_a_place_that_was_edited_by_hand_is_noticed(self) -> None:
        import json

        def move_line(rows: Rows) -> None:
            one = next(c for c in rows.table("chunk") if c["source"] == "app")
            loc = json.loads(one["locator_json"])
            loc["line"] = 2
            rows.upsert("chunk", {**one, "locator_json": json.dumps(loc)})

        self.edit(move_line)
        self.assertEqual(self.cut("another place"), ["app"])

        of_app = tuple(f"VALUES ('{number}', " for number in self.numbers_of("app"))
        self.by_hand("chunk_locator", lambda lines: [x.replace(", 1, ", ", 2, ", 1) if any(one in x for one in of_app) else x for x in lines])
        for keep in (True, False):
            with self.assertRaises(DumpFormatError) as caught:
                checked_view(self.kb, keep=keep)
            said = str(caught.exception)
            self.assertIn("chunk.sql", said)
            self.assertIn("chunk_locator.sql", said)
            self.assertIn("migrate.py --merge", said)

    def test_a_reviewed_chunk_stays_only_as_long_as_its_review(self) -> None:
        self.edit(old_chunk("app", "confirmed"))
        self.assertEqual(self.cut("reviewed"), ["app"])
        self.assertTrue(self.there("old"))
        self.another_word()
        self.assertEqual(self.cut("still reviewed"), [])
        self.assertTrue(self.there("old"))
        self.edit(old_chunk("app", "heuristic"))
        self.assertEqual(self.cut("no longer reviewed"), ["app"])
        self.assertFalse(self.there("old"))

    def test_evidence_on_a_link_holds_a_chunk_like_a_review(self) -> None:
        def proof(rows: Rows) -> dict:
            link = next(r for r in rows.table("chunk_node") if r["chunk_id"] == "old")
            some = next(e for e in rows.table("evidence") if e["source"] == "app")
            return {**some, "row_key": row_key_for_row("chunk_node", link), "seq": 1}

        def with_proof(rows: Rows) -> None:
            old_chunk("app", "heuristic")(rows)
            rows.upsert("evidence", proof(rows))

        self.edit(with_proof)
        self.assertEqual(self.cut("evidence on the link"), ["app"])
        self.assertTrue(self.there("old"))
        self.edit(lambda rows: rows.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] != proof(rows)["row_key"]]))
        self.assertEqual(self.cut("the evidence is gone"), ["app"])
        self.assertFalse(self.there("old"))

    def test_a_source_that_is_registered_otherwise(self) -> None:
        self.edit(lambda rows: rows.upsert("source", {**rows.get("source", ("app",)), "settings_json": '{"version":"v2"}'}))
        self.assertEqual(self.cut("other settings"), ["app"])


class OtherStateTest(CutCase):
    def test_checkout_and_merge_in_the_kb_repository(self) -> None:
        git(self.kb, "init", "-q", "-b", "main")
        (self.kb / ".gitignore").write_text("kb.db*\n.state/\n", encoding="utf-8")
        git(self.kb, "add", "-A")
        git(self.kb, "commit", "-qm", "start")
        git(self.kb, "checkout", "-qb", "side")
        self.take_out(first_of("app"))
        git(self.kb, "commit", "-qam", "a chunk less")
        self.assertEqual(self.cut("the side branch"), ["app"])
        git(self.kb, "checkout", "-q", "main")
        self.cut("back on main")
        self.another_word()
        git(self.kb, "commit", "-qam", "a word")
        self.assertEqual(self.cut("a word on main"), [])
        git(self.kb, "merge", "-q", "--no-edit", "side")
        self.assertEqual(self.cut("merged"), ["app"])

    def test_another_program_cuts_everything(self) -> None:
        self.another_word()
        with mock.patch.object(view_cache, "program_id", lambda: "another program"):
            self.assertEqual(self.cut("another program"), BOTH)

    def test_another_pack_cuts_everything(self) -> None:
        self.another_word()
        real = _wiring.TomlPackLoader.load

        def other(loader, path, **how):
            pack = real(loader, path, **how)
            object.__setattr__(pack, "raw_fingerprint", "another pack")
            return pack

        with mock.patch.object(_wiring.TomlPackLoader, "load", other):
            self.assertEqual(self.cut("another pack"), BOTH)

    def test_a_source_without_a_state_is_always_cut(self) -> None:
        with mock.patch.object(CodeEvidenceAdapter, "state", lambda adapter, src: None):
            for word in ("one", "two"):
                self.another_word(word)
                self.assertIn("app", self.cut(word))

    def test_a_commit_elsewhere_in_the_repository_is_still_looked_at(self) -> None:
        self.push({"other/file.txt": "nothing here"})
        self.assertIn("app", self.cut("another commit"))

    def test_a_check_that_failed_leaves_no_note(self) -> None:
        self.take_out(first_of("app"))
        with mock.patch.object(SeededStore, "rebuild", side_effect=RowsRefused(["wrong"])), \
                mock.patch.object(FollowingStore, "rebuild", side_effect=RowsRefused(["wrong"])):
            self.assertEqual(checked_view(self.kb, keep=True), {"errors": ["wrong"]})
        self.assertEqual(self.cut("after it"), ["app"])


class RandomTest(CutCase):
    ROUNDS = 20
    SEED = 20261223

    def test_random_changes(self) -> None:
        """Each round changes rows, lines, reviews or sources; `cut` compares every row."""
        rnd = random.Random(self.SEED)
        saved: dict[Path, bytes] = {}

        def line_out() -> None:
            self.take_out(lambda lines: rnd.randrange(len(lines)))

        def review() -> None:
            def change(rows: Rows) -> None:
                chunk, node = rnd.choice(rows.table("chunk")), rnd.choice(rows.table("node"))
                rows.upsert("chunk_node", {"chunk_id": chunk["chunk_id"], "node_id": node["id"], "origin": "agent",
                                           "confidence": rnd.choice(["confirmed", "heuristic"])})
            self.edit(change)

        def old() -> None:
            self.edit(old_chunk(rnd.choice(BOTH), rnd.choice(["confirmed", "heuristic"])))

        def summary() -> None:
            self.edit(lambda rows: rows.upsert("node", {**rnd.choice(rows.table("node")), "summary": f"s{rnd.random()}"}))

        def commit() -> None:
            if rnd.random() < 0.5:
                self.push({f"docs/{rnd.choice(['guide', 'more'])}.md": f"# Rule\n\nDay {rnd.random()}.\n"})
            else:
                self.push({f"code/{rnd.choice(['alpha', 'beta'])}.py": f"def alpha_first(a):\n    return {rnd.random()}\n"})

        def swap() -> None:
            """Like a checkout: the files are those of an earlier round."""
            now = {p: p.read_bytes() for p in (self.kb / "dumps").glob("*.sql")}
            for path, data in saved.items():
                path.write_bytes(data)
            saved.update(now)

        steps = [line_out, review, old, summary, commit, swap]
        left = wrong = 0
        for n in range(self.ROUNDS):
            step = rnd.choices(steps, [2, 3, 2, 5, 1, 2])[0]
            step()
            left += len(BOTH) - len(self.cut(f"round {n}: {step.__name__}", broken=True))
            wrong += "errors" in self.seen
        self.assertGreater(left, self.ROUNDS // 3)  # else the short way was hardly tried
        self.assertLess(wrong, self.ROUNDS // 2)


if __name__ == "__main__":
    unittest.main()
