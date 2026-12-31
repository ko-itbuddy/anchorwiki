"""Shared HTTP helpers for external connectors (bounded reads + cross-origin auth stripping)."""

from __future__ import annotations

import email.utils
import http.client
import json
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from gungye_wiki.domain.design_unit import MAX_UNIT_IMAGE_BYTES

_SENSITIVE_HEADERS: frozenset[str] = frozenset({"authorization", "x-figma-token", "cookie"})


def same_origin(url_a: str, url_b: str) -> bool:
    if not url_a or not url_b:
        return False
    try:
        pa, pb = urllib.parse.urlparse(url_a), urllib.parse.urlparse(url_b)
    except ValueError:  # no address at all
        return False
    return (pa.scheme.lower(), pa.netloc.lower()) == (pb.scheme.lower(), pb.netloc.lower())


def filter_headers_for_url(headers: dict[str, str], target_url: str, allowed_origin_url: str | None) -> dict[str, str]:
    if not allowed_origin_url or same_origin(target_url, allowed_origin_url):
        return dict(headers)
    return {k: v for k, v in headers.items() if k.lower() not in _SENSITIVE_HEADERS}


class _CrossOriginStripRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> urllib.request.Request | None:
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and not same_origin(req.full_url, newurl):
            for hdr in list(new_req.headers.keys()):
                if hdr.lower() in _SENSITIVE_HEADERS:
                    del new_req.headers[hdr]
            for hdr in list(new_req.unredirected_hdrs.keys()):
                if hdr.lower() in _SENSITIVE_HEADERS:
                    del new_req.unredirected_hdrs[hdr]
        return new_req


_OPENER = urllib.request.build_opener(_CrossOriginStripRedirectHandler())


LONGEST_WAIT = 300  # seconds for one request, all waiting together
_WAIT_UNTOLD = 5
_CUT_OFF = "the answer of the service ended before it was whole: try again"
_WHAT_TO_DO = {
    401: "the token is missing, wrong or expired: make a new one and set it again, for Jira and Confluence "
    "Cloud the email too",
    403: "this token may not open it: ask for access, or give the token the right to read. Figma says so of a token "
    "that is wrong or expired too: then make a new one and set it again",
    404: "nothing is there, or this account may not see it: check the address, then the access",
    410: "the service has switched this kind of request off: this version of Gungye Wiki cannot read it, please report it",
}


class NotSetUp(RuntimeError):
    """A setting is missing on this machine."""


class ServiceRefused(OSError):
    """The service answered, but not with what was asked for. The text says what a person can do."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code = code


def _seconds_to_wait(told: str | None) -> int:
    """`Retry-After` is a number of seconds or a date."""
    raw = (told or "").strip()
    if raw.isdecimal():
        return int(raw)
    try:
        return max(0, round(email.utils.parsedate_to_datetime(raw).timestamp() - time.time()))
    except (TypeError, ValueError):
        return _WAIT_UNTOLD


def _refused(exc: urllib.error.HTTPError) -> ServiceRefused:
    what = _WHAT_TO_DO.get(exc.code) or (
        "the service has a fault at the moment: try again later" if exc.code >= 500 else "the service did not accept the request"
    )
    return ServiceRefused(exc.code, f"the service answered {exc.code}: {what}")


def _request(url: str, headers: dict[str, str], body: bytes | None = None) -> urllib.request.Request:
    """What cannot be sent is refused here, in words that show neither the token nor the address."""
    if not all(value.isascii() and value.isprintable() for value in headers.values()):
        raise NotSetUp("the token holds a sign that no token has, such as a line end: copy it once more and set it again")
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        parts = urllib.parse.urlsplit("")
    if parts.scheme not in ("http", "https") or not parts.hostname:  # the opener would read a file of this computer too
        raise ValueError("the service named a place that is no web address, so it was not opened")
    path, query = (urllib.parse.quote(part, safe=string.punctuation) for part in (parts.path, parts.query))
    address = urllib.parse.urlunsplit(parts._replace(path=path, query=query))
    return urllib.request.Request(address, data=body, headers=headers, method="GET" if body is None else "POST")


def _read(req: urllib.request.Request, timeout: int, max_bytes: int) -> bytes:
    """The whole answer, or one byte more than allowed. When the service is busy and says how long, it waits and asks again."""
    waited = 0
    while True:
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                data = resp.read(max_bytes + 1)
                if resp.length and len(data) <= max_bytes:  # `read` says nothing when fewer bytes come than were announced
                    raise OSError(_CUT_OFF)
                return data
        except urllib.error.HTTPError as exc:
            with exc:
                told = exc.headers.get("Retry-After")
                if exc.code != 429 and not (exc.code >= 500 and told):
                    raise _refused(exc) from None
                code, pause = exc.code, max(1, _seconds_to_wait(told))
        except http.client.HTTPException:
            raise OSError(_CUT_OFF) from None
        why = "too many requests" if code == 429 else "it cannot answer at the moment"
        if waited + pause > LONGEST_WAIT:
            raise ServiceRefused(code, f"the service answered {code}, {why}: try again in {pause} seconds")
        print(f"WARN the service asks to wait {pause} seconds, {why}", file=sys.stderr)
        time.sleep(pause)
        waited += pause


def safe_get_json(
    url: str,
    headers: dict[str, str],
    *,
    allowed_origin_url: str | None = None,
    timeout: int = 30,
    max_bytes: int = MAX_UNIT_IMAGE_BYTES,
) -> dict[str, Any]:
    req_headers = filter_headers_for_url(headers, url, allowed_origin_url)
    data = _read(_request(url, req_headers), timeout, max_bytes)
    if len(data) > max_bytes:
        raise ValueError(f"remote JSON payload exceeds max_bytes limit ({max_bytes})")
    try:
        answer = json.loads(data.decode("utf-8"))
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise ValueError("the service did not answer with JSON, perhaps with a sign-in page: check the base address and the token")
    return answer


def safe_any_json(
    url: str, headers: dict[str, str], *, body: bytes | None = None, timeout: int = 30, max_bytes: int = MAX_UNIT_IMAGE_BYTES,
) -> Any:
    """As `safe_get_json`, for a service that also answers with a list. With `body` the request is a POST, for a query that reads."""
    data = _read(_request(url, headers, body), timeout, max_bytes)
    if len(data) > max_bytes:
        raise ValueError(f"remote JSON payload exceeds max_bytes limit ({max_bytes})")
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError:
        raise ValueError("the service did not answer with JSON, perhaps with a sign-in page: check the address and the token") from None


def safe_get_bytes(
    url: str,
    headers: dict[str, str],
    *,
    allowed_origin_url: str | None = None,
    timeout: int = 30,
    max_bytes: int = MAX_UNIT_IMAGE_BYTES,
) -> bytes:
    req_headers = filter_headers_for_url(headers, url, allowed_origin_url)
    data = _read(_request(url, req_headers), timeout, max_bytes)
    if len(data) > max_bytes:
        raise ValueError(f"remote download exceeds max_bytes limit ({max_bytes})")
    return data


JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)
