"""Asks a git server, as a stranger would, whether it shows a repository to anyone."""

from __future__ import annotations

import socket
import ssl
import threading
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote, urlsplit

from gungye_wiki.domain.publicity import Seen

_QUESTION = "/info/refs?service=git-upload-pack"
_HEADERS = {"User-Agent": "git/2.0 (push check)", "Git-Protocol": "version=2", "Accept": "*/*"}


class _Elsewhere(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Goes along on the same server, and to another one only where git itself would find a repository."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        there = urlsplit(newurl)
        asks_git = there.path.endswith("/info/refs") and "service=git-upload-pack" in there.query
        if there.hostname != urlsplit(req.full_url).hostname and not asks_git:
            raise _Elsewhere(code)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _ssl_context() -> ssl.SSLContext:
    """Explicitly build the default TLS context so SSL_CERT_FILE / SSL_CERT_DIR are honored."""
    return ssl.create_default_context()


def _ask(address: str, seconds: float) -> Seen:
    # Built by hand: no handler for logins or cookies is in it, and urllib reads no .netrc.
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(context=_ssl_context()), _Redirects(),
        urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    start, host, path = (parts := urlsplit(address)).scheme, parts.netloc, parts.path
    asked = f"{start}://{host.encode('idna').decode('ascii') if not host.isascii() else host}{quote(path, safe='/%~:@!$&()*+,;=')}"
    try:
        with opener.open(urllib.request.Request(asked + _QUESTION, headers=_HEADERS), timeout=seconds) as answer:
            return Seen(answer.status, answer.headers.get("Content-Type", ""))  # the body is never read
    except _Elsewhere as exc:
        return Seen(exc.status, elsewhere=True)
    except urllib.error.HTTPError as exc:
        with exc:
            return Seen(exc.code, exc.headers.get("Content-Type", "") if exc.headers else "")


def _trouble(exc: BaseException) -> str:
    """In our own words: the text of an error can hold the login of a proxy."""
    cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(cause, TimeoutError):
        return "no answer in time"
    if isinstance(cause, socket.gaierror):
        return "this server name is not known"
    if isinstance(cause, ssl.SSLError):
        return "no secure connection"
    if isinstance(cause, ConnectionError):
        return "no connection"
    return "no usable answer"


class AnonymousQuestion:
    """See `Publicity`."""

    def __init__(self, seconds: float = 5.0) -> None:
        self.seconds = seconds

    def ask(self, address: str) -> Seen:
        """In a thread of its own: looking up a name and slow headers know no time limit."""
        found: list[Seen] = []

        def run() -> None:
            try:
                found.append(_ask(address, self.seconds))
            except Exception as exc:  # noqa: BLE001 - whatever happens, the answer is "not known"
                found.append(Seen(trouble=_trouble(exc)))

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(self.seconds)
        return found[0] if found else Seen(trouble="no answer in time")
