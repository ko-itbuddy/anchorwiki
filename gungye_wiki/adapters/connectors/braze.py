"""Read Braze campaign and Canvas definitions using export endpoints."""

from __future__ import annotations

import urllib.parse

from gungye_wiki.adapters.connectors._http import NotSetUp
from gungye_wiki.adapters.connectors.amplitude import MarketingConnector


class BrazeConnector(MarketingConnector):
    kind = "braze"
    resources = ("campaign", "canvas")
    default_base = ""
    token_variable = "BRAZE_API_KEY"

    def _address(self, resource: str, identifier: str) -> str:
        if not self._base:
            raise NotSetUp("set BRAZE_BASE_URL to the workspace REST endpoint")
        if resource not in self.resources:
            raise ValueError("Braze reads campaign and Canvas details only")
        segment = "campaigns" if resource == "campaign" else "canvas"
        query = urllib.parse.urlencode({f"{resource}_id": identifier})
        return f"{self._base}/{segment}/details?{query}"
