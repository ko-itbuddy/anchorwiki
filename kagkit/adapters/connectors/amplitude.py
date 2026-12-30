"""Read marketing metadata through GET endpoints and write local units."""

from __future__ import annotations

import hashlib
import os
import urllib.parse
from pathlib import Path
from typing import Any

from kagkit.adapters.connectors._http import JsonGetter, NotSetUp, default_get_json
from kagkit.adapters.connectors._unit import refuse, written
from kagkit.domain.design_unit import MAX_UNIT_DIMENSION_PX, DesignUnitSpec, sanitize_unit_slug
from kagkit.domain.marketing_md import MarketingDocument, marketing_document, marketing_url
from kagkit.domain.tool_output import object_of


class MarketingConnector:
    kind: str
    reader = "1"
    resources: tuple[str, ...]
    default_base: str
    token_variable: str

    def __init__(self, *, base_url: str | None = None, token: str | None = None, http_get_json: JsonGetter | None = None) -> None:
        self._base = (base_url or os.environ.get(f"{self.kind.upper()}_BASE_URL", "") or self.default_base).rstrip("/")
        self._token = token
        self._get = http_get_json or default_get_json
        self.answer: dict[str, Any] = {}
        self.left_out: tuple[str, ...] = ()

    def parse_target(self, target: str) -> dict[str, Any]:
        value = target.strip()
        origin = marketing_url(value) if "://" in value else ""
        path = urllib.parse.urlsplit(origin).path if origin else value
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(origin).query))
        for resource in self.resources:
            if identifier := query.get(f"{resource}_id"):
                return {"resource": resource, "id": identifier, "origin_url": origin}
        parts = path.strip("/").split("/")
        for index in range(len(parts) - 2, -1, -1):
            name = parts[index]
            resource = name if name in self.resources else name.removesuffix("s")
            if resource in self.resources:
                identifier = urllib.parse.unquote("/".join(parts[index + 1:]))
                if identifier.strip() and identifier.isprintable():
                    return {"resource": resource, "id": identifier, "origin_url": origin}
        raise ValueError(f"{self.kind} target needs a URL or a resource/id of type {', '.join(self.resources)}")

    def _address(self, resource: str, identifier: str) -> str:
        raise NotImplementedError

    def _fetch(self, resource: str, address: str, headers: dict[str, str]) -> dict[str, Any]:
        return self._get(address, headers)

    def _retrieve(self, target: dict[str, Any]) -> tuple[MarketingDocument, str, str]:
        resource, identifier = str(target["resource"]), str(target["id"])
        address = self._address(resource, identifier)
        token = self._token if self._token is not None else os.environ.get(self.token_variable, "")
        if not token:
            raise NotSetUp(f"set {self.token_variable} to an API credential with read access")
        answer = self._fetch(resource, address, {"Authorization": f"Bearer {token}", "Accept": "application/json"})
        doc = marketing_document(self.kind, answer)
        origin = marketing_url(doc.origin_url or str(target.get("origin_url") or "") or address.removesuffix("?include_definition=true"))
        revision = " ".join(doc.revision.split()) or hashlib.sha256(f"{doc.title}\n{origin}\n{doc.body}\n{doc.keywords}".encode()).hexdigest()
        self.answer = {"title": doc.title, "body": doc.body}
        return doc, origin, revision

    def current_revision(self, target: dict[str, Any]) -> str:
        return self._retrieve(target)[2]

    def list_units(self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX) -> list[dict[str, Any]]:
        doc, url, revision = self._retrieve(target)
        return [{"title": doc.title, "origin_url": url, "version": revision, "unit_kind": "page"}]

    def keep_images_in(self, folder: Path) -> None:
        """Marketing documentation has no downloaded images."""

    def sync_unit(
        self, target: dict[str, Any], *, source_name: str, source_dir: str, unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        doc, url, revision = self._retrieve(target)
        uid = unit_id.strip() or sanitize_unit_slug(f"{self.kind}-{target['resource']}-{target['id']}")
        refuse(source_name, uid, f"{doc.title}\n{doc.body}\n{url}\n{revision}\n{doc.keywords}")
        return written(self, source_dir, uid=uid, title=" ".join(doc.title.split()), origin_url=url, raw_body=doc.body,
                       unit_kind="page", version=" ".join(revision.split()), keywords=doc.keywords, facts={}, left_out=())


class AmplitudeConnector(MarketingConnector):
    """Use a Developer API token for a project's event definitions and saved charts."""

    kind = "amplitude"
    resources = ("event", "chart")
    default_base = "https://developer-api.amplitude.com"
    token_variable = "AMPLITUDE_API_TOKEN"

    def __init__(
        self, *, project_id: str | None = None, base_url: str | None = None,
        token: str | None = None, http_get_json: JsonGetter | None = None,
    ) -> None:
        super().__init__(base_url=base_url, token=token, http_get_json=http_get_json)
        self._project_id = project_id if project_id is not None else os.environ.get("AMPLITUDE_PROJECT_ID", "")

    def _address(self, resource: str, identifier: str) -> str:
        if not self._project_id.isascii() or not self._project_id.isdecimal():
            raise NotSetUp("set AMPLITUDE_PROJECT_ID to the numeric Amplitude project ID")
        if resource not in self.resources:
            raise ValueError("Amplitude reads event and chart metadata only")
        if not identifier.strip() or identifier in (".", ".."):
            raise ValueError("Amplitude needs an event name or chart ID")
        suffix = "?include_definition=true" if resource == "chart" else ""
        return f"{self._base}/v1/projects/{self._project_id}/{resource}s/{urllib.parse.quote(identifier, safe='')}{suffix}"

    def _fetch(self, resource: str, address: str, headers: dict[str, str]) -> dict[str, Any]:
        answer = super()._fetch(resource, address, headers)
        if resource != "event":
            return answer
        properties: list[Any] = []
        seen: set[str] = set()
        cursor = ""
        while True:
            query = urllib.parse.urlencode({"cursor": cursor}) if cursor else ""
            part = self._get(f"{address}/event-properties" + (f"?{query}" if query else ""), headers)
            items = part.get("data")
            if not isinstance(items, list):
                raise ValueError("Amplitude did not return the event's properties")
            properties.extend(items)
            pagination = object_of(part.get("pagination"))
            cursor = str(pagination.get("next_cursor") or "")
            if not cursor and not pagination.get("has_more"):
                break
            if not cursor or cursor in seen:
                raise ValueError("Amplitude did not advance the event property cursor")
            seen.add(cursor)
        return {"data": {**object_of(answer.get("data")), "properties": properties}}
