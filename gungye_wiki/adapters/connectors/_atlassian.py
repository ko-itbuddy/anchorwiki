"""What the Jira and the Confluence connector share: the address and the token from the environment, the image cache."""

from __future__ import annotations

import base64
import os
import urllib.parse
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.cache.image_cache import DesignImageCache
from gungye_wiki.adapters.connectors._cloud import CloudDoor
from gungye_wiki.adapters.connectors._http import BytesGetter, JsonGetter, NotSetUp, default_get_bytes, default_get_json, same_origin
from gungye_wiki.adapters.connectors.atlassian_mcp import AtlassianMcp
from gungye_wiki.adapters.connectors.atlassian_sign_in import TOKEN_WAY
from gungye_wiki.domain.tool_output import tool_payload
from gungye_wiki.ports.protocols import BinaryAssetCachePort


class AtlassianConnector:
    kind: str  # `kind` in capitals begins the names of its variables
    holds: str  # what it syncs, as a message names it

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        email: str | None = None,
        http_get_json: JsonGetter | None = None,
        http_get_bytes: BytesGetter | None = None,
        image_cache: BinaryAssetCachePort | None = None,
        mcp: AtlassianMcp | None = None,
        cloud_id: str = "",
    ) -> None:
        self._base_url = base_url
        self._token = token
        self._email = email
        self._get_json = http_get_json or default_get_json
        self._get_bytes = http_get_bytes or default_get_bytes
        self._door = CloudDoor(self.kind, self._get_json, self._get_bytes)
        self._cache: BinaryAssetCachePort | None = image_cache
        self._mcp = None if (token if token is not None else os.environ.get(f"{self.kind.upper()}_TOKEN")) else mcp
        self._cloud_id = cloud_id
        self._sites: list[Any] | None = None
        if self._mcp is not None:
            self.reader = f"{self.reader}-mcp"
        self.left_out: tuple[str, ...] = ()
        self.answer: dict[str, Any] = {}

    reader: str

    def _mcp_call(self, target: dict[str, Any], tool: str, **arguments: Any) -> dict[str, Any]:
        assert self._mcp is not None
        return tool_payload(self._mcp.call(tool, {"cloudId": self._site_id(target), **arguments}), complete=False)

    def _site_id(self, target: dict[str, Any]) -> str:
        if self._cloud_id:
            return self._cloud_id
        assert self._mcp is not None
        if self._sites is None:
            raw = tool_payload(self._mcp.call("getAccessibleAtlassianResources", {}), allow_list=True)
            sites = raw.get("resources", raw.get("results"))
            if not isinstance(sites, list):
                raise ValueError("Atlassian did not return an accessible site list")
            self._sites = sites
        url = str(target.get("origin_url") or self._base_url or os.environ.get(f"{self.kind.upper()}_BASE_URL") or "")
        ids = {
            str(site.get("id") or site.get("cloudId"))
            for site in self._sites if isinstance(site, dict) and (site.get("id") or site.get("cloudId"))
            and url and same_origin(str(site.get("url") or ""), url)
        }
        if len(ids) != 1:
            raise NotSetUp(f"no single signed-in Atlassian site matches the address. Supply a full site URL. {TOKEN_WAY}")
        return ids.pop()

    def _mcp_base(self, target: dict[str, Any]) -> str:
        url = str(target.get("origin_url") or self._base_url or os.environ.get(f"{self.kind.upper()}_BASE_URL") or "")
        place = urllib.parse.urlsplit(url)
        if not place.hostname or place.scheme not in ("http", "https"):
            raise NotSetUp(f"the Atlassian reader needs the full site URL or its base URL. {TOKEN_WAY}")
        return f"{place.scheme}://{place.netloc}" + ("/wiki" if self.kind == "confluence" else "")

    def _resolve_base_url(self) -> str:
        name = self.kind.upper()
        raw = self._base_url if self._base_url is not None else os.environ.get(f"{name}_BASE_URL", "")
        if not raw and self._get_json is default_get_json:
            raise NotSetUp(
                f"{name}_BASE_URL environment variable is not set; export {name}_BASE_URL "
                f"and {name}_TOKEN in a terminal window of your own before syncing {self.holds}."
            )
        return raw.rstrip("/")

    def keep_images_in(self, folder: Path) -> None:
        self._cache = DesignImageCache(folder)

    def _headers(self) -> dict[str, str]:
        name = self.kind.upper()
        tok = self._token if self._token is not None else os.environ.get(f"{name}_TOKEN", "")
        email = self._email if self._email is not None else os.environ.get(f"{name}_EMAIL", "")
        if not tok and self._get_json is default_get_json:
            raise NotSetUp(
                f"{name}_TOKEN environment variable is not set; export {name}_TOKEN "
                f"(and {name}_EMAIL for Cloud Basic auth) in a terminal window of your own."
            )
        if not tok:
            return {}
        if email:
            b64 = base64.b64encode(f"{email}:{tok}".encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {b64}"}
        return {"Authorization": f"Bearer {tok}"}
