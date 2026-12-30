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
            digest = comment_line_hash(self.source, self.path, line)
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
        accepted = frozenset({comment_line_hash(self.source, self.path, line)})
        kept, refused = self.scan(document, accepted)
        self.assertFalse(kept)
        self.assertTrue(refused)
        self.assertFalse(any(item.accept_line for item in refused))
