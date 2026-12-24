"""What the Jira and the Confluence connector share: the address and the token from the environment, the image cache."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._cloud import CloudDoor
from kagkit.adapters.connectors._http import BytesGetter, JsonGetter, NotSetUp, default_get_bytes, default_get_json
from kagkit.ports.protocols import BinaryAssetCachePort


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
    ) -> None:
        self._base_url = base_url
        self._token = token
        self._email = email
        self._get_json = http_get_json or default_get_json
        self._get_bytes = http_get_bytes or default_get_bytes
        self._door = CloudDoor(self.kind, self._get_json, self._get_bytes)
        self._cache: BinaryAssetCachePort | None = image_cache
        self.left_out: tuple[str, ...] = ()
        self.answer: dict[str, Any] = {}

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
