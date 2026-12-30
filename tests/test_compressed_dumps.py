"""Stored SQL is unchanged by its representation in Git."""

import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kagkit.adapters.codec.compression import decode, dump_options, encode, read_dump, representation
from kagkit.adapters.codec.journal import _journal_dir, _replace
from kagkit.adapters.codec.light_check import check_merged
from kagkit.adapters.git_merge import _held_in_commit, _read_commit_blob
from scripts import answer, build, check, update
from tests.test_fresh_read import git
from tests.test_map_kb import run
from tests.two_computers import WORD, TwoComputers


class CompressionTest(unittest.TestCase):
    def test_write_caps_and_staged_validation_preserve_prior_dumps(self) -> None:
        modes = ["none", "gzip"]
        if importlib.util.find_spec("compression") is not None:
            modes.append("zstd")
        kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        dumps = kb / "dumps"
        dumps.mkdir()
        tables = ("chunk", "node")
        boundary = b"abc\ndef\n"
        too_much, long_line = b"a\nb\nc\nd\ne", b"abcd\n"
        for mode in modes:
            with self.subTest(mode=mode):
                (kb / "kb.toml").write_text(f'codec = "sqldump-6"\n[dumps]\ncompression = "{mode}"\n', encoding="utf-8")
                oversized_staged = encode(too_much, mode)
                with patch("kagkit.adapters.codec.compression.MAX_DUMP_BYTES", 8), patch(
                    "kagkit.adapters.codec.compression.MAX_LINE_BYTES", 4,
                ):
                    packed = encode(boundary, mode)
                    self.assertEqual(representation(packed), mode)
                    _replace(dumps, tables, {"chunk.sql": b"old\n", "node.sql": boundary})
                    self.assertEqual(read_dump(dumps / "node.sql"), boundary)
                    prior = {path.name: path.read_bytes() for path in dumps.iterdir()}
                    for data, message in (
                        (too_much, "dump exceeds 8 decompressed bytes"),
                        (long_line, "dump line exceeds 4 decompressed bytes"),
                    ):
                        with self.assertRaisesRegex(ValueError, message):
                            encode(data, mode)
                        with self.assertRaisesRegex(ValueError, rf"^node\.sql: {message}$"):
                            _replace(dumps, tables, {"chunk.sql": b"new\n", "node.sql": data})
                        self.assertEqual({path.name: path.read_bytes() for path in dumps.iterdir()}, prior)
                        self.assertFalse(_journal_dir(dumps).exists())
                    with patch("kagkit.adapters.codec.compression.encode", side_effect=[packed, oversized_staged]):
                        with self.assertRaisesRegex(ValueError, r"^node\.sql: dump exceeds 8 decompressed bytes$"):
                            _replace(dumps, tables, {"chunk.sql": boundary, "node.sql": boundary})
                    self.assertEqual({path.name: path.read_bytes() for path in dumps.iterdir()}, prior)
                    self.assertFalse(_journal_dir(dumps).exists())

    def test_merge_refuses_an_oversized_git_blob_before_reading_it(self) -> None:
        stream = io.BytesIO(b"a blob 65\n")
        with patch("kagkit.adapters.git_merge.MAX_DUMP_BYTES", 64):
            with self.assertRaisesRegex(ValueError, "Git blob exceeds 64 bytes"):
                _read_commit_blob(stream, "dumps/node.sql", b"a")
        self.assertEqual(stream.tell(), len(b"a blob 65\n"))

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
    def test_line_boundary_matches_in_light_check_build_and_merge(self) -> None:
        modes = ("gzip", "zstd") if importlib.util.find_spec("compression") is not None else ("gzip",)
        with self.on("one") as kb:
            dumps = kb / "dumps"
            files = {f: read_dump(f) for f in dumps.rglob("*.sql")}
            path, data = max(files.items(), key=lambda item: max(map(len, item[1].splitlines(keepends=True)), default=0))
            longest = max(map(len, data.splitlines(keepends=True)))
            label = f"dump line exceeds {longest - 1} decompressed bytes"
            for mode in modes:
                with self.subTest(mode=mode):
                    path.write_bytes(encode(data, mode))
                    git(kb, "add", str(path))
                    git(kb, "commit", "-qm", f"store {mode}")
                    with patch("kagkit.adapters.codec.compression.MAX_LINE_BYTES", longest):
                        check_merged(kb, "installed")
                        self.assertIn(data, _held_in_commit(kb, "HEAD").values())
                        made, out, err = run(build.main, "--kb", str(kb))
                        self.assertEqual(made, 0, (out, err))
                    clone = f"line-cap-{mode}"
                    self.clone(clone, "wiki", "rules")
                    with patch("kagkit.adapters.codec.compression.MAX_LINE_BYTES", longest - 1):
                        with self.assertRaisesRegex(ValueError, label):
                            check_merged(kb, "installed")
                        with self.assertRaisesRegex(ValueError, label):
                            _held_in_commit(kb, "HEAD")
                        with self.on(clone) as fresh:
                            made, out, err = run(build.main, "--kb", str(fresh))
                        self.assertEqual(made, 1, (out, err))
                        self.assertIn(label, err)
                        self.assertNotIn("Traceback", err)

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
