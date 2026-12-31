"""Exercise both readers against the local OAuth and MCP server."""

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from gungye_wiki.adapters.connectors._http import NotSetUp
from gungye_wiki.adapters.connectors.atlassian_mcp import TOOLS, AtlassianMcp
from gungye_wiki.adapters.connectors.atlassian_sign_in import LOGIN, TOKEN_WAY, SignInFailed
from scripts.connect import _reader, main
from tests.test_atlassian_sign_in import Case

SITE = "https://wiki.example.org"
JIRA = SITE + "/browse/SHOP-7"
PAGE = SITE + "/wiki/spaces/SHOP/pages/11"


class TestRead(Case):
    def replies(self, *payloads: object) -> None:
        self.fake.tool_answers = [
            ("application/json", b'{"jsonrpc":"2.0","id":NUMBER,"result":'
             + json.dumps({"content": [{"type": "text", "text": json.dumps(payload)}]}).encode() + b"}")
            for payload in payloads
        ]

    def reader(self, kind: str, command: str = "sync"):
        sign_in = self.sign_in()
        mcp = AtlassianMcp(sign_in.access, places=self.fake.places)
        with (
            patch.dict(os.environ, {f"{kind.upper()}_TOKEN": ""}),
            patch("scripts.connect.make_sign_in", return_value=sign_in),
            patch("scripts.connect.make_atlassian", return_value=mcp),
        ):
            return _reader(kind, command)

    def login(self) -> None:
        self.sign_in().login()
        self.fake.visit.join()

    def test_jira_refresh_and_confluence_page(self) -> None:
        self.login()
        self.fake.access.clear()
        site = [{"id": "the-cloud", "url": SITE}]
        issue = {"key": "SHOP-7", "fields": {"summary": "Checkout", "description": "Use the new address.",
                                              "updated": "2026-02-01", "status": {"name": "Open"}}}
        page = {"id": "11", "title": "Guide", "version": {"number": 3},
                "body": {"storage": {"value": "<p>Read the guide.</p>"}}}
        self.replies(site, issue, site, page)
        for kind, address, body, field in (
            ("jira", JIRA, "Use the new address.", "attachment"),
            ("confluence", PAGE, "Read the guide.", "comment"),
        ):
            reader = self.reader(kind)
            spec = reader.sync_unit(reader.parse_target(address), source_name="manual", source_dir=str(self.folder))
            self.assertIn(body, (self.folder / f"{spec.unit_id}.unit.md").read_text())
            self.assertTrue(any(field in omitted for omitted in reader.left_out))
        self.assertEqual(sum(path == "/token" for _, path in self.fake.asked), 2)
        calls = [message["params"] for message in self.fake.messages if message["method"] == "tools/call"]
        self.assertEqual([one["name"] for one in calls],
                         ["getAccessibleAtlassianResources", "getJiraIssue",
                          "getAccessibleAtlassianResources", "getConfluenceContent"])
        self.assertTrue(all(one["name"] in TOOLS for one in calls))
        self.assertEqual(calls[1]["arguments"], {"cloudId": "the-cloud", "issueIdOrKey": "SHOP-7", "view": "full"})
        self.assertEqual(calls[3]["arguments"]["content_id"], "11")

    def test_routing_and_rest_precedence(self) -> None:
        self.login()
        for command in ("list", "check", "status", "sync"):
            with self.subTest(command=command):
                self.assertTrue(self.reader("jira", command).reader.endswith("-mcp"))
        with patch.dict(os.environ, {"JIRA_TOKEN": "test-only"}), patch("scripts.connect.make_sign_in") as sign_in:
            self.assertFalse(_reader("jira", "list").reader.endswith("-mcp"))
            sign_in.assert_not_called()

    def test_admin_denial_keeps_token_guidance(self) -> None:
        self.login()
        self.fake.answers["/v2/mcp"] = self.fake.json({}, 403)
        reader = self.reader("jira")
        with self.assertRaises(NotSetUp) as caught:
            reader.list_units(reader.parse_target(JIRA))
        self.assertIn("403", str(caught.exception))
        self.assertIn(TOKEN_WAY, str(caught.exception))

    def test_expired_token_keeps_token_guidance(self) -> None:
        self.login()
        self.expire()
        self.fake.refresh.clear()
        reader = self.reader("confluence")
        with self.assertRaises((NotSetUp, SignInFailed)) as caught:
            reader.current_revision(reader.parse_target(PAGE))
        self.assertIn(TOKEN_WAY, str(caught.exception))
        self.assertNotIn("tools/call", [message["method"] for message in self.fake.messages])

    def test_bare_refresh_refusals_keep_guidance_in_list_and_check(self) -> None:
        self.login()
        self.fake.access.clear()
        reader = self.reader("jira")
        for status in (401, 403):
            self.fake.answers["/token"] = (status, {}, b"")
            for argv in (["list", JIRA], ["check"]):
                with self.subTest(status=status, command=argv[0]):
                    out = io.StringIO()
                    with (patch("scripts.connect._reader", return_value=reader),
                          patch("sys.stdin", io.StringIO(JIRA)), redirect_stdout(out), redirect_stderr(out)):
                        self.assertEqual(main(["jira", *argv]), 1)
                    self.assertIn(TOKEN_WAY, out.getvalue())
                    self.assertIn(LOGIN, out.getvalue())

    def test_check_prints_sign_in_failure_details(self) -> None:
        self.login()
        self.expire()
        self.fake.answers["/token"] = (503, {}, b"")
        reader = self.reader("jira")
        out = io.StringIO()
        with (patch("scripts.connect._reader", return_value=reader),
              patch("sys.stdin", io.StringIO(JIRA)), redirect_stdout(out)):
            self.assertEqual(main(["jira", "check"]), 1)
        self.assertIn("the server answered 503: try again later", out.getvalue())

    def _page_with_labels(self, next_link: str) -> dict:
        return {"id": "11", "title": "Guide", "version": {"number": 3}, "space": {}, "ancestors": [],
                "children": {"attachment": {}, "comment": {}}, "body": "Read the guide.",
                "metadata": {"labels": {"results": [{"name": "first"}], "_links": {"next": next_link}}}}

    def test_confluence_reads_remaining_label_pages(self) -> None:
        self.login()
        self.replies([{"id": "the-cloud", "url": SITE}], self._page_with_labels("?cursor=second"),
                     {"results": [{"name": "second"}], "nextCursor": "third"},
                     {"results": [{"name": "third"}]})
        reader = self.reader("confluence")
        spec = reader.sync_unit(reader.parse_target(PAGE), source_name="manual", source_dir=str(self.folder))
        self.assertEqual(spec.keywords, ("first", "second", "third"))
        self.assertEqual(reader.left_out, ())
        calls = [message["params"] for message in self.fake.messages if message["method"] == "tools/call"]
        self.assertEqual([one["name"] for one in calls[-2:]], ["getConfluenceContentLabels"] * 2)
        self.assertEqual([one["arguments"]["cursor"] for one in calls[-2:]], ["second", "third"])

    def test_confluence_warns_when_label_cursor_is_missing(self) -> None:
        self.login()
        self.replies([{"id": "the-cloud", "url": SITE}], self._page_with_labels("?start=50"))
        reader = self.reader("confluence")
        spec = reader.sync_unit(reader.parse_target(PAGE), source_name="manual", source_dir=str(self.folder))
        self.assertEqual(spec.keywords, ("first",))
        self.assertTrue(any("라벨" in notice for notice in reader.left_out), reader.left_out)

    def test_confluence_warns_when_label_pagination_has_no_next_link(self) -> None:
        self.login()
        warning = "MCP에서 Confluence 라벨 전체를 가져오지 못했습니다"
        for flags in ({"hasMore": True}, {"meta": {"isLast": False}}, {"page": {"size": 1, "total": 2}},
                      {"pagination": {"totalSize": 2}}):
            with self.subTest(flags=flags):
                page = self._page_with_labels("")
                page["metadata"]["labels"].update(flags)
                self.replies([{"id": "the-cloud", "url": SITE}], page)
                reader = self.reader("confluence")
                out = io.StringIO()
                with (patch("scripts.connect._reader", return_value=reader),
                      patch("scripts._wiring.kb_or_exit", return_value=self.folder),
                      patch("scripts.connect.load_kb_context"),
                      patch("scripts.connect.resolve_source_dir", return_value=str(self.folder)),
                      redirect_stderr(out), redirect_stdout(io.StringIO())):
                    self.assertEqual(main(["confluence", "sync", PAGE, "--source", "manual"]), 0)
                self.assertEqual(reader.left_out, (warning,))
                self.assertIn(f"WARN connect confluence not taken: {warning}", out.getvalue())

    def test_invalid_state_and_disallowed_tools_send_no_reader_request(self) -> None:
        with self.assertRaisesRegex(SignInFailed, "does not belong to this sign-in"):
            self.sign_in(lambda address: self.fake.allow(address, state="wrong")).login()
        self.fake.visit.join()
        self.assertNotIn(("POST", "/token"), self.fake.asked)
        self.fake.asked.clear()
        mcp = AtlassianMcp(self.sign_in().access, places=self.fake.places)
        for name in ("search", "searchJiraIssuesUsingJql", "getTeamworkGraphContext"):
            with self.assertRaisesRegex(ValueError, "nothing was sent"):
                mcp.call(name, {})
        self.assertEqual(self.fake.asked, [])
