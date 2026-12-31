"""Accepting a flagged comment line by hash, with console and path checks."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.accepted_lines import STORE_NAME, advice, comment_spans, read_accepted, remember_line
from gungye_wiki.adapters.ai_session import NAMES
from gungye_wiki.adapters.system import pinned_file
from gungye_wiki.adapters.system.kind import windows_paths
from gungye_wiki.adapters.system.owner import files_have_owners
from gungye_wiki.domain.chunking import RawChunk
from gungye_wiki.domain.pieces import comment_line_hash, without_sensitive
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
        command = "gye trust --accept-line code:module.py:1 --kb /wiki"
        self.assertEqual(list(advice(refused, "/wiki")), [command])
        self.assertNotIn(value, refused[0].format())
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=folder):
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
                with mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(config)):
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
                        if windows_paths() and getattr(exc, "winerror", None) == 1314:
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
                with mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=folder):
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

    def test_creates_and_appends(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=folder):
            first, second = "a" * 64, "b" * 64
            remember_line("/wiki", first)
            remember_line("/wiki", second)
            self.assertEqual(read_accepted("/wiki"), {first, second})
            (store,) = Path(folder).rglob(STORE_NAME)
            self.assertEqual(store.read_bytes(), f"{first}\n{second}\n".encode("ascii"))

    @unittest.skipIf(windows_paths(), "directory descriptors and ownership require POSIX")
    def test_refuses_a_different_uid(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=folder):
            remember_line("/wiki", "a" * 64)
            (store,) = Path(folder).rglob(STORE_NAME)
            with mock.patch.object(os, "getuid", return_value=store.stat().st_uid + 1):
                self.assertFalse(read_accepted("/wiki"))
                with self.assertRaisesRegex(OSError, "ownership or permissions"):
                    remember_line("/wiki", "b" * 64)
            self.assertEqual(read_accepted("/wiki"), {"a" * 64})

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
                env = dict.fromkeys(NAMES, "") | session | {"GUNGYE_WIKI_CONFIG_DIR": str(config)}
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


@unittest.skipIf(windows_paths(), "directory-relative file operations require POSIX")
class PosixPinnedFileTest(unittest.TestCase):
    def test_refuses_before_making_directories_without_required_support(self) -> None:
        capabilities = os.supports_dir_fd
        for missing, value in (
            ("supports_dir_fd", set()),
            ("supports_dir_fd", capabilities - {os.unlink}),
            ("supports_dir_fd", capabilities - {os.stat}),
            ("supports_follow_symlinks", os.supports_follow_symlinks - {os.stat}),
            ("O_DIRECTORY", 0),
            ("O_NOFOLLOW", 0),
        ):
            with self.subTest(missing=missing, value=value), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                with mock.patch.object(os, missing, value):
                    with self.assertRaisesRegex(OSError, "directory-bound open is required"):
                        pinned_file.open_pinned_file(Path(root.anchor), (*root.parts[1:], "new"), "file", append=True)
                self.assertEqual(list(root.iterdir()), [])

    @unittest.skipUnless(files_have_owners(), "file permissions require POSIX ownership")
    def test_refuses_writable_parent_without_a_custom_owner_check(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder).resolve()
            parent.chmod(0o777)
            with self.assertRaisesRegex(OSError, "ownership or permissions"):
                pinned_file.open_pinned_file(Path(parent.anchor), parent.parts[1:], "file", append=True)
            self.assertEqual(list(parent.iterdir()), [])

    @unittest.skipUnless(files_have_owners(), "file permissions require POSIX ownership")
    def test_rollback_refuses_replaced_entry_or_writable_parent(self) -> None:
        actual_unlink = os.unlink
        for replaced in (True, False):
            with self.subTest(replaced=replaced), tempfile.TemporaryDirectory() as folder:
                parent = Path(folder).resolve()
                file = parent / "file"

                def reject_file(info):
                    if stat.S_ISREG(info.st_mode):
                        if replaced:
                            file.rename(parent / "original")
                            file.write_bytes(b"replacement")
                        else:
                            parent.chmod(0o777)
                        raise OSError("file validation failed")

                with mock.patch.object(os, "unlink", wraps=actual_unlink) as rolled_back:
                    supported = (os.supports_dir_fd - {actual_unlink}) | {rolled_back}
                    with mock.patch.object(os, "supports_dir_fd", supported), self.assertRaisesRegex(
                        OSError, "comment acceptance path changed while opening it",
                    ):
                        pinned_file.open_pinned_file(
                            Path(parent.anchor), parent.parts[1:], file.name, append=True, check_owner=reject_file,
                        )
                    rolled_back.assert_not_called()
                self.assertEqual(file.read_bytes(), b"replacement" if replaced else b"")

    def test_exclusive_creation_and_directory_relative_rollback(self) -> None:
        actual_open, actual_unlink = os.open, os.unlink

        def reject_file(info):
            if stat.S_ISREG(info.st_mode):
                raise OSError("file validation failed")

        for existing, cleanup_fails in ((False, False), (True, False), (False, True)):
            with self.subTest(existing=existing, cleanup_fails=cleanup_fails), tempfile.TemporaryDirectory() as folder:
                parent = Path(folder).resolve()
                file = parent / "file"
                if existing:
                    file.write_bytes(b"original")

                def unlink(name, *, dir_fd):
                    self.assertEqual(name, file.name)
                    self.assertEqual(os.fstat(dir_fd), parent.stat())
                    if cleanup_fails:
                        raise OSError("rollback failed")
                    actual_unlink(name, dir_fd=dir_fd)

                with (
                    mock.patch.object(os, "open", wraps=actual_open) as opened,
                    mock.patch.object(os, "unlink", side_effect=unlink) as rolled_back,
                    mock.patch.object(Path, "unlink", side_effect=AssertionError("pathname unlink")),
                ):
                    supported = (os.supports_dir_fd - {actual_open, actual_unlink}) | {opened, rolled_back}
                    expected = "rollback failed" if cleanup_fails else "file validation failed"
                    with mock.patch.object(os, "supports_dir_fd", supported), self.assertRaisesRegex(OSError, expected) as raised:
                        pinned_file.open_pinned_file(
                            Path(parent.anchor), parent.parts[1:], file.name, append=True, check_owner=reject_file,
                        )
                    file_calls = [call for call in opened.call_args_list if call.args[0] == file.name]
                    self.assertEqual(len(file_calls), 2 if existing else 1)
                    self.assertTrue(file_calls[0].args[1] & os.O_EXCL)
                    self.assertTrue(file_calls[0].args[1] & os.O_CREAT)
                    if existing:
                        self.assertFalse(file_calls[1].args[1] & os.O_CREAT)
                        rolled_back.assert_not_called()
                    else:
                        rolled_back.assert_called_once_with(file.name, dir_fd=file_calls[0].kwargs["dir_fd"])
                    if cleanup_fails:
                        self.assertEqual(str(raised.exception.__context__), "file validation failed")
                self.assertEqual(file.exists(), existing or cleanup_fails)
                if existing:
                    self.assertEqual(file.read_bytes(), b"original")


@unittest.skipUnless(windows_paths(), "requires Windows directory handles and NTFS junctions")
class WindowsPinnedFileTest(unittest.TestCase):
    def test_close_handle_errors_are_raised_after_all_directory_handles_close(self) -> None:
        actual_close = pinned_file._close_handle
        for rollback in (True, False):
            with self.subTest(rollback=rollback), tempfile.TemporaryDirectory() as folder:
                parent = Path(folder).resolve()
                closed = []
                descriptors = []
                actual_convert = pinned_file.msvcrt.open_osfhandle

                def convert(handle, flags):
                    if rollback:
                        raise OSError("file conversion failed")
                    fd = actual_convert(handle, flags)
                    descriptors.append(fd)
                    return fd

                def close(handle):
                    self.assertTrue(actual_close(handle))
                    closed.append(handle)
                    if len(closed) == 1:
                        pinned_file.ctypes.set_last_error(6)
                        return 0
                    return 1

                with (
                    mock.patch.object(pinned_file.msvcrt, "open_osfhandle", side_effect=convert) as converted,
                    mock.patch.object(pinned_file, "_close_handle", side_effect=close),
                    self.assertRaises(OSError) as raised,
                ):
                    pinned_file.open_pinned_file(Path(parent.anchor), parent.parts[1:], "file", append=True)
                self.assertEqual(raised.exception.winerror, 6)
                self.assertEqual(len(closed), len(parent.parts) + rollback)
                self.assertEqual((parent / "file").exists(), not rollback)
                if rollback:
                    self.assertEqual(closed[0], converted.call_args.args[0])
                    self.assertEqual(str(raised.exception.__context__), "file conversion failed")
                else:
                    (fd,) = descriptors
                    with self.assertRaises(OSError):
                        os.fstat(fd)

    def test_refuses_junction_in_ancestors_and_in_parent(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            outside = root / "outside"
            outside.mkdir()
            subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", "junction", outside.name],
                cwd=root, check=True, capture_output=True,
            )
            for parts in (("junction",), ("junction", "parent")):
                with self.subTest(parts=parts), self.assertRaises(OSError):
                    pinned_file.open_pinned_file(Path(root.anchor), (*root.parts[1:], *parts), "file", append=True)
            self.assertEqual(list(outside.iterdir()), [])

    def test_parent_cannot_be_renamed_during_file_open(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            parent, moved = root / "parent", root / "moved"
            parent.mkdir()
            open_file = pinned_file._open_windows_file

            def check_pin(path, *, append):
                with self.assertRaises(OSError):
                    parent.rename(moved)
                return open_file(path, append=append)

            with mock.patch.object(pinned_file, "_open_windows_file", side_effect=check_pin) as opened:
                fd = pinned_file.open_pinned_file(Path(parent.anchor), parent.parts[1:], "file", append=True)
                os.close(fd)
                opened.assert_called_once_with(parent / "file", append=True)
            parent.rename(moved)
            self.assertTrue((moved / "file").is_file())

    def test_failed_file_validation_rolls_back_only_new_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder).resolve()
            existing = parent / "existing"
            existing.write_bytes(b"original")
            windows_path = pinned_file._windows_path

            def fail_file(handle, *, directory):
                if not directory:
                    raise OSError("file validation failed")
                return windows_path(handle, directory=directory)

            with mock.patch.object(pinned_file, "_windows_path", side_effect=fail_file):
                for name in ("new", existing.name):
                    with self.subTest(name=name), self.assertRaisesRegex(OSError, "file validation failed"):
                        pinned_file.open_pinned_file(Path(parent.anchor), parent.parts[1:], name, append=True)
            self.assertFalse((parent / "new").exists())
            self.assertEqual(existing.read_bytes(), b"original")
