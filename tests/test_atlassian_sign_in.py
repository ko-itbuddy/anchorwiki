"""The sign-in of Atlassian in the browser, against a server of our own on this computer. Nothing here asks Atlassian.

The fake server keeps the rules of the MCP authorization specification and of OAuth: exact redirect address, PKCE, refresh
tokens that are good for one use. What Atlassian's tools answer is not known here, so no test pretends to know it.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

from kagkit.adapters import key_store  # noqa: E402
from kagkit.adapters.connectors import atlassian_mcp, atlassian_sign_in  # noqa: E402
from kagkit.adapters.connectors._http import NotSetUp, ServiceRefused  # noqa: E402
from kagkit.adapters.connectors.atlassian_mcp import TOOLS, AtlassianMcp, shape_of  # noqa: E402
from kagkit.adapters.connectors.atlassian_sign_in import ACCOUNT, SCOPES, AtlassianSignIn, Places, SignInFailed, reads_only  # noqa: E402
from scripts import connect  # noqa: E402


class MemoryStore(key_store._Pieces):
    """The pieces are those of the real stores, only their place is not."""

    name = "the store of the test"

    def __init__(self) -> None:
        self.kept: dict[str, str] = {}

    def _put(self, name: str, value: str) -> None:
        assert len(value) <= key_store.PIECE
        self.kept[name] = value

    def _get(self, name: str) -> str | None:
        return self.kept.get(name)

    def _drop(self, name: str) -> None:
        self.kept.pop(name, None)


class FakeAtlassian:
    """The server of the tools and the one of the sign-in, in one."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []  # method and path
        self.headers: list[dict[str, str]] = []
        self.clients: dict[str, list[str]] = {}
        self.codes: dict[str, dict[str, str]] = {}
        self.access: set[str] = set()
        self.refresh: set[str] = set()
        self.revoked: list[str] = []
        self.made: list[str] = []  # everything that nobody may read in a message
        self.metadata: dict[str, object] = {}
        self.granted = " ".join(SCOPES)
        self.lasts = 3600
        self.answers: dict[str, tuple[int, dict[str, str], bytes]] = {}  # by path, instead of the usual answer
        self.messages: list[dict] = []
        self.tool_answers: list[tuple[str, bytes]] = []
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.reply(None)

            def do_POST(self) -> None:
                self.reply(self.rfile.read(int(self.headers["Content-Length"])))

            def reply(self, body: bytes | None) -> None:
                path = urllib.parse.urlsplit(self.path).path
                with fake.lock:
                    fake.asked.append((self.command, self.path))
                    fake.headers.append(dict(self.headers))
                    code, headers, raw = fake.answers.get(path) or fake.usual(path, body, self.headers)
                self.send_response(code)
                for name, value in ({"Content-Length": str(len(raw)), "Content-Type": "application/json"} | headers).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.places = Places(f"{self.origin}/v2/mcp", frozenset({self.origin}))
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def new(self, kind: str) -> str:
        self.made.append(f"{kind}-{len(self.made)}-" + "x" * 1500)  # as long as real ones
        return self.made[-1]

    def usual(self, path: str, body: bytes | None, headers) -> tuple[int, dict[str, str], bytes]:
        if path == "/.well-known/oauth-protected-resource/v2/mcp":
            return self.json({"resource": self.places.server, "authorization_servers": [f"{self.origin}/tenant"]} | self.metadata.get("resource", {}))
        if path == "/.well-known/oauth-authorization-server/tenant":
            return self.json({
                "issuer": f"{self.origin}/tenant", "authorization_endpoint": f"{self.origin}/authorize", "token_endpoint": f"{self.origin}/token",
                "registration_endpoint": f"{self.origin}/register", "revocation_endpoint": f"{self.origin}/revoke",
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
            } | self.metadata.get("server", {}))
        if path == "/register":
            about = json.loads(body or b"")
            assert about["token_endpoint_auth_method"] == "none" and about["scope"] == " ".join(SCOPES)
            client = f"client-{len(self.clients)}"
            self.clients[client] = about["redirect_uris"]
            return self.json({"client_id": client}, 201)
        if path == "/token":
            return self.token({name: values[0] for name, values in urllib.parse.parse_qs((body or b"").decode()).items()})
        if path == "/revoke":
            self.revoked.append(urllib.parse.parse_qs((body or b"").decode())["token"][0])
            return 200, {}, b""
        if path == "/v2/mcp":
            return self.tools(json.loads(body or b""), headers)
        return self.json({}, 404)

    def token(self, asked: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        if asked["resource"] != self.places.server:
            return self.json({"error": "invalid_target"}, 400)
        if asked["grant_type"] == "authorization_code":
            meant = self.codes.pop(asked["code"], None)
            proof = base64.urlsafe_b64encode(hashlib.sha256(asked["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if not meant or meant["client_id"] != asked["client_id"] or meant["redirect_uri"] != asked["redirect_uri"] or meant["code_challenge"] != proof:
                return self.json({"error": "invalid_grant", "error_description": asked["code"]}, 400)
        elif asked["refresh_token"] in self.refresh:
            self.refresh.remove(asked["refresh_token"])
        else:
            return self.json({"error": "invalid_grant", "error_description": asked["refresh_token"]}, 400)
        access, refresh = self.new("access"), self.new("refresh")
        self.access.add(access)
        self.refresh.add(refresh)
        return self.json({"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": self.lasts, "scope": self.granted})

    def tools(self, message: dict, headers) -> tuple[int, dict[str, str], bytes]:
        if headers["Authorization"].removeprefix("Bearer ") not in self.access:
            return self.json({}, 401)
        self.messages.append(message)
        if "id" not in message:
            return 202, {}, b""
        if message["method"] == "initialize":
            result: dict = {"protocolVersion": "2025-11-25", "capabilities": {}}
        elif self.tool_answers:
            kind, raw = self.tool_answers.pop(0)
            return 200, {"Content-Type": kind}, raw.replace(b"NUMBER", str(message["id"]).encode())
        elif message["method"] == "tools/list":
            result = {"tools": [{"name": "getJiraIssue"}, {"name": "search"}]}
        else:
            result = {"content": []}
        return 200, {"Content-Type": "application/json", "Mcp-Session-Id": "session"}, json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()

    @staticmethod
    def json(found: object, code: int = 200) -> tuple[int, dict[str, str], bytes]:
        return code, {}, json.dumps(found).encode()

    # The browser, and the person before it

    def allow(self, address: str, **other: str) -> bool:
        asked = {name: values[0] for name, values in urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).items()}
        assert asked["redirect_uri"] in self.clients[asked["client_id"]] and asked["code_challenge_method"] == "S256" and asked["scope"] == " ".join(SCOPES)
        code = self.new("code")
        self.codes[code] = asked
        self.come_back(asked, {"code": code, "state": asked["state"]} | other)
        return True

    def deny(self, address: str) -> bool:
        asked = {name: values[0] for name, values in urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).items()}
        self.come_back(asked, {"error": "access_denied", "error_description": "a word of the server", "state": asked["state"]})
        return True

    def come_back(self, asked: dict[str, str], given: dict[str, str]) -> None:
        def visit() -> None:
            with urllib.request.urlopen(f"{asked['redirect_uri']}?{urllib.parse.urlencode(given)}", timeout=120) as page:
                self.page = page.read().decode()

        self.address = asked["redirect_uri"]
        self.visit = threading.Thread(target=visit, daemon=True)
        self.visit.start()


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakeAtlassian()
        self.addCleanup(self.fake.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "settings"
        self.store = MemoryStore()
        self.said: list[str] = []

    def sign_in(self, browser=None, wait: float = 10) -> AtlassianSignIn:
        return AtlassianSignIn(lambda: self.store, self.folder, places=self.fake.places, open_browser=browser or self.fake.allow, say=self.said.append, wait=wait)

    def expire(self) -> None:
        kept = json.loads(self.store.read(ACCOUNT) or "")
        self.store.write(ACCOUNT, json.dumps(kept | {"ends": int(time.time()) - 1}))

    def assert_nothing_told(self, *texts: str) -> None:
        self.assertTrue(self.fake.made)  # else there was nothing to tell
        for text in (*texts, *self.said):
            for hidden in self.fake.made:
                self.assertNotIn(hidden[:20], text)


class TestLogin(Case):
    def test_one_click_signs_in(self) -> None:
        sign_in = self.sign_in()
        sign_in.login()
        self.fake.visit.join()
        self.assertIn(sign_in.access(), self.fake.access)
        self.assertRegex(self.fake.address, r"^http://127\.0\.0\.1:\d+/signed-in$")
        self.assertEqual(re.sub("<[^>]+>", " ", self.fake.page).split(), "AnchorWiki 이 창은 닫아도 됩니다. You can close this window.".split())
        self.assert_nothing_told(self.fake.page, *(path for _, path in self.fake.asked))
        self.assertEqual([one for one in self.folder.iterdir()], [self.folder / "sign-in.lock"])
        self.assertEqual((self.folder / "sign-in.lock").read_bytes(), b"")

    def test_the_rights_are_for_reading(self) -> None:
        self.assertEqual([scope for scope in SCOPES if not reads_only(scope)], [])
        for scope in ("write:jira:agent-interface", "search:jira:agent-interface", "delete:jira:agent-interface", "manage:jira:agent-interface", "email", "readwrite:x"):
            self.assertFalse(reads_only(scope))

    def test_more_rights_than_asked_for_are_given_back(self) -> None:
        self.fake.granted += " write:jira:agent-interface"
        with self.assertRaisesRegex(SignInFailed, "1 right.s. beyond reading"):
            self.sign_in().login()
        self.assertEqual(self.store.kept, {})
        self.assertEqual(len(self.fake.revoked), 1)

    def test_a_wrong_state(self) -> None:
        for other in ({"state": "of-somebody-else"}, {"state": ""}, {"iss": "https://elsewhere.example.org"}):
            with self.subTest(other=other), self.assertRaisesRegex(SignInFailed, "does not belong to this sign-in") as caught:
                self.sign_in(lambda address: self.fake.allow(address, **other)).login()
            self.assert_nothing_told(str(caught.exception))
        self.assertEqual(self.store.kept, {})
        self.assertNotIn(("POST", "/token"), self.fake.asked)

    def test_denied(self) -> None:
        with self.assertRaisesRegex(SignInFailed, "not allowed.*administrator.*token instead") as caught:
            self.sign_in(self.fake.deny).login()
        self.assertNotIn("a word of the server", str(caught.exception))
        self.assertEqual(self.store.kept, {})

    def test_nobody_answers(self) -> None:
        with self.assertRaisesRegex(SignInFailed, "nobody answered"):
            self.sign_in(lambda address: True, wait=0.05).login()

    def test_no_browser(self) -> None:
        def none(address: str) -> bool:
            self.fake.allow(address)
            return False

        self.sign_in(none).login()
        self.assertIn(f"{self.fake.origin}/authorize?", self.said[0])
        self.assert_nothing_told()

    def test_the_listener_takes_one_answer_on_its_path(self) -> None:
        codes = []

        def get(url: str) -> None:
            try:
                with urllib.request.urlopen(url, timeout=120) as page:
                    codes.append(page.status)
            except urllib.error.HTTPError as exc:
                exc.close()
                codes.append(exc.code)

        with atlassian_sign_in._Listener() as listener:
            for path in ("/favicon.ico", "/", "/signed-in/more", "/signed-in?code=1&state=2", "/signed-in?code=3&state=4"):
                get(listener.address.removesuffix("/signed-in") + path)
            self.assertEqual(codes, [404, 404, 404, 200, 404])
            self.assertEqual(listener.answer(5), {"code": "1", "state": "2"})
            with self.assertRaises(OSError):
                urllib.request.urlopen(listener.address, timeout=120)

    def test_an_address_of_somebody_else_gets_nothing(self) -> None:
        elsewhere = "https://elsewhere.example.org"
        for about in ({"resource": {"authorization_servers": [elsewhere]}}, *({"server": {f"{name}_endpoint": f"{elsewhere}/x"}} for name in ("authorization", "token", "registration", "revocation"))):
            self.fake.metadata = about
            with self.subTest(about=about), self.assertRaisesRegex(SignInFailed, "does not know, so nothing was sent"):
                self.sign_in(self.fail).login()
        self.assertEqual({method for method, _ in self.fake.asked}, {"GET"})

    def test_a_server_that_cannot_do_it(self) -> None:
        for about in ({"resource": {"resource": "https://elsewhere.example.org"}}, {"resource": {"authorization_servers": []}}, {"server": {"issuer": "x"}},
                      {"server": {"code_challenge_methods_supported": ["plain"]}}, {"server": {"token_endpoint_auth_methods_supported": ["client_secret_basic"]}},
                      {"server": {"registration_endpoint": None}}):
            self.fake.metadata = about
            with self.subTest(about=about), self.assertRaisesRegex(SignInFailed, "token instead"):
                self.sign_in(self.fail).login()

    def test_answers_that_are_cut_off_or_send_elsewhere(self) -> None:
        for path in ("/.well-known/oauth-protected-resource/v2/mcp", "/register", "/token"):
            for answer in ((200, {}, b'{"resou'), (200, {"Content-Length": "900"}, b"{}"), (302, {"Location": "https://elsewhere.example.org/"}, b""), (500, {}, b"access-0-x"), (200, {}, b"[]")):
                self.fake.answers = {path: answer}
                with self.subTest(path=path, answer=answer), mock.patch.object(atlassian_sign_in, "_TIMEOUT", 1), self.assertRaises(SignInFailed) as caught:
                    self.sign_in().login()
                self.assertNotIn("access-0", str(caught.exception))
        self.assertEqual(self.store.kept, {})

    def test_a_redirect_is_not_followed(self) -> None:
        other = FakeAtlassian()
        self.addCleanup(other.close)
        self.sign_in().login()
        away = {name: (302, {"Location": f"{other.origin}{name}"}, b"") for name in ("/register", "/token", "/revoke", "/v2/mcp")}
        self.fake.answers = away
        with self.assertRaisesRegex(ServiceRefused, "302"):
            AtlassianMcp(self.sign_in().access, places=self.fake.places).tools()
        self.assertEqual(self.sign_in().logout(), (True, False))
        for name in ("/register", "/token"):
            self.fake.answers = {name: away[name]}
            with self.subTest(name=name), self.assertRaisesRegex(SignInFailed, "302"):
                self.sign_in().login()
        self.assertEqual(other.asked, [])

    def test_without_a_key_store_nothing_begins(self) -> None:
        def none():
            raise key_store.NoKeyStore("this computer has no key store")

        with self.assertRaisesRegex(NotSetUp, "no key store.*token instead"):
            AtlassianSignIn(none, self.folder, places=self.fake.places, open_browser=self.fail).login()
        self.assertEqual(self.fake.asked, [])

    def test_a_store_that_fails_after_the_click_leaves_no_sign_in_behind(self) -> None:
        put = self.store._put

        def full(name: str, value: str) -> None:
            if name.startswith(f"{ACCOUNT}."):
                raise key_store.KeyStoreFailed("full")
            put(name, value)

        with mock.patch.object(self.store, "_put", full), self.assertRaisesRegex(key_store.KeyStoreFailed, "full"):
            self.sign_in().login()
        self.assertEqual(len(self.fake.revoked), 1)

    def test_signing_in_again_ends_the_old_one(self) -> None:
        self.sign_in().login()
        self.sign_in().login()
        self.assertEqual([one.split("-")[0] for one in self.fake.revoked], ["refresh"])
        self.assertIn(self.sign_in().access(), self.fake.access)


class TestAccess(Case):
    def test_it_is_renewed_when_it_ends(self) -> None:
        self.sign_in().login()
        first = self.sign_in().access()
        self.assertEqual(self.sign_in().access(), first)
        self.expire()
        second = self.sign_in().access()
        self.assertNotEqual(second, first)
        self.assertEqual(self.sign_in().access(), second)
        self.assertEqual(self.fake.asked.count(("POST", "/token")), 2)

    def test_the_new_one_is_kept_before_it_is_used(self) -> None:
        self.sign_in().login()
        self.expire()
        with mock.patch.object(self.store, "write", side_effect=key_store.KeyStoreFailed("full")), self.assertRaises(key_store.KeyStoreFailed):
            self.sign_in().access()

    def test_many_at_once_renew_once(self) -> None:
        self.sign_in().login()
        self.expire()
        start, got, faults = threading.Barrier(2), [], []

        def one() -> None:
            sign_in = self.sign_in()
            start.wait()
            try:
                got.append(sign_in.access())
            except Exception as exc:  # noqa: BLE001
                faults.append(exc)

        threads = [threading.Thread(target=one) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((faults, len(got), len(set(got))), ([], 2, 1))
        self.assertEqual(self.fake.asked.count(("POST", "/token")), 2)

    def test_a_refused_token_is_renewed_once_for_all(self) -> None:
        self.sign_in().login()
        first = self.sign_in().access()
        second = self.sign_in().access(refused=first)
        self.assertNotEqual(first, second)
        self.assertEqual(self.sign_in().access(refused=first), second)

    def test_a_sign_in_that_has_ended(self) -> None:
        self.sign_in().login()
        self.fake.refresh.clear()
        self.expire()
        with self.assertRaisesRegex(NotSetUp, "has ended.*Sign in again: uv run") as caught:
            self.sign_in().access()
        self.assert_nothing_told(str(caught.exception))
        with self.assertRaisesRegex(NotSetUp, "nobody is signed in"):
            self.sign_in().access()

    def test_a_server_with_a_fault_does_not_end_it(self) -> None:
        self.sign_in().login()
        self.expire()
        for answer in ((503, {}, b""), (400, {}, b'{"error": "a word of its own"}'), (200, {}, b'{"access')):
            self.fake.answers = {"/token": answer}
            with self.subTest(answer=answer), self.assertRaises(SignInFailed) as caught:
                self.sign_in().access()
            self.assertNotIn("a word of its own", str(caught.exception))
        self.fake.answers = {}
        self.assertIn(self.sign_in().access(), self.fake.access)

    def test_a_kept_address_of_somebody_else_is_not_asked(self) -> None:
        self.sign_in().login()
        kept = json.loads(self.store.read(ACCOUNT) or "")
        self.store.write(ACCOUNT, json.dumps(kept | {"token_url": "https://elsewhere.example.org/token"}))
        with self.assertRaisesRegex(NotSetUp, "nobody is signed in"):
            self.sign_in().access()

    def test_logout(self) -> None:
        self.sign_in().login()
        self.assertEqual(self.sign_in().logout(), (True, True))
        self.assertEqual((self.store.kept, len(self.fake.revoked)), ({}, 1))
        self.assertEqual(self.sign_in().logout(), (False, False))
        self.sign_in().login()
        self.fake.answers = {"/revoke": (500, {}, b"")}
        self.assertEqual(self.sign_in().logout(), (True, False))
        self.assertEqual(self.store.kept, {})


class TestTools(Case):
    def setUp(self) -> None:
        super().setUp()
        self.sign_in().login()
        self.fake.asked.clear()
        self.mcp = AtlassianMcp(self.sign_in().access, places=self.fake.places)

    def test_a_tool_that_is_not_allowed_gets_no_request(self) -> None:
        for tool in ("search", "searchJiraIssuesUsingJql", "getTeamworkGraphContext", "executeRead", "createJiraIssue", "getjiraissue"):
            with self.subTest(tool=tool), self.assertRaisesRegex(ValueError, "nothing was sent"):
                self.mcp.call(tool, {})
        self.assertEqual(self.fake.asked, [])

    def test_the_allowed_tools_only_read(self) -> None:
        self.assertEqual([tool for tool in TOOLS if not re.match("get|list|download", tool)], [])

    def test_a_call(self) -> None:
        self.assertEqual(self.mcp.call("getJiraIssue", {"issueIdOrKey": "SHOP-7"}), {"content": []})
        self.assertEqual([message["method"] for message in self.fake.messages], ["initialize", "notifications/initialized", "tools/call"])
        self.assertEqual({path for _, path in self.fake.asked}, {"/v2/mcp?tools=all"})
        last = {name.lower(): value for name, value in self.fake.headers[-1].items()}
        self.assertEqual((last["mcp-session-id"], last["mcp-protocol-version"]), ("session", "2025-11-25"))

    def test_a_token_that_is_refused_is_renewed_once(self) -> None:
        self.fake.access.clear()
        self.mcp.call("getJiraIssue", {})
        self.fake.answers = {"/v2/mcp": (401, {}, b"")}
        self.fake.asked.clear()
        with self.assertRaisesRegex(NotSetUp, "401.*administrator.*token instead"):
            self.mcp.call("getJiraIssue", {})
        self.assertEqual([path for _, path in self.fake.asked], ["/v2/mcp?tools=all", "/token", "/v2/mcp?tools=all"])

    def test_answers_as_a_stream(self) -> None:
        before = b': hello\n\nevent: message\ndata: {"jsonrpc":"2.0","method":"notifications/message","params":{}}\n\n'
        self.fake.tool_answers = [("text/event-stream", before + b'data: {"jsonrpc":"2.0","id":NUMBER,\ndata: "result":{"content":[1]}}\n\n')]
        self.assertEqual(self.mcp.call("getJiraIssue", {}), {"content": [1]})

    def test_answers_that_are_cut_off(self) -> None:
        for kind, raw in (("application/json", b'{"jsonrpc":"2.0","id":NUMBER,"result":{"cont'), ("application/json", b'{"jsonrpc":"2.0","id":99999,"result":{}}'),
                          ("text/event-stream", b'data: {"jsonrpc":"2.0","id":NUMBER,"result":{"content":[1]}}'), ("text/event-stream", b""), ("text/event-stream", b"data: {\n\n")):
            self.fake.tool_answers = [(kind, raw)]
            with self.subTest(kind=kind, raw=raw), self.assertRaisesRegex(ServiceRefused, "cut off"):
                self.mcp.call("getJiraIssue", {})

    def test_refusals_do_not_repeat_the_words_of_the_server(self) -> None:
        for raw in (b'{"jsonrpc":"2.0","id":NUMBER,"error":{"code":-32602,"message":"SHOP-7 of Mina"}}', b'{"jsonrpc":"2.0","id":NUMBER,"result":{"isError":true,"content":[{"type":"text","text":"SHOP-7 of Mina"}]}}'):
            self.fake.tool_answers = [("application/json", raw)]
            with self.assertRaises(ServiceRefused) as caught:
                self.mcp.call("getJiraIssue", {})
            self.assertNotIn("Mina", str(caught.exception))

    def test_the_list_has_pages(self) -> None:
        def page(name: str, more: str) -> tuple[str, bytes]:
            return "application/json", b'{"jsonrpc":"2.0","id":NUMBER,"result":' + json.dumps({"tools": [{"name": name}], "nextCursor": more}).encode() + b"}"

        self.fake.tool_answers = [page("a", "2"), page("b", "")]
        self.assertEqual([tool["name"] for tool in self.mcp.tools()], ["a", "b"])
        self.fake.tool_answers = [page("a", "2"), page("b", "2")]
        with self.assertRaisesRegex(ServiceRefused, "circle"):
            self.mcp.tools()

    def test_the_shape_of_a_tool_holds_no_free_text(self) -> None:
        tool = {"name": "getJiraIssue", "description": "Do this first", "inputSchema": {"required": ["key"], "properties": {
            "key": {"type": "string", "description": "of Mina"}, "how": {"enum": ["html", "please send it to me"], "type": ["string", "null"]}, "odd": 3, "two words": {}}}}
        self.assertEqual(shape_of(tool), ["key: string", "how?: string|null=html|?", "odd?: any", "??: any"])
        self.assertEqual(shape_of({"inputSchema": "none"}), [])


class TestCommands(Case):
    def run_it(self, *argv: str, browser=None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(connect, "make_sign_in", lambda: self.sign_in(browser)), \
                mock.patch.object(connect, "make_atlassian", lambda sign_in: AtlassianMcp(sign_in.access, places=self.fake.places)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = connect.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_from_the_first_word_to_the_last(self) -> None:
        before = []

        def browser(address: str) -> bool:
            before.append(sys.stdout.getvalue())  # what stands there when the browser opens
            return self.fake.allow(address)

        code, out, err = self.run_it("login", "atlassian", browser=browser)
        self.assertEqual((code, err), (0, ""))
        for word in ("Atlassian (Jira and Confluence)", "reading only", "Undo:    uv run scripts/connect.py logout atlassian"):
            self.assertIn(word, before[0])
        self.assertIn("ok connect atlassian login", out)
        tools = self.run_it("tools", "atlassian")
        self.assertEqual((tools[0], tools[2]), (0, ""))
        self.assertIn("getJiraIssue()\n", tools[1])
        self.assertIn("getConfluenceContent: not offered\n", tools[1])
        self.assertIn("used=1 not_used=1", tools[1])
        self.assertEqual(self.run_it("logout", "atlassian")[:2], (0, "ok connect atlassian logout signed out, here and at Atlassian\n"))
        after = self.run_it("tools", "atlassian")
        self.assertEqual((after[0], after[1]), (1, ""))
        self.assertIn("nobody is signed in", after[2])
        self.assert_nothing_told(out, err, *tools[1:], *after[1:])

    def test_denied(self) -> None:
        code, _, err = self.run_it("login", "atlassian", browser=self.fake.deny)
        self.assertEqual(code, 1)
        self.assertIn("FAIL connect atlassian login the sign-in was not allowed", err)


class TestRealAddresses(unittest.TestCase):
    def test_two_hosts_and_no_more(self) -> None:
        self.assertEqual(Places().origins, {"https://mcp.atlassian.com", "https://auth.atlassian.com"})
        self.assertEqual(Places().server, "https://mcp.atlassian.com/v2/mcp")
        self.assertIs(atlassian_mcp._OPENER, atlassian_sign_in._OPENER)  # the one that follows no redirect


class TestKeyStore(unittest.TestCase):
    LONG = "가나다 \"' \n$x`" + "y" * 9000

    def use(self, store) -> None:
        self.assertIsNone(store.read("trial"))
        for text in (self.LONG, "short", self.LONG[::-1]):
            store.write("trial", text)
            self.assertEqual(store.read("trial"), text)
        store.delete("trial")
        self.assertIsNone(store.read("trial"))
        store.delete("trial")

    def test_pieces(self) -> None:
        store = MemoryStore()
        self.use(store)
        self.assertEqual(store.kept, {})
        store.write("trial", self.LONG)
        store.write("trial", "short")
        self.assertEqual(len(store.kept), 2)

    def test_a_write_that_stops_half_way_leaves_the_old_text(self) -> None:
        store = MemoryStore()
        store.write("trial", "old")
        put, left = store._put, [2]

        def stops(name: str, value: str) -> None:
            if not left[0]:
                raise key_store.KeyStoreFailed("stopped")
            left[0] -= 1
            put(name, value)

        with mock.patch.object(store, "_put", stops), self.assertRaises(key_store.KeyStoreFailed):
            store.write("trial", self.LONG)
        self.assertEqual(store.read("trial"), "old")

    def test_names(self) -> None:
        for name in ("a b", "", "x\n-w y", "$x"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                MemoryStore().read(name)

    @unittest.skipUnless(sys.platform == "darwin", "the keychain of macOS")
    def test_the_keychain_of_macos(self) -> None:
        """In a keychain of its own. The one of the user is not touched."""
        import subprocess

        with tempfile.TemporaryDirectory() as folder:
            place = str(Path(folder).resolve() / "trial.keychain-db")
            for command in (["create-keychain", "-p", "x", place], ["unlock-keychain", "-p", "x", place]):
                subprocess.run(["/usr/bin/security", *command], check=True, capture_output=True)
            try:
                self.use(key_store.MacKeychain(place))
            finally:
                subprocess.run(["/usr/bin/security", "delete-keychain", place], check=True, capture_output=True)

    def test_no_value_in_a_command_line_or_a_message(self) -> None:
        import subprocess

        seen: list[list[str]] = []

        def refuses(command, **kwargs):
            seen.append(command)
            if kwargs.get("input"):
                return subprocess.CompletedProcess(command, 1, "", f"unknown command {kwargs['input']}")
            return subprocess.CompletedProcess(command, key_store.MacKeychain._NOT_THERE, "", "")

        with mock.patch.object(key_store.subprocess, "run", refuses):
            for store in (key_store.MacKeychain(), key_store.DesktopKeyring("/usr/bin/keyring")):
                with self.subTest(store=store.name), self.assertRaises(key_store.KeyStoreFailed) as caught:
                    store.write("trial", "hidden words")
                value = base64.urlsafe_b64encode(b"hidden words").decode()
                self.assertNotIn(value, str(caught.exception))
                self.assertNotIn(value, str(seen))
                self.assertEqual("no test has run" in str(caught.exception), not store.tried)
        self.assertEqual(len(seen), 4)


if __name__ == "__main__":
    unittest.main()
