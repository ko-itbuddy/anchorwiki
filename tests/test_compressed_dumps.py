"""Stored SQL is unchanged by its representation in Git."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from kagkit.adapters.codec.compression import decode, dump_options, encode, read_dump, representation
from kagkit.adapters.codec.light_check import check_merged
from scripts import answer, build, check, update
from tests.test_fresh_read import git
from tests.two_computers import WORD, TwoComputers


class CompressionTest(unittest.TestCase):
    def test_caps_corrupt_input_and_links(self) -> None:
        for mode in ("none", "gzip"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "exceeds 30 decompressed bytes"):
                    decode(encode(b"x" * 256, mode), "chunk.sql", cap=30)
        with self.assertRaisesRegex(ValueError, "corrupt dump"):
            decode(encode(b"line", "gzip")[:-5], "chunk.sql")
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        head, link = base / "source.sql", base / "link.sql"
        head.write_bytes(b"")
        link.symlink_to(head)
        with self.assertRaisesRegex(ValueError, "regular file"):
            read_dump(link)

    def test_zstd_round_trip_or_explicit_error(self) -> None:
        data = b"one line\nanother line\n" * 100
        if importlib.util.find_spec("compression") is not None:
            packed = encode(data, "zstd")
            self.assertEqual(representation(packed), "zstd")
            self.assertEqual(decode(packed, "chunk.sql"), data)
        else:
            base = Path(self.enterContext(tempfile.TemporaryDirectory()))
            (base / "kb.toml").write_text('codec = "sqldump-6"\n[dumps]\ncompression = "zstd"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "requires Python"):
                dump_options(base)


class CompressedWikiTest(TwoComputers):
    def test_round_trip_of_existing_wiki(self) -> None:
        modes = ("gzip", "zstd") if importlib.util.find_spec("compression") is not None else ("gzip",)
        for mode in modes:
            with self.subTest(mode=mode):
                self._round_trip(mode)

    def _round_trip(self, mode: str) -> None:
        with self.on("one") as kb:
            dumps = kb / "dumps"
            config = kb / "kb.toml"
            before = {f.relative_to(dumps): read_dump(f) for f in dumps.rglob("*.sql")}
            old = config.read_text(encoding="utf-8").split("\n[dumps]")[0]
            config.write_text(old + f'\n[dumps]\ncompression = "{mode}"\n', encoding="utf-8")
        expected = self.does("one", answer, WORD)
        self.does("one", update)
        with self.on("one") as kb:
            self.assertIn("textconv", (dumps / ".gitattributes").read_text(encoding="utf-8"))
            self.assertTrue(all(representation((dumps / name).read_bytes()) == mode for name in before))
            self.assertEqual({name: read_dump(dumps / name) for name in before}, before)
            check_merged(kb, "installed")
            git(kb, "add", "-A")
            git(kb, "commit", "-qm", "compressed dumps")
        computer = f"clone-{mode}"
        self.clone(computer, "wiki", "rules")
        self.does(computer, build)
        self.does(computer, check, "--as-merged")
        actual = self.does(computer, answer, WORD)
        self.assertEqual([line for line in actual.splitlines() if WORD in line],
                         [line for line in expected.splitlines() if WORD in line])
