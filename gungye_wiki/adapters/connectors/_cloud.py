"""Where a token of Atlassian Cloud is accepted.

A token without scopes is accepted at the address of the site, one with scopes only at api.atlassian.com:
https://support.atlassian.com/confluence/kb/scoped-api-tokens-in-confluence-cloud/
The number of a site is told without a sign-in:
https://support.atlassian.com/jira/kb/retrieve-my-atlassian-sites-cloud-id/
"""

from __future__ import annotations

import urllib.parse
from typing import Any, Callable

from gungye_wiki.adapters.connectors._http import ServiceRefused, filter_headers_for_url, same_origin
from gungye_wiki.domain.signs import is_word

GATEWAY = "https://api.atlassian.com"
SCOPES = {
    "jira": "read:jira-work",
    "confluence": "read:page:confluence, read:space:confluence, read:attachment:confluence and read:comment:confluence",
}
_REFUSED = frozenset({401, 403, 404})  # 404 too: a site can answer so to somebody it does not know


def is_cloud(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and (parts.hostname or "").endswith(".atlassian.net")


class CloudDoor:
    """Sends requests for a site to where its token is accepted, which the first answer tells. Other sites pass unchanged."""

    def __init__(
        self,
        app: str,
        get_json: Callable[[str, dict[str, str]], dict[str, Any]],
        get_bytes: Callable[[str, dict[str, str]], bytes],
    ) -> None:
        self._app = app
        self._get_json = get_json
        self._get_bytes = get_bytes
        self._place: dict[str, str] = {}  # the site, and where its requests go

    def json(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        site = "/".join(url.split("/", 3)[:3])
        if not is_cloud(url) or not headers:
            return self._get_json(url, headers)
        path = url[len(site):]
        if place := self._place.get(site):
            try:
                return self._get_json(place + path, headers)
            except ServiceRefused as exc:
                raise (exc if place == site else self._with_scopes(exc)) from None
        try:
            answer = self._get_json(url, headers)
        except ServiceRefused as exc:
            if exc.code not in _REFUSED:
                raise
            return self._ask_gateway(site, path, headers, exc)
        self._place[site] = site
        return answer

    def bytes(self, url: str, headers: dict[str, str], base: str) -> bytes:
        """A file of the site. Its token goes to the place that accepted it, and nowhere else."""
        site = "/".join(base.split("/", 3)[:3])
        place = self._place.get(site, site)
        if same_origin(url, site):
            url = place + url[len(site):]
        inside = same_origin(url, site) or (place != site and url.startswith(f"{place}/"))
        return self._get_bytes(url, headers if inside else filter_headers_for_url(headers, url, site))

    def _ask_gateway(self, site: str, path: str, headers: dict[str, str], refused: ServiceRefused) -> dict[str, Any]:
        """For a request that the site refused."""
        try:
            told = self._get_json(f"{site}/_edge/tenant_info", {})
        except (OSError, ValueError):
            raise refused from None
        number = str(told.get("cloudId") or "") if isinstance(told, dict) else ""
        if not (8 <= len(number) <= 64 and number.isascii() and is_word(number, "-")):
            raise refused
        place = f"{GATEWAY}/ex/{self._app}/{number}"
        try:
            answer = self._get_json(place + path, headers)
        except ServiceRefused as exc:
            if exc.code == 404:  # it knows the token, or it would have answered 401
                self._place[site] = place
                raise self._with_scopes(exc) from None
            text = f"{refused}. {urllib.parse.urlsplit(GATEWAY).netloc}, where a token with scopes is accepted, answered {exc.code}"
            raise self._with_scopes(ServiceRefused(refused.code, text)) from None
        self._place[site] = place
        return answer

    def _with_scopes(self, exc: ServiceRefused) -> ServiceRefused:
        return ServiceRefused(exc.code, f"{exc}. A token with scopes needs {SCOPES[self._app]}") if exc.code in _REFUSED else exc
