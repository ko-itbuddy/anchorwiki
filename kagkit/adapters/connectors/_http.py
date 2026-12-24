"""Shared HTTP helpers for external connectors (bounded reads + cross-origin auth stripping)."""

from __future__ import annotations

import email.utils
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from kagkit.domain.design_unit import MAX_UNIT_IMAGE_BYTES

_SENSITIVE_HEADERS: frozenset[str] = frozenset({"authorization", "x-figma-token", "cookie"})


def same_origin(url_a: str, url_b: str) -> bool:
    if not url_a or not url_b:
        return False
    pa = urllib.parse.urlparse(url_a)
    pb = urllib.parse.urlparse(url_b)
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
_WHAT_TO_DO = {
    401: "the token is missing, wrong or expired: make a new one and set it again, for Jira and Confluence "
    "Cloud the email too",
    403: "the token is known but may not open this: ask for access, or give the token the right to read",
    404: "nothing is there, or this account may not see it: check the address, then the access",
    410: "the service has switched this kind of request off: this version of AnchorWiki cannot read it, please report it",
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
    if raw.isdigit():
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


def _read(req: urllib.request.Request, timeout: int, max_bytes: int) -> bytes:
    """The answer, up to one byte more than allowed. After 429 it waits as long as the service says and asks again."""
    waited = 0
    while True:
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                return resp.read(max_bytes + 1)
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code != 429:
                    raise _refused(exc) from None
                pause = max(1, _seconds_to_wait(exc.headers.get("Retry-After")))
        if waited + pause > LONGEST_WAIT:
            raise ServiceRefused(429, f"the service answered 429, too many requests: try again in {pause} seconds")
        print(f"WARN the service asks to wait {pause} seconds, too many requests", file=sys.stderr)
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
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    data = _read(req, timeout, max_bytes)
    if len(data) > max_bytes:
        raise ValueError(f"remote JSON payload exceeds max_bytes limit ({max_bytes})")
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError:
        raise ValueError("the service did not answer with JSON, perhaps with a sign-in page: check the base address and the token") from None


def safe_get_bytes(
    url: str,
    headers: dict[str, str],
    *,
    allowed_origin_url: str | None = None,
    timeout: int = 30,
    max_bytes: int = MAX_UNIT_IMAGE_BYTES,
) -> bytes:
    req_headers = filter_headers_for_url(headers, url, allowed_origin_url)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    data = _read(req, timeout, max_bytes)
    if len(data) > max_bytes:
        raise ValueError(f"remote download exceeds max_bytes limit ({max_bytes})")
    return data


JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)
