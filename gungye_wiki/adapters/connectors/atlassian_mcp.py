"""Asks the MCP server of Atlassian for single tickets and pages. A tool that is not in `TOOLS` gets no request.

Transport: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
Tools: https://support.atlassian.com/atlassian-ai-gateway/docs/supported-tools/
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from gungye_wiki import __version__
from gungye_wiki.adapters.connectors._http import NotSetUp, ServiceRefused
from gungye_wiki.adapters.connectors.atlassian_sign_in import _OPENER, TOKEN_WAY, Places
from gungye_wiki.domain.signs import is_date, is_word

# Reads of one ticket, page or space. They cost nothing; search and the tools that Atlassian calls Enriched cost Rovo credits:
# https://support.atlassian.com/rovo/docs/rovo-usage-limits/
# `executeRead` is a door to every other tool, so it is not here either.
TOOLS = frozenset({
    "getAccessibleAtlassianResources",
    "getJiraIssue", "listJiraIssueComments", "downloadJiraIssueAttachment",
    "getConfluenceContent", "getConfluenceContentLabels", "getConfluenceSpace", "listConfluenceContent", "listConfluenceComments",
    "listConfluenceAttachments", "downloadConfluenceAttachment", "listConfluenceContentVersions",
})
PROTOCOL = "2025-11-25"
_TIMEOUT = 60
_MOST = 20_000_000  # bytes of one answer
_CUT = "the answer was cut off: try again"


class AtlassianMcp:
    def __init__(self, access: Callable[[str], str], *, places: Places = Places()) -> None:
        self._access = access  # gives a token; it takes the one that was refused, or ""
        self._url = f"{places.server}?tools=all"  # each tool under its own name
        self._token = ""
        self._session = ""
        self._protocol = ""
        self._number = 0

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool not in TOOLS:
            raise ValueError(f"Gungye Wiki does not use the tool {tool!r}, so nothing was sent")
        self._begin()
        answer = self._request("tools/call", {"name": tool, "arguments": arguments})
        if answer.get("isError"):
            raise ServiceRefused(0, f"{tool} was refused: the ticket or page is not there, or this account may not read it. {TOKEN_WAY}")
        return answer

    def tools(self) -> list[dict[str, Any]]:
        self._begin()
        found: list[dict[str, Any]] = []
        after, seen = "", set()
        while True:
            answer = self._request("tools/list", {"cursor": after} if after else {})
            found += [tool for tool in answer.get("tools") or [] if isinstance(tool, dict)]
            after = str(answer.get("nextCursor") or "")
            if not after:
                return found
            if after in seen:
                raise ServiceRefused(0, "the list of the tools goes round in a circle")
            seen.add(after)

    def _begin(self) -> None:
        if self._protocol:
            return
        about = {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "Gungye Wiki", "version": __version__}}
        agreed = str(self._request("initialize", about).get("protocolVersion") or "")
        if not is_date(agreed):
            raise ServiceRefused(0, "the server speaks another protocol")
        self._protocol = agreed
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._number += 1
        answer = self._send({"jsonrpc": "2.0", "id": self._number, "method": method, "params": params}, self._number)
        if "error" in answer or not isinstance(answer.get("result"), dict):
            fault = answer.get("error")
            code = fault.get("code") if isinstance(fault, dict) else None
            if code in (401, 403):
                raise self._refused(code)
            raise ServiceRefused(0, f"the server refused {method} ({code if isinstance(code, int) else 'no number'})")
        return answer["result"]

    def _send(self, message: dict[str, Any], number: int | None = None) -> dict[str, Any]:
        self._token = self._token or self._access("")
        try:
            return self._post(message, number)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code != 401:
                raise self._refused(exc.code) from None
        self._token = self._access(self._token)
        try:
            return self._post(message, number)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise self._refused(exc.code) from None

    @staticmethod
    def _refused(code: int) -> Exception:
        if code in (401, 403):
            return NotSetUp(f"Atlassian answered {code}: this account may not do it, or an administrator of the site blocks the sign-in of programs. {TOKEN_WAY}")
        if code == 429:
            return ServiceRefused(code, "Atlassian answered 429, too many requests: try again later")
        return ServiceRefused(code, f"Atlassian answered {code}: try again later")

    def _post(self, message: dict[str, Any], number: int | None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "Gungye Wiki"}
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        if self._protocol:
            headers["MCP-Protocol-Version"] = self._protocol
        try:
            with _OPENER.open(urllib.request.Request(self._url, data=json.dumps(message).encode(), headers=headers), timeout=_TIMEOUT) as answer:
                self._session = answer.headers.get("Mcp-Session-Id") or self._session
                if number is None:
                    return {}
                if answer.headers.get_content_type() == "text/event-stream":
                    return self._from_stream(answer, number)
                found = json.loads(self._all_of(answer))
        except urllib.error.HTTPError:
            raise
        except ServiceRefused:
            raise
        except (ValueError, http.client.HTTPException):
            raise ServiceRefused(0, _CUT) from None
        except OSError as exc:
            raise ServiceRefused(0, f"Atlassian could not be reached ({type(exc).__name__}): try again") from None
        if not isinstance(found, dict) or found.get("id") != number:
            raise ServiceRefused(0, _CUT)
        return found

    @staticmethod
    def _all_of(answer: Any) -> bytes:
        raw = answer.read(_MOST + 1)
        if len(raw) > _MOST:
            raise ServiceRefused(0, f"the answer is larger than {_MOST} bytes")
        return raw

    @staticmethod
    def _from_stream(answer: Any, number: int) -> dict[str, Any]:
        """The message that answers this request; the server may send others before it, and leave the stream open after it."""
        size, data = 0, []
        while line := answer.readline(_MOST + 1):
            size += len(line)
            if size > _MOST:
                raise ServiceRefused(0, f"the answer is larger than {_MOST} bytes")
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            if text.startswith("data:"):
                data.append(text[5:].removeprefix(" "))
            elif not text and data:
                found = json.loads("\n".join(data))
                data = []
                if isinstance(found, dict) and found.get("id") == number and "method" not in found:
                    return found
        raise ServiceRefused(0, _CUT)


def shape_of(tool: dict[str, Any]) -> list[str]:
    """The parameters of a tool: names, types and fixed choices. Free text of the server is left out."""

    def plain(value: Any) -> str:
        return value if isinstance(value, str) and len(value) <= 60 and is_word(value, "_.:/-") else "?"

    schema = tool.get("inputSchema")
    given = schema.get("properties") if isinstance(schema, dict) else None
    needed = schema.get("required") if isinstance(schema, dict) else None
    lines = []
    for name, about in given.items() if isinstance(given, dict) else ():
        about = about if isinstance(about, dict) else {}
        kinds = about.get("type")
        kind = "|".join(plain(one) for one in kinds) if isinstance(kinds, list) else plain(kinds or "any")
        choices = about.get("enum")
        if isinstance(choices, list):
            kind += "=" + "|".join(plain(one) for one in choices[:20])
        lines.append(f"{plain(name)}{'' if name in (needed or ()) else '?'}: {kind}")
    return lines
