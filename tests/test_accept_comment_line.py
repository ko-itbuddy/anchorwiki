from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.accepted_lines import STORE_NAME, advice, comment_spans, read_accepted, remember_line
from kagkit.domain.chunking import RawChunk
from kagkit.domain.pieces import comment_line_hash, without_sensitive


class AcceptCommentLineTest(unittest.TestCase):
    path = "module.py"
    source = "code"

    def scan(self, text: str, accepted: frozenset[str] = frozenset()):
        chunk = RawChunk("chunk", {"line": 1}, None, text)
        return without_sensitive(self.source, self.path, text, [chunk], accepted_lines=accepted, comment_spans=comment_spans)

    def test_comment_is_kept_without_the_value_until_the_line_changes(self) -> None:
        value = "mountain" + "240Scene"
        line = f"# password: {value}"
        kept, refused = self.scan(line)
        self.assertFalse(kept)
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0].where, "module.py:1")
        command = "anc trust --accept-line code:module.py:1 --kb /wiki"
        self.assertEqual(list(advice(refused, "/wiki")), [command])
        self.assertNotIn(value, refused[0].format())
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, KAG_CONFIG_DIR=folder):
            digest = comment_line_hash(self.source, self.path, 1, line)
            remember_line("/wiki", digest)
            only = list(Path(folder).rglob(STORE_NAME))
            self.assertEqual(len(only), 1)
            self.assertEqual(only[0].read_bytes(), (digest + "\n").encode())
            self.assertFalse(read_accepted("/another-wiki"))
            held, rest = self.scan(line, read_accepted("/wiki"))
            self.assertFalse(rest)
            self.assertEqual(held[0].text, "# password: [masked]")
            self.assertTrue(self.scan(line + "Z", read_accepted("/wiki"))[1])

    def test_a_string_that_looks_like_a_comment_cannot_be_accepted(self) -> None:
        line = "# password: mountain" + "240Scene"
        document = f"note = '''\n{line}\n'''"
        accepted = frozenset({comment_line_hash(self.source, self.path, 2, line)})
        kept, refused = self.scan(document, accepted)
        self.assertFalse(kept)
        self.assertTrue(refused)
        self.assertFalse(any(item.accept_line for item in refused))

    def test_identical_comments_on_different_lines_need_separate_acceptances(self) -> None:
        line = "# password: mountain" + "240Scene"
        chunks = [RawChunk("chunk", {"line": number}, None, line) for number in (1, 3)]
        accepted = frozenset({comment_line_hash(self.source, self.path, 1, line)})
        kept, refused = without_sensitive(
            self.source, self.path, f"{line}\n\n{line}", chunks,
            accepted_lines=accepted, comment_spans=comment_spans,
        )
        self.assertEqual([(chunk.locator["line"], chunk.text) for chunk in kept], [(1, "# password: [masked]")])
        self.assertEqual([(item.where, item.accept_line) for item in refused], [("module.py:3", True)])

    def test_refuses_links_to_the_store_and_each_directory(self) -> None:
        for level in range(4):
            with self.subTest(level=level), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                config = root / "settings"
                with mock.patch.dict(os.environ, KAG_CONFIG_DIR=str(config)):
                    original, new = "a" * 64, "b" * 64
                    remember_line("/wiki", original)
                    (store,) = config.rglob(STORE_NAME)
                    link = (store, *store.parents)[level]
                    relative = store.relative_to(link)
                    outside = root / "outside"
                    link.rename(outside)
                    try:
                        link.symlink_to(outside, target_is_directory=bool(level))
                    except OSError as exc:
                        if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
                            self.skipTest("creating symlinks needs developer mode or administrator rights")
                        raise
                    self.assertEqual(read_accepted("/wiki"), frozenset())
                    with self.assertRaises(OSError):
                        remember_line("/wiki", new)
                    self.assertEqual((outside / relative).read_bytes(), (original + "\n").encode("ascii"))
