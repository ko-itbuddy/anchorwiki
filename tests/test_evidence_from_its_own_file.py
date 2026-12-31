"""Evidence of a web page or a paper is read from the file it was taken from and from no other. All values are invented."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from gungye_wiki.application.ingest_uc import chunk_rows  # noqa: E402
from gungye_wiki.application.query_uc import _text_of  # noqa: E402
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Rows, Source  # noqa: E402
from gungye_wiki.domain.pack_schema import ChunkerRule  # noqa: E402

PAGES = {
    "a-refund.txt": "Refunds take seven days.\n\nA refund needs\nthe receipt.\n",
    "b-parcel.txt": "Parcels leave on Monday.\n\nA parcel needs\nan address.\n",
    "more/c-parcel.md": "Parcels leave on Tuesday.\n",
}
PAPERS = {
    "lamps.txt": "[[page 1]]\nLamps are bright.\n\nLamps need oil.\n",
    "rivers_v2.txt": "[[page 1]]\nRivers are long.\n\nRivers need rain.\n",
    "more/lamps.md": "[[page 1]]\nOther lamps are dark.\n",
}
Piece = tuple[Locator, Anchor, str]


class OwnFileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.papers, self.pages = self.kb / "papers", self.kb / "snapshots"
        for folder, texts in ((self.pages, PAGES), (self.papers, PAPERS)):
            for name, text in texts.items():
                self.write(folder / name, text)
        self.adapters = {"web": WebEvidenceAdapter(str(self.pages)), "paper": PaperEvidenceAdapter()}
        self.sources = {
            "web": Source("pages", "web", "https://shop.example.invalid/"),
            "paper": Source("papers", "paper", str(self.papers)),
        }

    def write(self, file: Path, text: str) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")

    def pieces(self, kind: str) -> list[Piece]:
        """What ingest makes of the source."""
        rules = (ChunkerRule("pages", "web", ("*.txt", "*.md"), "web_sections"), ChunkerRule("papers", "paper", ("*.txt", "*.md"), "paper_paragraphs"))
        pack = replace(TomlPackLoader().load(str(ROOT / "packs" / "policy-docs")), chunkers=rules)
        src = self.sources[kind]
        source = {"name": src.name, "kind": kind, "location": src.location, "main_branch": None, "settings_json": "{}"}
        rows = Rows.empty()
        rows.set_table("source", [source])
        made, done = chunk_rows(LocalFS(ROOT), pack, {"none": NoneVersionControl()}, self.adapters, rows, kb_dir=str(self.kb))
        self.assertEqual(done.errors, [])
        return [(Locator(kind, json.loads(c["locator_json"])), Anchor(kind, json.loads(c["anchor_json"])), c["text"]) for c in made.table("chunk")]

    def old(self, kind: str) -> list[Piece]:
        """As a wiki has them whose evidence names no file: a paper got the version of its source."""
        return [
            (loc, Anchor(kind, {k: v if k != "version" else "v1" for k, v in gye.data.items() if k not in ("file", "snapshot")}), text)
            for loc, gye, text in self.pieces(kind)]

    def status(self, kind: str, piece: Piece) -> DriftStatus:
        return self.adapters[kind].is_current(self.sources[kind], piece[0], piece[1]).status

    def read(self, kind: str, piece: Piece) -> str:
        return self.adapters[kind].read(self.sources[kind], piece[0], piece[1])

    def all_from_their_own(self, kind: str, pieces: list[Piece], count: int) -> None:
        self.assertEqual(len(pieces), count)
        for piece in pieces:
            with self.subTest(piece[2]):
                self.assertEqual(self.read(kind, piece), piece[2])
                self.assertEqual(self.status(kind, piece), DriftStatus.SAME)

    def test_the_second_page_is_read_from_its_own_file(self) -> None:
        pieces = self.pieces("web")
        self.all_from_their_own("web", pieces, 5)
        self.assertEqual({gye.data["snapshot"] for _, gye, _ in pieces}, set(PAGES))

    def test_the_second_paper_is_read_from_its_own_file(self) -> None:
        pieces = self.pieces("paper")
        self.all_from_their_own("paper", pieces, 5)
        self.assertEqual({(gye.data["file"], gye.data["version"]) for _, gye, _ in pieces},
                         {("lamps.txt", "v1"), ("rivers_v2.txt", "v2"), ("more/lamps.md", "v1")})

    def test_evidence_without_a_file_is_found_by_its_hash(self) -> None:
        for kind in ("web", "paper"):
            self.all_from_their_own(kind, self.old(kind), 5)

    def test_evidence_without_a_file_whose_text_is_nowhere_could_not_be_checked(self) -> None:
        for kind, file in (("web", self.pages / "b-parcel.txt"), ("paper", self.papers / "rivers_v2.txt")):
            pieces = self.old(kind)
            self.write(file, file.read_text(encoding="utf-8") + "\nOne more line.\n")
            lost = [piece for piece in pieces if piece[2] in PAGES["b-parcel.txt"] + PAPERS["rivers_v2.txt"]]
            self.assertEqual(len(lost), 2)
            for piece in pieces:
                with self.subTest(piece[2]):
                    self.assertEqual(self.status(kind, piece), DriftStatus.UNCHECKED if piece in lost else DriftStatus.SAME)
                    if piece in lost:
                        self.assertRaises(ValueError, self.read, kind, piece)

    def test_a_text_with_another_hash_is_not_shown(self) -> None:
        for kind, file in (("web", self.pages / "b-parcel.txt"), ("paper", self.papers / "rivers_v2.txt")):
            pieces = [piece for piece in self.pieces(kind) if file.name in (piece[1].data.get("snapshot"), piece[1].data.get("file"))]
            self.assertEqual(len(pieces), 2)
            self.write(file, file.read_text(encoding="utf-8").replace("long", "short").replace("Monday.", "Monday. Or later."))
            for piece in pieces:
                with self.subTest(piece[2]):
                    self.assertRaises((ValueError, FileNotFoundError), self.read, kind, piece)
                    self.assertIn(self.status(kind, piece), (DriftStatus.CHANGED, DriftStatus.MOVED))
            file.unlink()
            for piece in pieces:
                with self.subTest(piece[2], file="gone"):
                    self.assertRaises(FileNotFoundError, self.read, kind, piece)
                    self.assertEqual(self.status(kind, piece), DriftStatus.GONE)

    def test_a_kept_text_is_not_given_for_another_state_of_its_file(self) -> None:
        class Kept(dict):
            def get(self, key: str, path: str) -> str | None:
                return super().get(key)

            def put(self, key: str, path: str, text: str, meta: object, full_text: str) -> None:
                self[key] = text

        file, kept, seen = self.papers / "rivers_v2.txt", Kept(), []
        for text in ("Rivers are long.", "Rivers are wide."):
            self.write(file, f"[[page 1]]\n{text}\n")
            loc, gye, _ = next(piece for piece in self.pieces("paper") if piece[1].data["file"] == file.name)
            seen.append(_text_of((self.adapters["paper"], self.sources["paper"], loc, gye), kept))
        self.assertEqual(seen, [("Rivers are long.", ""), ("Rivers are wide.", "")])

    def test_two_papers_are_no_versions_of_each_other(self) -> None:
        lamps = next(piece for piece in self.pieces("paper") if piece[1].data["file"] == "lamps.txt")
        self.assertEqual(self.status("paper", lamps), DriftStatus.SAME)
        self.write(self.papers / "lamps_v2.txt", "[[page 1]]\nLamps are dim.\n")
        drift = self.adapters["paper"].is_current(self.sources["paper"], lamps[0], lamps[1])
        self.assertEqual((drift.status, drift.new_anchor.data["file"]), (DriftStatus.SUPERSEDED, "lamps_v2.txt"))
        self.assertEqual(self.read("paper", lamps), lamps[2])

    def test_a_new_citation_names_its_file_or_is_refused(self) -> None:
        web, paper = self.adapters["web"], self.adapters["paper"]
        page = web.anchor(self.sources["web"], web.parse("https://shop.example.invalid/parcel#A parcel needs an address."))
        self.assertEqual(page.data["snapshot"], "b-parcel.txt")
        named = paper.anchor(self.sources["paper"], paper.parse("rivers_v2.txt#p1:2"))
        self.assertEqual((named.data["file"], named.data["version"]), ("rivers_v2.txt", "v2"))
        with self.assertRaisesRegex(ValueError, "2 saved pages"):
            web.anchor(self.sources["web"], web.parse("https://shop.example.invalid/parcel#Parcels leave on"))
        with self.assertRaisesRegex(ValueError, "several papers"):
            paper.anchor(self.sources["paper"], paper.parse("arXiv:2612.00001#p1:1@v1"))


if __name__ == "__main__":
    unittest.main()
