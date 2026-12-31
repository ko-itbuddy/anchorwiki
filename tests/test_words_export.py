"""Export words through the read-only CLI and keep stable columns."""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import words
from tests.test_peers import run


class WordsExportTest(unittest.TestCase):
    def test_export_rejects_case_alias_of_kb_ancestor(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(root / "cache"), GUNGYE_WIKI_CONFIG_DIR=str(root / "settings")))
        kb = root / "wiki"
        shutil.copytree(Path(__file__).resolve().parents[1] / "examples/shop/kb", kb)
        alias = root / "WIKI"
        (alias / "nested").mkdir(parents=True)
        output = alias / "nested" / "export.tsv"
        samefile = os.path.samefile

        def same_object(left: Path, right: Path) -> bool:
            return (left == alias and right == kb) or samefile(left, right)

        # Preserve the spelling of the alias even on systems that canonicalize it.
        resolve = Path.resolve

        def spelled(path: Path, *args: bool, **kwargs: bool) -> Path:
            return path if path.is_relative_to(alias) else resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", spelled), mock.patch.object(os.path, "samefile", same_object):
            code, out = run(words, "--kb", str(kb), "--export", "--out", str(output))
        self.assertEqual(code, 1, out)
        self.assertIn("--out must be outside the KB", out)
        self.assertFalse(output.exists())

    def test_export_and_status_agree_and_leave_the_wiki_alone(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(root / "cache"), GUNGYE_WIKI_CONFIG_DIR=str(root / "settings")))
        kb = root / "kb"
        shutil.copytree(Path(__file__).resolve().parents[1] / "examples/shop/kb", kb)

        def snapshot() -> dict[str, tuple[int, int]]:
            return {path.relative_to(kb).as_posix(): (info.st_size, info.st_mtime_ns)
                    for path in kb.rglob("*") if path.is_file() and (info := path.stat())}

        def read(*options: str) -> str:
            code, out, *errors = run(words, "--kb", str(kb), *options)
            self.assertEqual(code, 0, (out, errors))
            return out

        read("--status")  # initialize the ordinary read lock and its metadata
        before = snapshot()
        tsv = read("--export", "--status", "passed")
        self.assertEqual(tsv, read("--export", "--status", "passed"))
        parsed = csv.DictReader(io.StringIO(tsv), delimiter="\t")
        rows = list(parsed)
        status = json.loads(read("--status", "passed"))
        self.assertGreater(status["count"], 0)
        self.assertEqual(len(rows), status["count"])
        self.assertEqual(parsed.fieldnames, ["keyword", "word", "verdict", "reason", "evidence", "confirmed"])
        self.assertTrue(all(row["verdict"] == "passed" for row in rows))

        file = root / "keywords.json"
        read("--export", "--format", "json", "--status", "passed", "--out", str(file))
        self.assertEqual(file.read_text(encoding="utf-8"), read("--export", "--status", "passed", "--json"))
        self.assertEqual(json.loads(file.read_text(encoding="utf-8")), rows)
        self.assertEqual(snapshot(), before)

        link = root / "inside-kb"
        try:
            link.symlink_to(kb, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise

        paths = [kb / "export.tsv"]
        if link.is_symlink():
            paths.append(link / "export.tsv")
        for output in paths:
            with self.subTest(output=output):
                code, out = run(words, "--kb", str(kb), "--export", "--out", str(output))
                self.assertEqual(code, 1, out)
                self.assertIn("--out must be outside the KB", out)
                self.assertFalse(output.exists())
        self.assertEqual(snapshot(), before)
