"""Shared HTTP helpers for external connectors (bounded reads + cross-origin auth stripping)."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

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
    with _OPENER.open(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"remote JSON payload exceeds max_bytes limit ({max_bytes})")
    return json.loads(data.decode("utf-8"))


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
    with _OPENER.open(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"remote download exceeds max_bytes limit ({max_bytes})")
    return data
