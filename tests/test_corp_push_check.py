"""Tests for corporate GitLab (self-signed TLS, Internal), Bitbucket DC (/scm/), SSH, and plugin push_check hints."""

from __future__ import annotations

import ssl
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.vcs import public_remote  # noqa: E402
from gungye_wiki.application.push_check_uc import judge_push  # noqa: E402
from gungye_wiki.domain.publicity import (  # noqa: E402
    NOT_PUBLIC,
    PUBLIC,
    UNKNOWN,
    Commands,
    Seen,
    address_of,
    stop_text,
    verdict,
)
from gungye_wiki.ports.push_check import PushedKB  # noqa: E402
from scripts import push_check  # noqa: E402

GIT_ADV = "application/x-git-upload-pack-advertisement"


class _FakeTrees:
    def kbs(self, commits: list[str]) -> list[PushedKB]:
        return [PushedKB("kb", {"kb": {"visibility": "private"}})]


class _FakeAnswers:
    def __init__(self, not_public: set[str] | None = None) -> None:
        self._not_public = not_public or set()

    def is_not_public(self, address: str) -> bool:
        return address in self._not_public

    def is_off(self) -> bool:
        return False

    def off_for(self, repository: str) -> frozenset[str]:
        return frozenset()

    def set_off(self, off: bool, repository: str, kbs: object) -> None:
        pass


class _FakePublicity:
    def __init__(self, seen: Seen) -> None:
        self._seen = seen

    def ask(self, address: str) -> Seen:
        return self._seen


class TestCorporateTLSAndPublicRemote(unittest.TestCase):
    def test_ssl_context_passed_to_https_handler(self) -> None:
        sentinel_ctx = mock.Mock(spec=ssl.SSLContext)
        with (
            mock.patch.object(public_remote.ssl, "create_default_context", return_value=sentinel_ctx) as make_ctx,
            mock.patch.object(public_remote.urllib.request, "HTTPSHandler") as handler_cls,
            mock.patch.object(public_remote.urllib.request, "OpenerDirector") as opener_cls,
        ):
            opener = opener_cls.return_value
            opener.open.side_effect = ssl.SSLError("self-signed certificate")
            ctx = public_remote._ssl_context()
            self.assertIs(ctx, sentinel_ctx)
            make_ctx.assert_called_once()
            with self.assertRaises(ssl.SSLError):
                public_remote._ask("https://gitlab.corp.invalid/team/wiki.git", 2.0)
            handler_cls.assert_called_once_with(context=sentinel_ctx)

    def test_ssl_error_maps_to_unknown_with_cert_hint(self) -> None:
        self.assertEqual(public_remote._trouble(ssl.SSLError("self-signed")), "no secure connection")
        seen = Seen(trouble="no secure connection")
        addr = address_of("https://gitlab.corp.invalid/team/wiki.git")
        assert addr is not None
        self.assertEqual(verdict(seen, addr.guessed), UNKNOWN)
        text = stop_text(addr, ["kb"], UNKNOWN, seen, Commands(["declare"], "push_check --not-public"))
        self.assertIn("SSL_CERT_FILE", text)
        self.assertIn("사내 CA PEM", text)
        self.assertIn("--not-public", text)


class TestGitLabInternalAndBitbucketDC(unittest.TestCase):
    def test_gitlab_internal_responses(self) -> None:
        addr = address_of("https://gitlab.corp.invalid/team/wiki.git")
        assert addr is not None
        self.assertFalse(addr.guessed)
        self.assertEqual(verdict(Seen(status=401), addr.guessed), NOT_PUBLIC)
        self.assertEqual(verdict(Seen(status=200, kind="text/html; charset=utf-8"), addr.guessed), UNKNOWN)

    def test_bitbucket_dc_https_scm_and_ssh(self) -> None:
        https_addr = address_of("https://bb.corp.invalid/scm/proj/wiki.git")
        assert https_addr is not None
        self.assertFalse(https_addr.guessed)
        self.assertEqual(verdict(Seen(status=401), https_addr.guessed), NOT_PUBLIC)
        self.assertEqual(verdict(Seen(status=404), https_addr.guessed), NOT_PUBLIC)
        self.assertEqual(verdict(Seen(status=200, kind=GIT_ADV), https_addr.guessed), PUBLIC)

        for raw in (
            "ssh://git@bb.corp.invalid:7999/proj/wiki.git",
            "git@bb.corp.invalid:proj/wiki.git",
        ):
            with self.subTest(raw=raw):
                ssh_addr = address_of(raw)
                assert ssh_addr is not None
                self.assertEqual(ssh_addr.shown, "https://bb.corp.invalid/proj/wiki.git")
                self.assertTrue(ssh_addr.guessed)
                for seen in (Seen(status=404), Seen(status=302, elsewhere=True)):
                    self.assertEqual(verdict(seen, ssh_addr.guessed), UNKNOWN)
                    msg = stop_text(ssh_addr, ["kb"], UNKNOWN, seen, Commands(["declare"], "push_check --not-public"))
                    self.assertIn("/scm/", msg)
                    self.assertIn("Bitbucket Data Center", msg)
                    self.assertIn("--not-public", msg)

                lines = ["refs/heads/main " + "a" * 40 + " refs/heads/main " + "0" * 40]
                stopped = judge_push(
                    lines, raw, _FakeTrees(), _FakePublicity(Seen(status=404)),
                    _FakeAnswers(), lambda f, a: Commands(["d"], "np"), lambda: [],
                )
                self.assertTrue(stopped.stop)
                allowed = judge_push(
                    lines, raw, _FakeTrees(), _FakePublicity(Seen(status=404)),
                    _FakeAnswers({ssh_addr.shown}), lambda f, a: Commands(["d"], "np"), lambda: [],
                )
                self.assertFalse(allowed.stop)


class TestPushCheckStartCommand(unittest.TestCase):
    def test_start_uses_anc_starter_outside_clone(self) -> None:
        with mock.patch.object(push_check, "kind_of", return_value="clone"):
            cmd = push_check._start("push_check.py")
            self.assertTrue(cmd.startswith("uv run --project "), cmd)
        with (
            mock.patch.object(push_check, "kind_of", return_value="plugin"),
            mock.patch.object(push_check, "starter", return_value="sh /opt/aw/scripts/gye"),
        ):
            self.assertEqual(push_check._start("push_check.py"), "sh /opt/aw/scripts/gye push_check")


if __name__ == "__main__":
    unittest.main()
