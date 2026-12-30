from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from kagkit.adapters.accepted_lines import STORE_NAME, advice, comment_spans, read_accepted, remember_line
from kagkit.adapters.ai_session import NAMES
from kagkit.adapters.system.owner import files_have_owners
from kagkit.domain.chunking import RawChunk
from kagkit.domain.pieces import comment_line_hash, without_sensitive
from scripts import trust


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
        for level in range(5):
            with self.subTest(level=level), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                config = root / "parent" / "settings"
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

    @unittest.skipUnless(files_have_owners(), "file permissions require POSIX ownership")
    def test_refuses_store_or_parent_writable_by_others(self) -> None:
        for writable_parent in (False, True):
            with self.subTest(parent=writable_parent), tempfile.TemporaryDirectory() as folder:
                with mock.patch.dict(os.environ, KAG_CONFIG_DIR=folder):
                    original = "a" * 64
                    remember_line("/wiki", original)
                    (store,) = Path(folder).rglob(STORE_NAME)
                    if writable_parent:
                        store.parent.chmod(0o777)
                    else:
                        store.chmod(0o666)
                    self.assertEqual(read_accepted("/wiki"), frozenset())
                    with self.assertRaises(OSError):
                        remember_line("/wiki", "b" * 64)
                    self.assertEqual(store.read_bytes(), (original + "\n").encode("ascii"))

    def test_fallback_creates_exclusively_and_rejects_a_changed_directory(self) -> None:
        for changed in (False, True):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as folder:
                config = Path(folder).resolve()
                original = config / "existing.txt"
                original.write_bytes(b"unchanged")
                real_lstat = Path.lstat
                real_open = os.open
                opened = False

                def open_new(path, flags, mode):
                    nonlocal opened
                    self.assertTrue(flags & os.O_EXCL)
                    fd = real_open(path, flags, mode)
                    opened = True
                    return fd

                def directory_stat(path):
                    info = real_lstat(path)
                    if changed and opened and path.name == "line-acceptances":
                        return mock.Mock(st_mode=info.st_mode, st_dev=info.st_dev, st_ino=info.st_ino + 1,
                                         st_file_attributes=getattr(info, "st_file_attributes", 0))
                    return info

                digest = "a" * 64
                with (
                    mock.patch.dict(os.environ, KAG_CONFIG_DIR=str(config)),
                    mock.patch.object(os, "supports_dir_fd", set()),
                    mock.patch.object(os, "open", side_effect=open_new),
                    mock.patch.object(Path, "lstat", directory_stat),
                ):
                    if changed:
                        with self.assertRaisesRegex(OSError, "path changed"):
                            remember_line("/wiki", digest)
                    else:
                        remember_line("/wiki", digest)
                self.assertTrue(opened)
                stores = list(config.rglob(STORE_NAME))
                if changed:
                    self.assertEqual(stores, [])
                else:
                    (store,) = stores
                    self.assertEqual(store.read_bytes(), (digest + "\n").encode("ascii"))
                self.assertEqual(original.read_bytes(), b"unchanged")

    def test_cli_accepts_only_from_a_person_in_a_console_who_answers_yes(self) -> None:
        value = "mountain" + "240Scene"
        exact = f"# password: {value} # \x1b[2J"
        cases = [
            ("redirected stdin", False, True, {}, "y", 4, False),
            ("redirected stdout", True, False, {}, "y", 4, False),
            *((name, True, True, {name: "test-session"}, "y", 4, False) for name in NAMES),
            ("declined", True, True, {}, "n", 4, True),
            ("accepted", True, True, {}, "y", 0, True),
        ]
        for label, stdin, stdout, session, reply, exit_code, asks in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as folder:
                kb = Path(folder) / "wiki"
                kb.mkdir()
                config = Path(folder) / "settings"
                env = dict.fromkeys(NAMES, "") | session | {"KAG_CONFIG_DIR": str(config)}
                screen = StringIO()
                vcs = mock.Mock()
                vcs.show.return_value = f"x = 1\n{exact}\n"
                ctx = mock.Mock(kb_dir=kb)
                ctx.pack.adapter_of.return_value = "none"
                with (
                    mock.patch.dict(os.environ, env),
                    mock.patch.object(trust, "somebody_there", return_value=stdin),
                    mock.patch.object(trust, "somebody_sees", return_value=stdout),
                    mock.patch.object(trust, "load_kb_context", return_value=ctx),
                    mock.patch.object(trust, "registered_sources", return_value=[{"name": self.source}]),
                    mock.patch.object(trust, "resolve_source"),
                    mock.patch.object(trust, "make_vcs_by_kind", return_value={"none": vcs}),
                    mock.patch("sys.stdin", StringIO(reply + "\n")),
                    redirect_stdout(screen),
                    redirect_stderr(StringIO()),
                ):
                    code = trust.main(["--kb", str(kb), "--accept-line", f"{self.source}:{self.path}:2"])
                self.assertEqual(code, exit_code)
                shown = screen.getvalue()
                self.assertNotIn(value, shown)
                self.assertNotIn("\x1b", shown)
                self.assertEqual("Accept the comment" in shown, asks)
                if asks:
                    self.assertLess(shown.index(r"# password: [masked] # \x1b[2J"), shown.index("Accept the comment"))
                if exit_code:
                    self.assertFalse(list(config.rglob(STORE_NAME)))
                else:
                    (store,) = config.rglob(STORE_NAME)
                    digest = comment_line_hash(self.source, self.path, 2, exact)
                    self.assertEqual(store.read_bytes(), (digest + "\n").encode("ascii"))
