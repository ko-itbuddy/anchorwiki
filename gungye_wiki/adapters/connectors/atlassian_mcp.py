"""Asks the MCP server of Atlassian for single tickets and pages. A tool that is not in `TOOLS` gets no request.

Transport: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
Tools: https://support.atlassian.com/atlassian-ai-gateway/docs/supported-tools/
"""

from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from threading import Timer
from time import monotonic
from typing import Any

from gungye_wiki import __version__
from gungye_wiki.adapters.connectors._http import NotSetUp, ServiceRefused
from gungye_wiki.adapters.connectors.atlassian_sign_in import _OPENER, TOKEN_WAY, Places, _NoRedirect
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
_MAX_TOOL_PAGES = 32
_MAX_TOOL_ITEMS = 2_000
_MAX_TOOL_LIST_BYTES = 32_000_000
_TOOL_LIST_SECONDS = 60
_CUT = "the answer was cut off: try again"


class _ToolListBudget:
    def __init__(self) -> None:
        self.deadline = monotonic() + _TOOL_LIST_SECONDS
        self.bytes_left = _MAX_TOOL_LIST_BYTES

    def timeout(self) -> float:
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise ServiceRefused(0, "the Atlassian tool list reached its overall deadline")
        return min(_TIMEOUT, remaining)

    def consume(self, size: int) -> None:
        self.timeout()
        self.bytes_left -= size
        if self.bytes_left < 0:
            raise _tool_list_limit(f"{_MAX_TOOL_LIST_BYTES} response bytes")


    @contextmanager
    def open(self, request: urllib.request.Request, *, timeout: float) -> Iterator[Any]:
        with ExitStack() as cleanup:
            handler = _DeadlineHandler(self, cleanup)
            with urllib.request.build_opener(handler, _NoRedirect()).open(request, timeout=timeout) as answer:
                yield answer


class _DeadlineHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    def __init__(self, budget: _ToolListBudget, cleanup: ExitStack) -> None:
        super().__init__()
        self.budget = budget
        self.cleanup = cleanup

    def http_open(self, request: urllib.request.Request) -> Any:
        return self.do_open(self._connection(http.client.HTTPConnection), request)

    def https_open(self, request: urllib.request.Request) -> Any:
        return self.do_open(self._connection(http.client.HTTPSConnection), request)

    def _connection(self, kind: type[http.client.HTTPConnection]) -> Callable[..., http.client.HTTPConnection]:
        def connection(host: str, **options: Any) -> http.client.HTTPConnection:
            client = kind(host, **options)
            # The stdlib connection factory is set on the instance and omitted from typeshed.
            client._create_connection = self._connect  # type: ignore[attr-defined]
            return client

        return connection

    def _connect(self, address: tuple[str, int], timeout: float, source: tuple[str, int] | None) -> socket.socket:
        connected = socket.create_connection(address, min(timeout, self.budget.timeout()), source)
        self.cleanup.callback(connected.close)
        # TLS takes ownership of the original socket. A duplicate can still interrupt a slow header or body.
        watchdog = self.cleanup.enter_context(connected.dup())
        alarm = Timer(self.budget.timeout(), self._interrupt, args=(watchdog,))
        alarm.daemon = True
        alarm.start()
        self.cleanup.callback(alarm.cancel)
        return connected

    @staticmethod
    def _interrupt(connection: socket.socket) -> None:
        with suppress(OSError):
            connection.shutdown(socket.SHUT_RDWR)


def _tool_list_limit(limit: str) -> ServiceRefused:
    return ServiceRefused(0, f"the Atlassian tool list reached its limit of {limit}")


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
        budget = _ToolListBudget()
        self._begin(budget)
        found: list[dict[str, Any]] = []
        item_count = 0
        after, seen = "", set()
        for _ in range(_MAX_TOOL_PAGES):
            answer = self._request("tools/list", {"cursor": after} if after else {}, budget)
            page = answer.get("tools") or []
            if not isinstance(page, list):
                raise ServiceRefused(0, "the Atlassian tool page does not contain a list")
            item_count += len(page)
            if item_count > _MAX_TOOL_ITEMS:
                raise _tool_list_limit(f"{_MAX_TOOL_ITEMS} items")
            found.extend(tool for tool in page if isinstance(tool, dict))
            after = str(answer.get("nextCursor") or "")
            if not after:
                return found
            if item_count == _MAX_TOOL_ITEMS:
                raise _tool_list_limit(f"{_MAX_TOOL_ITEMS} items")
            if not budget.bytes_left:
                raise _tool_list_limit(f"{_MAX_TOOL_LIST_BYTES} response bytes")
            if after in seen:
                raise ServiceRefused(0, "the list of the tools goes round in a circle")
            seen.add(after)
        raise _tool_list_limit(f"{_MAX_TOOL_PAGES} pages")

    def _begin(self, budget: _ToolListBudget | None = None) -> None:
        if self._protocol:
            return
        about = {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "Gungye Wiki", "version": __version__}}
        agreed = str(self._request("initialize", about, budget).get("protocolVersion") or "")
        if not is_date(agreed):
            raise ServiceRefused(0, "the server speaks another protocol")
        self._protocol = agreed
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"}, budget=budget)

    def _request(self, method: str, params: dict[str, Any], budget: _ToolListBudget | None = None) -> dict[str, Any]:
        self._number += 1
        answer = self._send({"jsonrpc": "2.0", "id": self._number, "method": method, "params": params}, self._number, budget)
        if "error" in answer or not isinstance(answer.get("result"), dict):
            fault = answer.get("error")
            code = fault.get("code") if isinstance(fault, dict) else None
            if code in (401, 403):
                raise self._refused(code)
            raise ServiceRefused(0, f"the server refused {method} ({code if isinstance(code, int) else 'no number'})")
        return answer["result"]

    def _send(
        self, message: dict[str, Any], number: int | None = None, budget: _ToolListBudget | None = None,
    ) -> dict[str, Any]:
        if budget:
            budget.timeout()
        self._token = self._token or self._access("")
        try:
            return self._post(message, number, budget)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code != 401:
                raise self._refused(exc.code) from None
        if budget:
            budget.timeout()
        self._token = self._access(self._token)
        try:
            return self._post(message, number, budget)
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

    def _post(
        self, message: dict[str, Any], number: int | None, budget: _ToolListBudget | None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "Gungye Wiki"}
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        if self._protocol:
            headers["MCP-Protocol-Version"] = self._protocol
        try:
            request = urllib.request.Request(self._url, data=json.dumps(message).encode(), headers=headers)
            if budget and not budget.bytes_left:
                raise _tool_list_limit(f"{_MAX_TOOL_LIST_BYTES} response bytes")
            opening = budget.open(request, timeout=budget.timeout()) if budget else _OPENER.open(request, timeout=_TIMEOUT)
            with opening as answer:
                if budget:
                    budget.timeout()
                self._session = answer.headers.get("Mcp-Session-Id") or self._session
                if number is None:
                    return {}
                if answer.headers.get_content_type() == "text/event-stream":
                    found = self._from_stream(answer, number, budget)
                else:
                    found = json.loads(self._all_of(answer, budget))
                if budget:
                    budget.timeout()
        except urllib.error.HTTPError:
            raise
        except ServiceRefused:
            raise
        except (ValueError, http.client.HTTPException):
            if budget:
                budget.timeout()
            raise ServiceRefused(0, _CUT) from None
        except OSError as exc:
            if budget:
                budget.timeout()
            raise ServiceRefused(0, f"Atlassian could not be reached ({type(exc).__name__}): try again") from None
        if not isinstance(found, dict) or found.get("id") != number:
            raise ServiceRefused(0, _CUT)
        return found

    @staticmethod
    def _all_of(answer: Any, budget: _ToolListBudget | None = None) -> bytes:
        if budget:
            raw = bytearray()
            while True:
                budget.timeout()
                chunk = answer.read1(min(65_536, _MOST - len(raw) + 1, budget.bytes_left + 1))
                budget.consume(len(chunk))
                if not chunk or len(raw) + len(chunk) > _MOST:
                    break
                raw.extend(chunk)
            if not chunk:
                return bytes(raw)
        else:
            raw = answer.read(_MOST + 1)
            if len(raw) <= _MOST:
                return raw
        raise ServiceRefused(0, f"the answer is larger than {_MOST} bytes")

    @staticmethod
    def _from_stream(
        answer: Any, number: int, budget: _ToolListBudget | None = None,
    ) -> dict[str, Any]:
        """The matching message can arrive before the server closes the stream."""
        size, data = 0, []
        while True:
            if budget:
                budget.timeout()
            limit = min(_MOST - size, budget.bytes_left) if budget else _MOST - size
            line = answer.readline(limit + 1)
            if not line:
                break
            if budget:
                budget.consume(len(line))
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
