"""Tests for GitHub projects connector, domain parser, and packs/github-projects."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.connectors._http import NotSetUp  # noqa: E402
from gungye_wiki.adapters.connectors.github import GitHubConnector  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.design_unit import parse_unit_markdown  # noqa: E402
from gungye_wiki.domain.github_md import extract_closing_issues, parse_github_url  # noqa: E402
from gungye_wiki.domain.pack_merge import merge_packs  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402
from gungye_wiki.domain.redaction import RefusedContent  # noqa: E402
from scripts import connect  # noqa: E402


class TestGitHubDomain(unittest.TestCase):
    def test_parse_github_url_variants(self) -> None:
        cases = [
            ("https://github.com/octo/demo/issues/42", {"kind": "issue", "owner": "octo", "repo": "demo", "number": 42, "host": "github.com"}),
            ("https://github.com/octo/demo/pull/7", {"kind": "pull", "owner": "octo", "repo": "demo", "number": 7, "host": "github.com"}),
            ("https://github.com/octo/demo/milestone/3", {"kind": "milestone", "owner": "octo", "repo": "demo", "number": 3, "host": "github.com"}),
            ("https://github.com/octo/demo/discussions/11", {"kind": "discussion", "owner": "octo", "repo": "demo", "number": 11, "host": "github.com"}),
            ("https://github.com/users/octo/projects/2", {"kind": "project", "scope": "users", "owner": "octo", "number": 2, "host": "github.com"}),
            ("https://github.com/orgs/acme/projects/5", {"kind": "project", "scope": "orgs", "owner": "acme", "number": 5, "host": "github.com"}),
            ("https://github.com/octo/demo", {"kind": "repo", "owner": "octo", "repo": "demo", "host": "github.com"}),
            ("https://git.corp.invalid/octo/demo/issues/9", {"kind": "issue", "owner": "octo", "repo": "demo", "number": 9, "host": "git.corp.invalid"}),
            ("octo/demo#42", {"kind": "issue", "owner": "octo", "repo": "demo", "number": 42, "host": "github.com"}),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                parsed = parse_github_url(raw)
                for key, val in expected.items():
                    self.assertEqual(parsed.get(key), val, (raw, parsed))

        short = parse_github_url("#42", default_repo="octo/demo")
        self.assertEqual((short["kind"], short["owner"], short["repo"], short["number"]), ("issue", "octo", "demo", 42))

    def test_parse_github_url_rejects_bad_inputs(self) -> None:
        for bad in (
            "https://" + "u" + ":" + "p" + "@github.com/octo/demo/issues/1",
            "ftp://github.com/octo/demo/issues/1",
            "https://github.com/octo/demo/issues/abc",
            "not-a-github-target",
            "#12",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_github_url(bad)

    def test_extract_closing_issues(self) -> None:
        text = "Fixes #12 and closes octo/other#99; resolved #12; see #5 for context."
        self.assertEqual(extract_closing_issues(text, "octo", "demo"), ("octo/demo#12", "octo/other#99"))


class TestGitHubConnector(unittest.TestCase):
    def _fixtures(self) -> dict[str, dict]:
        return {
            "issue": {
                "number": 42,
                "title": "Add GitHub projects adapter",
                "state": "open",
                "body": "Sync issues and PRs. Fixes #12",
                "updated_at": "2026-12-26T01:02:03Z",
                "html_url": "https://github.com/octo/demo/issues/42",
                "labels": [{"name": "enhancement"}, {"name": "v0.9.0"}],
                "milestone": {"number": 3, "title": "v0.9.0"},
                "comments": 2,
            },
            "pull": {
                "number": 7,
                "title": "feat: add github connector",
                "state": "open",
                "draft": True,
                "body": "Closes #42",
                "updated_at": "2026-12-26T02:03:04Z",
                "html_url": "https://github.com/octo/demo/pull/7",
                "base": {"ref": "release/0.9.0"},
                "head": {"ref": "feat/github-projects-connector"},
                "changed_files": 5,
                "additions": 120,
                "deletions": 10,
                "comments": 1,
            },
            "reviews": [{"state": "APPROVED", "body": "Looks good"}],
            "milestone": {
                "number": 3,
                "title": "v0.9.0",
                "state": "open",
                "description": "Search and adapters",
                "due_on": "2027-01-15T00:00:00Z",
                "updated_at": "2026-12-26T03:04:05Z",
                "html_url": "https://github.com/octo/demo/milestone/3",
                "open_issues": 4,
                "closed_issues": 9,
            },
            "discussion": {
                "data": {
                    "repository": {
                        "discussion": {
                            "number": 11,
                            "title": "Connector design",
                            "body": "Let us reuse gh CLI first.",
                            "updatedAt": "2026-12-26T04:05:06Z",
                            "url": "https://github.com/octo/demo/discussions/11",
                            "category": {"name": "Ideas"},
                            "answer": {"body": "Agreed"},
                            "comments": {"totalCount": 3},
                        }
                    }
                }
            },
            "project": {
                "data": {
                    "organization": {
                        "projectV2": {
                            "number": 5,
                            "title": "Roadmap Board",
                            "shortDescription": "Release tracking",
                            "updatedAt": "2026-12-26T05:06:07Z",
                            "url": "https://github.com/orgs/acme/projects/5",
                            "fields": {"nodes": [{"name": "Status"}, {"name": "Priority"}]},
                            "items": {
                                "nodes": [
                                    {"content": {"number": 42, "title": "Add GitHub projects adapter"}},
                                ]
                            },
                        }
                    }
                }
            },
        }

    def test_auth_priority_and_not_set_up(self) -> None:
        fx = self._fixtures()
        seen_cmds: list[list[str]] = []

        def fake_gh(cmd: list[str]) -> tuple[int, str, str]:
            seen_cmds.append(cmd)
            return 0, json.dumps(fx["issue"]), ""

        conn = GitHubConnector(gh_runner=fake_gh, token="should-not-win")
        target = conn.parse_target("https://github.com/octo/demo/issues/42")
        self.assertEqual(conn.current_revision(target), "2026-12-26T01:02:03Z")
        self.assertEqual(len(seen_cmds), 1)
        self.assertEqual(seen_cmds[0][:2], ["gh", "api"])

        # Fallback to HTTP token when gh is unavailable.
        seen_urls: list[str] = []

        def fake_http(url: str, headers: dict[str, str]) -> dict:
            seen_urls.append(url)
            self.assertEqual(headers.get("Authorization"), "Bearer test-token")
            return fx["issue"]

        token_conn = GitHubConnector(
            gh_runner=None,
            token="test-token",
            http_get_json=fake_http,
            _probe_gh=False,
        )
        self.assertEqual(token_conn.current_revision(target), "2026-12-26T01:02:03Z")
        self.assertTrue(any("api.github.com/repos/octo/demo/issues/42" in u for u in seen_urls))

        # Neither gh nor token raises NotSetUp.
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "", "GH_TOKEN": ""}):
            empty_conn = GitHubConnector(gh_runner=None, token="", _probe_gh=False)
            with self.assertRaises(NotSetUp):
                empty_conn.current_revision(target)

    def test_only_github_and_the_host_of_this_computer_are_asked(self) -> None:
        asked: list[tuple[str, str]] = []

        def get(url: str, headers: dict[str, str]) -> dict:
            asked.append((url, headers["Authorization"]))
            return {"updated_at": "v1"}

        conn = GitHubConnector(token="invented", http_get_json=get, _probe_gh=False)
        with mock.patch.dict(os.environ, {"GH_HOST": "git.corp.invalid"}):
            for address in ("https://git.corp.invalid/o/r/issues/1", "https://www.github.com/o/r/issues/1"):
                conn.current_revision(conn.parse_target(address))
            for address in ("https://elsewhere.invalid/o/r/issues/1", "http://github.com.elsewhere.invalid/o/r/issues/1"):
                with self.assertRaisesRegex(NotSetUp, "GH_HOST"):
                    conn.current_revision(conn.parse_target(address))
        self.assertEqual([url for url, _ in asked], [
            "https://git.corp.invalid/api/v3/repos/o/r/issues/1", "https://api.github.com/repos/o/r/issues/1",
        ])

    def test_list_units_repo_and_single_item(self) -> None:
        fx = self._fixtures()

        def fake_gh(cmd: list[str]) -> tuple[int, str, str]:
            joined = " ".join(cmd)
            if "/issues?" in joined:
                return 0, json.dumps([fx["issue"], {**fx["pull"], "pull_request": {}}]), ""
            if "/pulls?" in joined:
                return 0, json.dumps([fx["pull"]]), ""
            if "/milestones?" in joined:
                return 0, json.dumps([fx["milestone"]]), ""
            if "/issues/42" in joined:
                return 0, json.dumps(fx["issue"]), ""
            raise AssertionError(joined)

        conn = GitHubConnector(gh_runner=fake_gh)
        repo_units = conn.list_units(conn.parse_target("https://github.com/octo/demo"))
        kinds = {u["unit_kind"] for u in repo_units}
        self.assertEqual(kinds, {"issue", "pull", "milestone"})
        self.assertEqual(len(repo_units), 3)

        one = conn.list_units(conn.parse_target("https://github.com/octo/demo/issues/42"))
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0]["unit_kind"], "issue")

    def test_sync_unit_all_kinds_and_secret_refusal(self) -> None:
        fx = self._fixtures()

        def fake_gh(cmd: list[str]) -> tuple[int, str, str]:
            joined = " ".join(cmd)
            if "graphql" in joined:
                if "discussion(" in joined:
                    return 0, json.dumps(fx["discussion"]), ""
                return 0, json.dumps(fx["project"]), ""
            if "/pulls/7/reviews" in joined:
                return 0, json.dumps(fx["reviews"]), ""
            if "/pulls/7" in joined:
                return 0, json.dumps(fx["pull"]), ""
            if "/issues/42" in joined:
                return 0, json.dumps(fx["issue"]), ""
            if "/milestones/3" in joined:
                return 0, json.dumps(fx["milestone"]), ""
            raise AssertionError(joined)

        conn = GitHubConnector(gh_runner=fake_gh)
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "gh"
            targets = [
                ("https://github.com/octo/demo/issues/42", "issue", "Add GitHub projects adapter"),
                ("https://github.com/octo/demo/pull/7", "pull", "feat: add github connector"),
                ("https://github.com/octo/demo/milestone/3", "milestone", "v0.9.0"),
                ("https://github.com/octo/demo/discussions/11", "discussion", "Connector design"),
                ("https://github.com/orgs/acme/projects/5", "project", "Roadmap Board"),
            ]
            for url, expected_kind, title_part in targets:
                with self.subTest(kind=expected_kind):
                    spec = conn.sync_unit(conn.parse_target(url), source_name="gh", source_dir=str(src_dir))
                    self.assertEqual(spec.connector, "github")
                    self.assertEqual(spec.unit_kind, expected_kind)
                    self.assertIn(title_part, spec.title)
                    md_path = src_dir / f"{spec.unit_id}.unit.md"
                    self.assertTrue(md_path.is_file())
                    parsed = parse_unit_markdown(md_path.read_text(encoding="utf-8"))
                    self.assertEqual(parsed.connector, "github")
                    self.assertEqual(parsed.origin_url, url)

            # Secret in body is refused.
            secret_issue = {**fx["issue"], "body": "leaked ghp_" + "A" * 36}
            bad_conn = GitHubConnector(gh_runner=lambda cmd: (0, json.dumps(secret_issue), ""))
            with self.assertRaises(RefusedContent):
                bad_conn.sync_unit(bad_conn.parse_target("https://github.com/octo/demo/issues/42"), source_name="gh", source_dir=str(src_dir))


class TestGitHubPackAndCLI(unittest.TestCase):
    def test_pack_lints_merges_and_has_no_json_fields(self) -> None:
        loader = TomlPackLoader()
        gh_pack = loader.load(str(ROOT / "packs" / "github-projects"))
        self.assertEqual(lint_pack(gh_pack), [])
        for name, spec in gh_pack.node_types.items():
            for field_name, field_spec in spec.fields.items():
                self.assertNotIn("json", field_spec.field_type.lower(), (name, field_name, field_spec))
                self.assertFalse(field_name.endswith("_json"), (name, field_name))

        code_pack = loader.load(str(ROOT / "packs" / "code-repo"))
        merged = merge_packs([code_pack, gh_pack], loader.catalogue())
        self.assertEqual(lint_pack(merged), [])

    def test_connect_cli_parse_url(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = connect.main(["github", "parse-url", "https://github.com/octo/demo/issues/42"])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        parsed = json.loads(out.getvalue())
        self.assertEqual((parsed["kind"], parsed["owner"], parsed["repo"], parsed["number"]), ("issue", "octo", "demo", 42))

    def test_service_refused_on_http_403_and_gh_error(self) -> None:
        import urllib.error

        from gungye_wiki.adapters.connectors import _http
        from gungye_wiki.adapters.connectors._http import ServiceRefused

        conn = GitHubConnector(token="t")
        http_403 = urllib.error.HTTPError("https://api.github.com/repos/octo/demo", 403, "Forbidden", {}, io.BytesIO(b""))
        with mock.patch.object(_http._OPENER, "open", side_effect=http_403):
            with self.assertRaises(ServiceRefused) as get_cm:
                conn._http_get_json("https://api.github.com/repos/octo/demo", {})
            self.assertEqual(get_cm.exception.code, 403)
            self.assertIn("403", str(get_cm.exception))

        http_403_post = urllib.error.HTTPError("https://api.github.com/graphql", 403, "Forbidden", {}, io.BytesIO(b""))
        with mock.patch.object(_http._OPENER, "open", side_effect=http_403_post):
            with self.assertRaises(ServiceRefused) as post_cm:
                conn._http_post_json("https://api.github.com/graphql", {}, {"query": "{ viewer { login } }"})
            self.assertEqual(post_cm.exception.code, 403)
            self.assertIn("403", str(post_cm.exception))

        conn = GitHubConnector(gh_runner=lambda cmd: (1, "", "HTTP 403: forbidden"))
        with self.assertRaises(ServiceRefused) as rest_cm:
            conn._rest("github.com", "/repos/octo/demo/issues/1")
        self.assertEqual(rest_cm.exception.code, 0)
        self.assertIn("forbidden", str(rest_cm.exception))

        with self.assertRaises(ServiceRefused) as gql_cm:
            conn._graphql("github.com", "{ viewer { login } }", {})
        self.assertEqual(gql_cm.exception.code, 0)
        self.assertIn("forbidden", str(gql_cm.exception))


if __name__ == "__main__":
    unittest.main()
