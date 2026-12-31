"""Fast coverage for opt-in document commits and OS-specific sync recipes."""

import io
import plistlib
import unittest
from contextlib import redirect_stderr
from unittest.mock import Mock, call, patch

import tests  # noqa: F401

from scripts import sync, update


class TestWindowsSchedule(unittest.TestCase):
    def test_create_and_delete_use_the_same_task_and_windows_paths(self) -> None:
        with patch.object(sync.shell_words, "on_windows", True), patch.object(sync, "on_path", return_value=r"C:\Program Files\uv.exe"):
            recipes = sync._schedules(15, r"C:\Source Trees\gungye-wiki", r"D:\Team Wiki\kb")
        create = recipes["windows_schtasks_create"]
        delete = recipes["windows_schtasks_delete"]
        self.assertRegex(create, r"^schtasks --% /Create /SC MINUTE /MO 15 /TN gungye-wiki\.sync\.[0-9a-f]{8} /TR ")
        label = create.split(" /TN ")[1].split()[0]
        self.assertEqual(delete, f"schtasks /Delete /TN {label} /F")
        self.assertIn(r'\"C:\Program Files\uv.exe\" run --directory \"C:\Source Trees\gungye-wiki\"', create)
        self.assertIn(r'--kb \"D:\Team Wiki\kb\" --mode always', create)
        self.assertTrue(create.endswith(" /F"))
        self.assertFalse(any(key.startswith(("cron", "linux_", "macos_")) for key in recipes))

    def test_windows_interval_beyond_minute_limit(self) -> None:
        with patch.object(sync.shell_words, "on_windows", True), patch.object(sync, "on_path", return_value="uv"):
            self.assertIn(" /SC DAILY /MO 1 ", sync._schedules(1440, r"C:\aw", r"C:\kb")["windows_schtasks_create"])
            with self.assertRaisesRegex(ValueError, "Task Scheduler can represent"):
                sync._schedules(1441, r"C:\aw", r"C:\kb")

    def test_launchd_uses_posix_paths(self) -> None:
        with patch.object(sync.shell_words, "on_windows", False), patch.object(sync, "on_path", return_value="/usr/local/bin/uv"):
            recipes = sync._schedules(5, "/opt/gungye-wiki", "/var/wiki/team")
        plist = recipes["macos_launchd_text"]
        launchd = plistlib.loads(plist.encode())
        self.assertEqual(launchd["WorkingDirectory"], "/opt/gungye-wiki")
        self.assertEqual(launchd["ProgramArguments"][5], "/var/wiki/team")
        self.assertNotIn("\\", plist)
        self.assertFalse(any(key.startswith("windows_") for key in recipes))


class TestUpdateAutoCommit(unittest.TestCase):
    def test_only_explicit_flag_commits_before_loading_sources(self) -> None:
        for option in ([], ["--auto-commit"]):
            with self.subTest(option=option):
                order = Mock()
                order.load.side_effect = [Mock(), ValueError("stop after testing source load order")]
                with (
                    patch("scripts._wiring.kb_or_exit", return_value="kb"),
                    patch.object(update, "load_kb_context", order.load),
                    patch.object(update, "_auto_commit_sources", order.commit),
                    patch.object(update, "_put_in_order", return_value=False),
                    patch.object(update, "_settle_deleted", return_value=False),
                    patch.object(update, "_follow_folders"),
                    redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(update.main(["--kb", "kb", *option]), 1)
                expected = [call.load("kb", sources="skip")]
                if option:
                    expected.append(call.commit("kb"))
                expected.append(call.load("kb", unreached={}, left_out_at_length=True))
                self.assertEqual(order.mock_calls, expected)
