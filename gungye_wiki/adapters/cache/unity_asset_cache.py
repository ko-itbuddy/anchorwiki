"""Private, compressed Unity projections with the shared asset cache size limits."""

from pathlib import Path

from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache
from gungye_wiki.domain.cache_policy import has_secret_content


class UnityAssetCache(RobloxAssetCache):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.folder = self.root / "unity-assets"

    def put(self, key: tuple[str, str, str, str], value: str) -> None:
        if not has_secret_content(value, key[1]):
            super().put(key, value)
