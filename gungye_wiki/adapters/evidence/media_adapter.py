"""Offline metadata for media links."""

from __future__ import annotations

from datetime import date
from urllib.parse import SplitResult, parse_qsl, urlsplit

from gungye_wiki.domain.model import Anchor, CachePolicy, Drift, DriftStatus, Locator, Source
from gungye_wiki.domain.ops_facts import CONNECTION_SECRET_MESSAGE, find_connection_secret

_YOUTUBE = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"})


def _split(url: str) -> SplitResult:
    if find_connection_secret(url):
        raise ValueError(CONNECTION_SECRET_MESSAGE)
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or any(ch.isspace() for ch in url) or "\\" in url:
        raise ValueError("http 또는 https 미디어 URL이 필요합니다.")
    return parts


def _seconds(timestamp: str) -> int:
    fields = timestamp.removeprefix("#").removeprefix("t=").removesuffix("s").split(":")
    if len(fields) > 3 or any(not (v.isascii() and v.isdecimal() and len(v) <= 9) for v in fields):
        raise ValueError("시각은 12:30, 1:02:03 또는 t=750 형식으로 입력하세요.")
    numbers = [int(v) for v in fields]
    if any(v >= 60 for v in numbers[1:]):
        raise ValueError("시각의 분과 초는 60보다 작아야 합니다.")
    total = 0
    for number in numbers:
        total = total * 60 + number
    if total > 999_999_999:
        raise ValueError("미디어 시각이 너무 깁니다.")
    return total


def _media_location(url: str, timestamp: str = "") -> Locator:
    parts = _split(url)
    if parts.hostname not in _YOUTUBE:
        if timestamp:
            raise ValueError("시각은 YouTube URL에 붙일 수 있습니다.")
        return Locator("media", {"url": url})
    query = [field for field in parts.query.split("&") if field and not field.startswith("t=")]
    linked = next((v for k, v in parse_qsl(parts.query) if k == "t"), "")
    fragment = parts.fragment
    if fragment.startswith("t="):
        linked = linked or fragment
        fragment = ""
    at = timestamp or linked
    base = parts._replace(query="&".join(query), fragment=fragment).geturl()
    return Locator("media", {"url": base, **({"timestamp": str(_seconds(at))} if at else {})})


class MediaUrlEvidenceAdapter:
    kind = "media"
    reads_folder = False

    def parse(self, text: str) -> Locator:
        fields = text.split(maxsplit=1)
        if not fields:
            raise ValueError("미디어 URL이 필요합니다.")
        return _media_location(fields[0], fields[1].strip() if len(fields) == 2 else "")

    def format(self, loc: Locator, gye: Anchor) -> str:
        normalized = self.normalize(loc)
        url = str(normalized.data["url"])
        if (timestamp := normalized.data.get("timestamp")) is None:
            return url
        parts = _split(url)
        query = f"{parts.query}&" if parts.query else ""
        return parts._replace(query=f"{query}t={timestamp}s").geturl()

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        data = dict(self.normalize(loc).data)
        for field in ("title", "viewed_on"):
            if value := str(src.settings.get(field) or "").strip():
                if find_connection_secret(value):
                    raise ValueError(CONNECTION_SECRET_MESSAGE)
                data[field] = date.fromisoformat(value).isoformat() if field == "viewed_on" else value
        return Anchor(self.kind, data)

    def normalize(self, loc: Locator) -> Locator:
        return _media_location(str(loc.data["url"]), str(loc.data.get("timestamp") or ""))

    def read(self, src: Source, loc: Locator, gye: Anchor) -> str:
        url, title = self.format(loc, gye), str(gye.data.get("title") or "").strip()
        return f"{title}\n{url}" if title else url

    def read_full(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str]:
        text = self.read(src, loc, gye)
        return text, text

    def is_current(self, src: Source, loc: Locator, gye: Anchor) -> Drift:
        return Drift(DriftStatus.UNCHECKED, "바뀌었는지 확인하지 못함")

    def is_servable(self, src: Source, gye: Anchor, as_of: date | None = None) -> bool:
        return True

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        return CachePolicy(False, reason="미디어 URL과 메타데이터만 기록합니다.")

    def state(self, src: Source) -> str | None:
        return None


def media_evidence_adapter() -> MediaUrlEvidenceAdapter:
    return MediaUrlEvidenceAdapter()
