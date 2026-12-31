"""GitHub REST API branch tip lookup with ETag revalidation and git ls-remote fallback."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.vcs.github_tip import GitHubTipLookup, parse_github_repo  # noqa: E402
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402

SHA_A = "a" * 40
SHA_B = "b" * 40


class _FakeResponse:
    def __init__(self, body: str, etag: str = "") -> None:
        self._body = body.encode("utf-8")
        self.headers = {"ETag": etag} if etag else {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class GitHubTipTest(unittest.TestCase):
    def test_parse_github_urls(self) -> None:
        self.assertEqual(parse_github_repo("https://github.com/org/repo.git"), ("org", "repo"))
        self.assertEqual(parse_github_repo("https://github.com/org/repo/"), ("org", "repo"))
        self.assertEqual(parse_github_repo("git@github.com:org/repo.git"), ("org", "repo"))
        self.assertEqual(parse_github_repo("ssh://git@github.com/org/repo.git"), ("org", "repo"))
        self.assertIsNone(parse_github_repo("https://gitlab.com/org/repo.git"))
        self.assertIsNone(parse_github_repo("/local/path/repo"))
        self.assertIsNone(parse_github_repo("https://github.com/org/repo/extra"))

    def test_etag_200_then_304_reuses_cached_sha(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "tips.json"
            lookup = GitHubTipLookup(cache_file=cache, timeout=2.0)
            seen_headers: list[dict[str, str]] = []

            def fake_open(req, timeout=0):
                seen_headers.append(dict(req.header_items()))
                if len(seen_headers) == 1:
                    return _FakeResponse(f"{SHA_A}\n", etag='"v1"')
                raise urllib.error.HTTPError(req.full_url, 304, "Not Modified", {}, io.BytesIO(b""))

            with mock.patch("gungye_wiki.adapters.vcs.github_tip.on_path", return_value=None), \
                 mock.patch("urllib.request.urlopen", side_effect=fake_open):
                first = lookup.tips("https://github.com/org/repo.git", ["main"])
                second = lookup.tips("https://github.com/org/repo.git", ["main"])

            self.assertEqual(first, {"main": SHA_A})
            self.assertEqual(second, {"main": SHA_A})
            self.assertEqual(seen_headers[1].get("If-none-match"), '"v1"')
            saved = json.loads(cache.read_text(encoding="utf-8"))
            self.assertEqual(saved["org/repo@main"], {"etag": '"v1"', "sha": SHA_A})

    def test_fallback_on_403_timeout_and_non_github(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lookup = GitHubTipLookup(cache_file=Path(tmp) / "tips.json", timeout=1.0)
            with mock.patch("gungye_wiki.adapters.vcs.github_tip.on_path", return_value=None):
                self.assertIsNone(lookup.tips("https://gitlab.example/org/repo.git", ["main"]))
                with mock.patch(
                    "urllib.request.urlopen",
                    side_effect=urllib.error.HTTPError("https://api.github.com", 403, "rate limit", {}, io.BytesIO(b"")),
                ):
                    self.assertIsNone(lookup.tips("https://github.com/org/repo.git", ["main"]))
                with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
                    self.assertIsNone(lookup.tips("https://github.com/org/repo.git", ["main"]))

    def test_snapshotter_uses_lookup_and_falls_back_to_ls_remote(self) -> None:
        class HitLookup:
            def tips(self, remote_url: str, branches) -> dict[str, str] | None:
                return {b: SHA_B for b in branches}

        class MissLookup:
            def tips(self, remote_url: str, branches) -> dict[str, str] | None:
                return None

        repo = Path("/tmp/fake-repo")
        snap = GitWorktreeSnapshotter(lambda _: None, tip_lookup=HitLookup())
        with mock.patch.object(snap, "_setting", return_value="https://github.com/org/repo.git"), \
             mock.patch.object(snap, "_git") as fake_git:
            err = snap._ask(repo, ["main"])
            self.assertEqual(err, "")
            self.assertEqual(snap._tips[(repo, "main")], SHA_B)
            fake_git.assert_not_called()

        snap_fallback = GitWorktreeSnapshotter(lambda _: None, tip_lookup=MissLookup())
        fake_cp = mock.Mock(returncode=0, stdout=f"{SHA_A}\trefs/heads/main\n", stderr="")
        with mock.patch.object(snap_fallback, "_setting", return_value="https://github.com/org/repo.git"), \
             mock.patch.object(snap_fallback, "_git", return_value=fake_cp) as fake_git:
            err = snap_fallback._ask(repo, ["main"])
            self.assertEqual(err, "")
            self.assertEqual(snap_fallback._tips[(repo, "main")], SHA_A)
            fake_git.assert_called_once()


if __name__ == "__main__":
    unittest.main()
