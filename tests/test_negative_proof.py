"""Tests for canary-verified exhaustive search, negative proofs, cleanup canaries, and self-recursion."""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated test settings

from gungye_wiki.adapters.originals_read import read_as_text  # noqa: E402
from gungye_wiki.application.negative_proof_uc import (  # noqa: E402
    BROKEN, FOUND, NONE, NOT_PROVED, Control, SourceSearched, build_negative_proof, cited_places, is_negative_proof_stale,
    search_source, verdict, verify_cleanup_canary,
)
from gungye_wiki.application.removal_uc import verify_before_cleanup  # noqa: E402
from gungye_wiki.ports.originals import NOT_TEXT, Listing, ReadFile  # noqa: E402
from scripts import add_source, extract, fetch, ingest, init, search_originals  # noqa: E402
from tests.test_map_kb import commit, git, run  # noqa: E402

CODE = "def save_order(order):\n    return order.total_amount\n"
CONTROL = Control("a.py", "def save_order(order):", "node:fn.app/a.py::save_order")


class Folder:
    """Originals held in memory. `given`: what `texts` really hands out, for a way of reading that is wrong.
    `closed`: path -> why it is not opened."""

    def __init__(
        self, files: dict[str, bytes], given: dict[str, bytes] | None = None, listed: tuple[str, ...] | None = None,
        closed: dict[str, str] | None = None,
    ) -> None:
        self.given = files if given is None else given
        self.paths = tuple(files) if listed is None else listed
        self.closed = closed or {}

    def listed(self, name: str) -> Listing:
        return Listing("aaa111", self.paths)

    def texts(self, name: str, commit: str, paths) -> list[ReadFile]:
        return [ReadFile(p, None, self.closed[p]) if p in self.closed else read_as_text(p, self.given[p]) for p in paths]

    def lines(self, name: str, commit: str, path: str) -> list[str]:
        return []


def searched(originals: Folder, term: str, controls=(CONTROL,), evidence=()) -> SourceSearched:
    return search_source(originals, "app", originals.listed("app"), term, controls, cited_places(evidence))


class TestNegativeProof(unittest.TestCase):
    def test_a_wrong_way_of_searching_never_says_none(self) -> None:
        files = {"a.py": CODE.encode(), "b.py": b"x = 1\n"}
        for name, wrong in (
            ("the texts come back empty", Folder(files, given={"a.py": b"", "b.py": b""})),
            ("the file of the control is not listed", Folder(files, listed=("b.py",))),
            ("another file is read for it", Folder(files, given={"a.py": b"x = 1\n", "b.py": b"x = 1\n"})),
        ):
            with self.subTest(name):
                result = searched(wrong, "never_written")
                self.assertEqual(verdict([result]), BROKEN)
                with self.assertRaises(ValueError):
                    build_negative_proof("never_written", [result])
                self.assertNotIn("stands nowhere", search_originals.as_text("never_written", [result]))

    def test_what_is_not_read_never_counts_as_none(self) -> None:
        files = {"a.py": CODE.encode()}
        self.assertEqual(verdict([searched(Folder(files), "never_written")]), NONE)
        for why, originals in (
            ("closed", Folder({**files, "kept.txt": b"A=1\n"}, closed={"kept.txt": "closed by its name"})),
            ("not UTF-8", Folder({**files, "latin.py": b"name = '\xe9'\n"})),
            ("kept elsewhere", Folder({**files, "big.bin": b"version https://git-lfs.github.com/spec/v1\n"})),
        ):
            with self.subTest(why):
                self.assertEqual(verdict([searched(originals, "never_written")]), NOT_PROVED)
        picture = searched(Folder({**files, "p.png": b"\x89PNG\0\0"}), "never_written")
        self.assertEqual((picture.not_text, picture.unread, verdict([picture])), (1, [], NONE))
        self.assertEqual(read_as_text("p.png", b"\0").why, NOT_TEXT)
        self.assertEqual(verdict([searched(Folder(files), "never_written", controls=())]), NOT_PROVED)
        down = SourceSearched("web", problem="its origin did not answer")
        self.assertEqual(verdict([searched(Folder(files), "never_written"), down]), NOT_PROVED)

    def test_a_document_is_read_only_as_far_as_it_was(self) -> None:
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("word/document.xml", "<document><body><p><r><t>shown in the body</t></r></p></body></document>")
            archive.writestr("word/header1.xml", "<hdr><p><r><t>only in the </t></r><r><t>header</t></r></p></hdr>")
        files = {"a.py": CODE.encode(), "d.docx": packed.getvalue()}
        result = searched(Folder(files), "only in the header")
        self.assertEqual((verdict([result]), result.new), (FOUND, [("d.docx", 0)]))
        for name, content in (("broken.docx", b"no archive"), ("old.doc", b"\xd0\xcf\0\0")):
            with self.subTest(name):
                self.assertEqual(verdict([searched(Folder({**files, name: content}), "never_written")]), NOT_PROVED)

    def test_found_places_are_split_by_whether_a_row_points_there(self) -> None:
        files = {"a.py": CODE.encode(), "b.py": b"# Total_Amount again\n"}
        rows = [{"kind": "code", "locator_json": '{"path":"a.py","line":1,"line_end":2}', "anchor_json": "{}"}]
        result = searched(Folder(files), "total_amount", evidence=rows)
        self.assertEqual((verdict([result]), result.found, result.new), (FOUND, [("a.py", 2)], [("b.py", 1)]))

    def test_a_stored_none_turns_stale_when_a_source_changes(self) -> None:
        proof = build_negative_proof("never_written", [searched(Folder({"a.py": CODE.encode()}), "never_written")])
        self.assertFalse(is_negative_proof_stale(proof, {"app": "aaa111"}))
        for now in ({"app": "bbb222"}, {}, {"app": "aaa111", "new": "ccc"}):
            self.assertTrue(is_negative_proof_stale(proof, now), now)


class TheCommand(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kb, app = str(self.root / "kb"), self.root / "app"
        app.mkdir()
        git(app, "init", "-b", "main")
        commit(app, {"a.py": CODE, "notes.md": "the total_amount of an order\n"})
        for script, *args in ((init, "--pack", str(ROOT / "packs" / "code-repo")), (add_source, "app", str(app), "--kind", "code")):
            done = run(script.main, *args, "--kb", self.kb)
            self.assertEqual(done[0], 0, done)

    def search(self, words: str) -> tuple[int, str]:
        code, out, err = run(search_originals.main, words, "--kb", self.kb)
        return code, out + err

    def test_without_a_row_nothing_is_proved_and_with_one_it_is(self) -> None:
        code, out = self.search("never_written")
        self.assertEqual(code, 3, out)
        self.assertIn("no control", out)
        for script in (fetch, ingest, extract):  # the tool writes the function with the lines it stands on
            done = run(script.main, "--kb", self.kb)
            self.assertEqual(done[0], 0, done)
        code, out = self.search("never_written")
        self.assertEqual(code, 0, out)
        self.assertIn("stands nowhere in the 1 registered source(s)", out)
        self.assertIn("control found: a.py", out)
        code, out = self.search("TOTAL_AMOUNT")
        self.assertEqual(code, 0, out)
        self.assertIn("app:a.py:2", out.split("not known yet")[0])
        self.assertIn("app:notes.md:1", out.split("not known yet")[1])

    def test_cleanup_canary_blocks_when_known_item_is_missed(self) -> None:
        ok, missed = verify_cleanup_canary(["a.py", "b.py"], lambda p: p == "a.py")
        self.assertFalse(ok)
        self.assertEqual(missed, ["b.py"])
        ok2, missed2 = verify_cleanup_canary(["a.py", "b.py"], lambda _p: True)
        self.assertTrue(ok2)
        self.assertEqual(missed2, [])

    def test_verify_before_cleanup_refuses_when_canary_fails(self) -> None:
        ok, err = verify_before_cleanup([], lambda _p: True)
        self.assertFalse(ok)
        self.assertIn("no known-present sample", err)
        ok2, err2 = verify_before_cleanup(["a.py", "b.py"], lambda p: p == "a.py")
        self.assertFalse(ok2)
        self.assertIn("b.py", err2)
        ok3, err3 = verify_before_cleanup(["a.py", "b.py"], lambda _p: True)
        self.assertTrue(ok3)
        self.assertEqual(err3, "")


if __name__ == "__main__":
    unittest.main()
