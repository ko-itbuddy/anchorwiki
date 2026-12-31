"""Signs in to Atlassian in the browser, for reading only, and keeps the sign-in in the key store of the system.

The rules it follows:
https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization
RFC 8252 (programs on a computer), RFC 7636 (PKCE), RFC 7591 (registration), RFC 8707 (`resource`), RFC 9207 (`iss`), RFC 7009 (revoking)

No code, no token and nothing that the server wrote stands in a message or a log: only words from a fixed list.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import http.client
import json
import queue
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.connectors._http import NotSetUp
from gungye_wiki.adapters.system.file_lock import take_lock
from gungye_wiki.ports.protocols import KeyStorePort

SCOPES = ("read:jira:agent-interface", "read:confluence:agent-interface", "offline_access")  # the last one lets a sign-in be renewed
LOGIN = "uv run scripts/connect.py login atlassian"
LOGOUT = "uv run scripts/connect.py logout atlassian"
TOKEN_WAY = "docs/conventions.md, section 5, tells how to connect with a token instead"
ACCOUNT = "atlassian"
WAIT = 300  # seconds for the person in the browser
_TIMEOUT = 30  # seconds for one request
_MOST = 1_000_000  # bytes of one answer
_EARLY = 60  # seconds before its end a token is renewed
_WORDS = frozenset({  # of RFC 6749, 7591 and 8707: all that is repeated of an answer
    "access_denied", "invalid_client", "invalid_client_metadata", "invalid_grant", "invalid_redirect_uri", "invalid_request",
    "invalid_scope", "invalid_target", "server_error", "temporarily_unavailable", "unauthorized_client", "unsupported_grant_type",
    "unsupported_response_type",
})
_ENDED = frozenset({"invalid_client", "invalid_grant", "unauthorized_client"})
_PAGE = '<!doctype html><meta charset="utf-8"><title>Gungye Wiki</title><p>이 창은 닫아도 됩니다.<p>You can close this window.'.encode()


class SignInFailed(OSError):
    """It did not work this time. The text says what a person can do."""


@dataclass(frozen=True)
class Places:
    """Whom to ask. `origins` are all the addresses that ever get a request, whatever a description names."""

    server: str = "https://mcp.atlassian.com/v2/mcp"
    origins: frozenset[str] = frozenset({"https://mcp.atlassian.com", "https://auth.atlassian.com"})


@dataclass(frozen=True)
class _Doors:
    issuer: str
    authorize: str
    token: str
    register: str
    revoke: str


@dataclass(frozen=True)
class _SignIn:
    client: str
    token_url: str
    revoke_url: str
    ends: int
    access: str = field(repr=False)
    refresh: str = field(repr=False)


def reads_only(scope: str) -> bool:
    return scope == "offline_access" or scope.startswith("read:")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take a code or a token somewhere else."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class _Refused(Exception):
    def __init__(self, code: int, word: str) -> None:
        super().__init__(f"{code} {word}".strip())
        self.code, self.word = code, word


class AtlassianSignIn:
    def __init__(
        self,
        store: Callable[[], KeyStorePort],
        folder: Path,
        *,
        places: Places = Places(),
        open_browser: Callable[[str], bool] = webbrowser.open,
        say: Callable[[str], None] = print,
        wait: float = WAIT,
    ) -> None:
        self._find_store = store
        self._folder = folder
        self._places = places
        self._open_browser = open_browser
        self._say = say
        self._wait = wait
        self._store: KeyStorePort | None = None

    # What the commands do

    def login(self) -> None:
        with self._alone():  # nobody clicks in the browser before it is sure that the sign-in can be kept
            self._keys().write(f"{ACCOUNT}-trial", "x")
            self._keys().delete(f"{ACCOUNT}-trial")
        try:
            doors = self._doors()
        except _Refused as exc:
            raise SignInFailed(f"the server does not say where to sign in ({exc}). {TOKEN_WAY}") from None
        with _Listener() as listener:
            client = self._register(doors, listener.address)
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
            asked = {
                "response_type": "code", "client_id": client, "redirect_uri": listener.address, "scope": " ".join(SCOPES), "state": state,
                "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
                "code_challenge_method": "S256", "resource": self._places.server,
            }
            address = f"{doors.authorize}{'&' if '?' in doors.authorize else '?'}{urllib.parse.urlencode(asked)}"
            if not self._open_browser(address):
                self._say(f"No browser opened. Open this address on this computer:\n{address}")
            code = self._code_from(listener.answer(self._wait), state, doors.issuer)
            answer = self._token(doors.token, {
                "grant_type": "authorization_code", "code": code, "redirect_uri": listener.address, "client_id": client, "code_verifier": verifier,
            })
        new = self._sign_in(answer, client, doors.token, doors.revoke, "")
        extra = [scope for scope in str(answer.get("scope") or "").split() if not reads_only(scope)]
        if extra:
            self._revoke(new)
            raise SignInFailed(f"the server gave {len(extra)} right(s) beyond reading, so the sign-in was not kept. {TOKEN_WAY}")
        try:
            with self._alone():
                old = self._read()
                self._write(new)
        except OSError:
            self._revoke(new)  # a sign-in that nobody keeps
            raise
        if old:
            self._revoke(old)

    def logout(self) -> tuple[bool, bool]:
        """Whether there was a sign-in, and whether the server was told that it is over."""
        with self._alone():
            old = self._read()
            self._keys().delete(ACCOUNT)
        return old is not None, old is not None and self._revoke(old)

    def has_credentials(self) -> bool:
        """Whether a sign-in is stored, without renewing it or calling Atlassian."""
        return self._read() is not None

    def access(self, refused: str = "") -> str:
        """A token that is good for a request now. `refused` is one that the server did not take."""
        with self._alone():
            now = self._read()
            if now is None:
                raise NotSetUp(f"nobody is signed in to Atlassian on this computer. Run in a terminal window: {LOGIN}")
            if now.access != refused and now.ends - _EARLY > time.time():
                return now.access
            if not now.refresh:
                raise self._over()
            try:
                answer = self._token(now.token_url, {"grant_type": "refresh_token", "refresh_token": now.refresh, "client_id": now.client})
            except _Refused as exc:
                if exc.code in (401, 403) and exc.word not in _ENDED:
                    raise NotSetUp(f"Atlassian refused to renew the sign-in ({exc}). Sign in again: {LOGIN}. {TOKEN_WAY}") from None
                if exc.word not in _ENDED:
                    raise SignInFailed(f"the sign-in could not be renewed, the server answered {exc}: try again later") from None
                self._keys().delete(ACCOUNT)
                raise self._over() from None
            new = self._sign_in(answer, now.client, now.token_url, now.revoke_url, now.refresh)
            self._write(new)  # the old one is good for nothing any more
            return new.access

    # The parts of it

    @staticmethod
    def _over() -> NotSetUp:
        return NotSetUp(f"the sign-in to Atlassian has ended, as it does after some time without use. Sign in again: {LOGIN}. {TOKEN_WAY}")

    def _keys(self) -> KeyStorePort:
        if self._store is None:
            try:
                self._store = self._find_store()
            except OSError as exc:
                raise NotSetUp(f"{exc}. {TOKEN_WAY}") from None
        return self._store

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """A refresh token is good for one use: two programs that renew at once would end the sign-in."""
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(self._folder / "sign-in.lock", "a+b") as file:
            take_lock(file)
            yield

    def _read(self) -> _SignIn | None:
        text = self._keys().read(ACCOUNT)
        try:
            found = _SignIn(**json.loads(text or ""))
        except (TypeError, ValueError):
            return None
        known = origin_of(found.token_url) in self._places.origins and (not found.revoke_url or origin_of(found.revoke_url) in self._places.origins)
        return found if known else None

    def _write(self, new: _SignIn) -> None:
        self._keys().write(ACCOUNT, json.dumps(asdict(new)))

    @staticmethod
    def _sign_in(answer: dict[str, Any], client: str, token_url: str, revoke_url: str, refresh: str) -> _SignIn:
        access, lasts = answer.get("access_token"), answer.get("expires_in")
        if not isinstance(access, str) or not access or str(answer.get("token_type", "")).lower() != "bearer":
            raise SignInFailed("the server answered without a sign-in: try again")
        seconds = int(lasts) if isinstance(lasts, (int, float)) and lasts > 0 else 300
        return _SignIn(client, token_url, revoke_url, int(time.time()) + seconds, access, str(answer.get("refresh_token") or refresh))

    def _doors(self) -> _Doors:
        server = urllib.parse.urlsplit(self._places.server)
        about = self._ask(f"{origin_of(self._places.server)}/.well-known/oauth-protected-resource{server.path}")
        named = about.get("authorization_servers")
        issuer = str(named[0]) if isinstance(named, list) and named else ""
        if about.get("resource") != self._places.server or not issuer:
            raise SignInFailed(f"the server does not say where to sign in. {TOKEN_WAY}")
        place = urllib.parse.urlsplit(issuer)
        said = self._ask(f"{origin_of(issuer)}/.well-known/oauth-authorization-server{place.path.rstrip('/')}")
        if said.get("issuer") != issuer or "S256" not in (said.get("code_challenge_methods_supported") or ()) \
                or "none" not in (said.get("token_endpoint_auth_methods_supported") or ()) or not said.get("registration_endpoint"):
            raise SignInFailed(f"the server does not offer a sign-in that a program like this can use. {TOKEN_WAY}")
        doors = _Doors(issuer, *(str(said.get(f"{name}_endpoint") or "") for name in ("authorization", "token", "registration", "revocation")))
        for url in (doors.authorize, doors.token, doors.register, *filter(None, [doors.revoke])):
            self._check(url)
        return doors

    def _register(self, doors: _Doors, address: str) -> str:
        """Makes this program known, with exactly the address on which it listens."""
        about = {
            "client_name": "Gungye Wiki", "redirect_uris": [address], "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none", "scope": " ".join(SCOPES),
        }
        try:
            client = self._ask(doors.register, json.dumps(about).encode(), "application/json").get("client_id")
        except _Refused as exc:
            raise SignInFailed(f"the server did not take this program ({exc}). {TOKEN_WAY}") from None
        if not isinstance(client, str) or not client:
            raise SignInFailed(f"the server did not take this program. {TOKEN_WAY}")
        return client

    @staticmethod
    def _code_from(answer: dict[str, str] | None, state: str, issuer: str) -> str:
        if answer is None:
            raise SignInFailed(f"nobody answered in the browser, nothing was changed. Try again: {LOGIN}")
        if not hmac.compare_digest(answer.get("state", "").encode(), state.encode()) or answer.get("iss", issuer) != issuer:
            raise SignInFailed(f"the answer does not belong to this sign-in, so it was thrown away. Try again: {LOGIN}")
        if "error" in answer or not answer.get("code"):
            word = answer.get("error", "")
            if word == "access_denied":
                raise SignInFailed(f"the sign-in was not allowed: somebody pressed cancel, or an administrator of the site blocks it. {TOKEN_WAY}")
            raise SignInFailed(f"the sign-in did not work ({word if word in _WORDS else 'no reason that is known'}). {TOKEN_WAY}")
        return answer["code"]

    def _token(self, url: str, asked: dict[str, str]) -> dict[str, Any]:
        body = urllib.parse.urlencode(asked | {"resource": self._places.server}).encode()
        try:
            return self._ask(url, body, "application/x-www-form-urlencoded")
        except _Refused as exc:
            if asked["grant_type"] == "refresh_token":
                raise
            raise SignInFailed(f"the server did not complete the sign-in ({exc}). Try again: {LOGIN}") from None

    def _revoke(self, old: _SignIn) -> bool:
        if not old.revoke_url:
            return False
        kind, value = ("refresh_token", old.refresh) if old.refresh else ("access_token", old.access)
        body = urllib.parse.urlencode({"token": value, "token_type_hint": kind, "client_id": old.client}).encode()
        try:
            self._ask(old.revoke_url, body, "application/x-www-form-urlencoded", empty=True)
        except (OSError, _Refused):
            return False
        return True

    def _check(self, url: str) -> None:
        if origin_of(url) not in self._places.origins:
            raise SignInFailed(f"the server names an address that Gungye Wiki does not know, so nothing was sent there. {TOKEN_WAY}")

    def _ask(self, url: str, body: bytes | None = None, kind: str = "", *, empty: bool = False) -> dict[str, Any]:
        """A JSON object. `_Refused` holds the number of the answer and one of the known words."""
        self._check(url)
        headers = {"Accept": "application/json", "User-Agent": "Gungye Wiki"} | ({"Content-Type": kind} if kind else {})
        try:
            with _OPENER.open(urllib.request.Request(url, data=body, headers=headers), timeout=_TIMEOUT) as answer:
                raw = answer.read(_MOST)
        except urllib.error.HTTPError as exc:
            with exc:
                raise _Refused(exc.code, self._word(exc)) from None
        except (OSError, http.client.HTTPException) as exc:
            raise SignInFailed(f"{urllib.parse.urlsplit(url).hostname} could not be reached ({type(exc).__name__}): try again") from None
        if empty:
            return {}
        try:
            found = json.loads(raw)
        except ValueError:
            found = None
        if not isinstance(found, dict):
            raise SignInFailed("the answer of the server was cut off or is not what was expected: try again")
        return found

    @staticmethod
    def _word(exc: urllib.error.HTTPError) -> str:
        try:
            word = json.loads(exc.read(_MOST)).get("error")
        except (AttributeError, OSError, ValueError, http.client.HTTPException):
            return ""
        return word if isinstance(word, str) and word in _WORDS else ""


class _Listener:
    """Takes one answer of the browser, on this computer only, on a port that the system chooses."""

    PATH = "/signed-in"

    def __init__(self) -> None:
        answers: queue.Queue[dict[str, str]] = queue.Queue()
        first = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            timeout = 10  # a browser opens connections on which it says nothing

            def do_GET(self) -> None:
                parts = urllib.parse.urlsplit(self.path)
                mine = parts.path == _Listener.PATH and first.acquire(blocking=False)
                self.send_response(200 if mine else 404)
                for name, value in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(_PAGE) if mine else 0)),
                                    ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"), ("Connection", "close")):
                    self.send_header(name, value)
                self.end_headers()
                if mine:
                    self.wfile.write(_PAGE)
                    self.wfile.flush()
                    given = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
                    answers.put({name: values[0] for name, values in given.items() if len(values) == 1})

            def log_message(self, *args: Any) -> None:
                """The address holds the code."""

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *args: Any) -> None:
                """A browser that hangs up is no fault, and the text would hold the address."""

        self._answers = answers
        self._server = Server(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self._server.server_port}{self.PATH}"
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self) -> _Listener:
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def answer(self, wait: float) -> dict[str, str] | None:
        try:
            return self._answers.get(timeout=wait)
        except queue.Empty:
            return None
        finally:
            self.close()

    def close(self) -> None:
        if self._thread.is_alive():
            self._server.shutdown()
            self._thread.join()
        self._server.server_close()
