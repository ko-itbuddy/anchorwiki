"""Confluence REST connector implementing `ConnectorPort` and `RevisionedDocPort`."""

from __future__ import annotations

import base64
import os
import re
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Iterator

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._cloud import CloudDoor, is_cloud
from kagkit.adapters.connectors._facts import LEFT_OUT, with_facts
from kagkit.adapters.connectors._http import NotSetUp, ServiceRefused, safe_get_bytes, safe_get_json, same_origin
from kagkit.adapters.vcs.inside import write_unit
from kagkit.domain.redaction import RefusedContent, refusal_for
from kagkit.domain.confluence_md import confluence_storage_to_markdown, parse_confluence_url
from kagkit.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    ensure_structured_unit_body,
    normalize_keywords,
    render_unit_markdown,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from kagkit.domain.model import Source
from kagkit.domain.source_date import moment_of
from kagkit.domain.unit_links import UnitLink, page_at
from kagkit.ports.protocols import BinaryAssetCachePort

_SPACE_IN_PATH = re.compile(r"/(?:spaces|display)/([^/?#]+)/")

JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def _default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def _default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)


def _parent(page: dict[str, Any]) -> UnitLink | None:
    """The page right above it. Cloud says its number, and that it is a page and no folder; Data Center all pages above, the nearest last."""
    if above := [one for one in page.get("ancestors") or [] if isinstance(one, dict)]:
        return page_at(str(above[-1].get("id") or ""), title=str(above[-1].get("title") or ""), parent=True)
    return page_at(str(page["parentId"]), parent=True) if page.get("parentId") and page.get("parentType") == "page" else None


def _space_of(page: dict[str, Any], origin_url: str) -> str:
    if key := str((page.get("space") or {}).get("key") or ""):
        return key
    addresses = (str((page.get("_links") or {}).get("webui") or ""), urllib.parse.urlsplit(origin_url).path)
    return next((urllib.parse.unquote(found[1]) for at in addresses if (found := _SPACE_IN_PATH.search(at))), "")


class ConfluenceConnector:
    kind = "confluence"
    reader = "3"  # raise it when the same answer is stored as another text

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
        self._get_json = http_get_json or _default_get_json
        self._get_bytes = http_get_bytes or _default_get_bytes
        self._door = CloudDoor("confluence", self._get_json, self._get_bytes)
        self._cache = image_cache
        self.left_out: tuple[str, ...] = ()
        self.answer: dict[str, Any] = {}

    def _resolve_base_url(self) -> str:
        raw = self._base_url if self._base_url is not None else os.environ.get("CONFLUENCE_BASE_URL", "")
        if not raw and self._get_json is _default_get_json:
            raise NotSetUp(
                "CONFLUENCE_BASE_URL environment variable is not set; export CONFLUENCE_BASE_URL "
                "and CONFLUENCE_TOKEN in a terminal window of your own before syncing Confluence pages."
            )
        base = raw.rstrip("/")
        return f"{base}/wiki" if is_cloud(base) and not urllib.parse.urlsplit(base).path else base

    def keep_images_in(self, folder: Path) -> None:
        self._cache = DesignImageCache(folder)

    def _headers(self) -> dict[str, str]:
        tok = self._token if self._token is not None else os.environ.get("CONFLUENCE_TOKEN", "")
        email = self._email if self._email is not None else os.environ.get("CONFLUENCE_EMAIL", "")
        if not tok and self._get_json is _default_get_json:
            raise NotSetUp(
                "CONFLUENCE_TOKEN environment variable is not set; export CONFLUENCE_TOKEN "
                "(and CONFLUENCE_EMAIL for Cloud Basic auth) in a terminal window of your own."
            )
        if not tok:
            return {}
        if email:
            b64 = base64.b64encode(f"{email}:{tok}".encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {b64}"}
        return {"Authorization": f"Bearer {tok}"}

    def parse_target(self, target: str) -> dict[str, Any]:
        info = parse_confluence_url(target)
        raw = target.strip()
        if raw.startswith(("http://", "https://")):
            info["origin_url"] = raw
        else:
            base = (self._base_url or os.environ.get("CONFLUENCE_BASE_URL", "")).rstrip("/")
            info["origin_url"] = f"{base}/pages/viewpage.action?pageId={info['page_id']}" if base else ""
        return info

    def _all_results(self, answer: dict[str, Any], base: str, headers: dict[str, str]) -> Iterator[dict[str, Any]]:
        """The results of an answer and of every further part it names. The token goes to the own service only."""
        seen: set[str] = set()
        while True:
            yield from (item for item in answer.get("results") or [] if isinstance(item, dict))
            further = str((answer.get("_links") or {}).get("next") or "")
            if not further:
                return
            place = urllib.parse.urlsplit(base)
            if further.startswith("/"):
                inside = not place.path or further.startswith(f"{place.path}/")
                further = f"{place.scheme}://{place.netloc}{further}" if inside else f"{base}{further}"
            if not same_origin(further, base) or further in seen:
                raise ValueError("the service names a next part of the list that cannot be followed, so the list is not complete")
            seen.add(further)
            answer = self._door.json(further, headers)

    def _page(self, page_id: str, base: str, headers: dict[str, str], expand: str) -> dict[str, Any]:
        """A page in the shape of /rest/api. Cloud is read with /api/v2, which Data Center does not have."""
        name = urllib.parse.quote(page_id)
        if not is_cloud(base):
            return self._door.json(f"{base}/rest/api/content/{name}?expand={expand}", headers)
        asked = "?body-format=storage&include-labels=true" if "body" in expand else ""
        place = f"{base}/api/v2/pages/{name}"
        try:
            page = self._door.json(place + asked, headers)
        except ServiceRefused as exc:
            if exc.code != 404:
                raise
            place = f"{base}/api/v2/blogposts/{name}"
            page = self._door.json(place + asked, headers)
        version = page.get("version") or {}
        page = {**page, "version": {**version, "when": version.get("createdAt")}, "metadata": {"labels": page.get("labels") or {}}}
        if "children" in expand:
            attached, below, beside = (
                self._door.json(f"{place}/{kind}?limit=250", headers) for kind in ("attachments", "footer-comments", "inline-comments")
            )
            further = next(filter(None, ((part.get("_links") or {}).get("next") for part in (below, beside))), None)
            comments = [*(below.get("results") or []), *(beside.get("results") or [])]
            page["children"] = {"attachment": attached, "comment": {"results": comments, "_links": {"next": further}}}
        return page

    def _page_revision(self, page_id: str) -> str | None:
        ver = (self._page(page_id, self._resolve_base_url(), self._headers(), "version").get("version") or {}).get("number")
        return str(ver) if ver is not None else None

    def _pages_of(self, space_key: str, base: str, headers: dict[str, str]) -> Iterator[dict[str, Any]]:
        if is_cloud(base):
            key = urllib.parse.quote(space_key)
            spaces = self._door.json(f"{base}/api/v2/spaces?keys={key}", headers).get("results") or []
            if not spaces:
                raise ValueError("there is no space with this key, or this account may not see it")
            first = f"{base}/api/v2/spaces/{spaces[0]['id']}/pages?limit=250&status=current"
        else:
            asked = urllib.parse.urlencode({"spaceKey": space_key, "type": "page", "limit": 200, "expand": "version"})
            first = f"{base}/rest/api/content?{asked}"
        return self._all_results(self._door.json(first, headers), base, headers)

    def current_revision(self, target: dict[str, Any] | Source, doc_id: str = "") -> str | None:
        if isinstance(target, Source):
            page_id = parse_confluence_url(doc_id)["page_id"]
        else:
            page_id = str(target["page_id"])
        if not page_id:
            return None
        return self._page_revision(page_id)

    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str:
        page_id = parse_confluence_url(doc_id)["page_id"]
        if not page_id:
            raise ValueError("Confluence page_id is required for fetch_doc")
        base = self._resolve_base_url()
        data = self._page(page_id, base, self._headers(), "body.storage,version")
        cur_ver = str((data.get("version") or {}).get("number") or "").lstrip("v")
        req_ver = str(revision or "").lstrip("v")
        if req_ver and cur_ver and cur_ver != req_ver:
            raise FileNotFoundError(
                f"Confluence revision mismatch for {page_id}: requested {revision}, current {cur_ver}"
            )
        title = str(data.get("title") or f"Page {page_id}")
        xhtml = str(((data.get("body") or {}).get("storage") or {}).get("value") or "")
        md, _ = confluence_storage_to_markdown(xhtml)
        return f"# {title}\n\n{md}\n"

    def list_units(self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX) -> list[dict[str, Any]]:
        base = self._resolve_base_url()
        space_key = str(target.get("space_key") or "")
        page_id = str(target.get("page_id") or "")
        if page_id or not space_key:
            rev = self._page_revision(page_id)
            origin_url = str(target.get("origin_url") or f"{base}/pages/viewpage.action?pageId={page_id}")
            return [{"page_id": page_id, "title": target.get("slug") or page_id, "origin_url": origin_url, "unit_kind": "page", "version": f"v{rev}" if rev else "v1"}]
        out: list[dict[str, Any]] = []
        for item in self._pages_of(space_key, base, self._headers()):
            pid = str(item.get("id") or "")
            ver = (item.get("version") or {}).get("number")
            webui = str((item.get("_links") or {}).get("webui") or "")
            origin_url = f"{base}{webui}" if webui.startswith("/") else f"{base}/pages/viewpage.action?pageId={pid}"
            out.append(
                {
                    "page_id": pid,
                    "title": str(item.get("title") or pid),
                    "origin_url": origin_url,
                    "unit_kind": "page",
                    "version": f"v{ver}" if ver is not None else "v1",
                }
            )
        return out

    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        page_id = str(target["page_id"])
        if not page_id:
            raise ValueError("Confluence page_id is required; run list_units on the space URL first")
        base = self._resolve_base_url()
        headers = self._headers()
        data = self._page(page_id, base, headers, "body.storage,version,space,ancestors,metadata.labels,children.attachment,children.comment")
        title = " ".join(str(data.get("title") or f"Page {page_id}").split())  # one line: what is below the title is the header
        ver_num = (data.get("version") or {}).get("number")
        version = f"v{ver_num}" if ver_num is not None else "v1"
        uid = unit_id.strip() or sanitize_unit_slug(str(target.get("slug") or f"confluence-{page_id}"))

        links = data.get("_links") or {}
        api_webui = str(links.get("webui") or "")
        api_base = base if is_cloud(base) else str(links.get("base") or base).rstrip("/")
        raw_origin = str(target.get("origin_url") or "")
        if not raw_origin:
            raw_origin = f"{api_base}{api_webui}" if api_webui.startswith("/") else f"{base}/pages/viewpage.action?pageId={page_id}"
        origin_url = resolve_and_validate_origin_url("confluence", raw_origin, page_id=page_id)

        xhtml = str(((data.get("body") or {}).get("storage") or {}).get("value") or "")
        away: list[str] = []
        links: list[UnitLink] = []
        place = urllib.parse.urlsplit(origin_url)
        raw_body, attached_names = confluence_storage_to_markdown(xhtml, away, links, f"{place.scheme}://{place.netloc}")
        if above := _parent(data):
            links.insert(0, above)
        named = "\n".join(filter(None, (part for link in links for part in (link.title, link.url))))
        refusal = refusal_for(source_name, uid, uid, f"{title}\n{raw_body}\n{named}")
        if refusal:
            raise RefusedContent(refusal)
        labels = [
            str(lb.get("name") or "")
            for lb in self._all_results((data.get("metadata") or {}).get("labels") or {}, base, headers)
        ]
        keywords = normalize_keywords(sorted(labels))  # the two calls give them in different orders

        att_map: dict[str, str] = {}
        children = data.get("children") or {}
        for att in self._all_results(children.get("attachment") or {}, base, headers):
            fname = str(att.get("title") or "")
            dl = str((att.get("_links") or {}).get("download") or att.get("downloadLink") or "")
            if fname and dl:
                att_map[fname] = f"{base}{dl}" if dl.startswith("/") else dl

        cache = self._cache or DesignImageCache()
        cached_rel = ""
        img_sha = ""
        width = 0
        height = 0
        extra_rels: list[str] = []
        for idx, fname in enumerate(attached_names):
            dl_url = att_map.get(fname)
            if not dl_url:
                continue
            ext = Path(fname).suffix.lower() or ".png"
            img_bytes = self._door.bytes(dl_url, headers, base)
            rel, sha, w, h = cache.store_image(
                source_name,
                uid if idx == 0 else f"{uid}-{idx}",
                img_bytes,
                ext,
                version=version,
                max_px=max_px,
            )
            if idx == 0:
                cached_rel, img_sha, width, height = rel, sha, w, h
            else:
                extra_rels.append(rel)

        got = 1 + len(extra_rels) if cached_rel else 0
        if got < len(attached_names):
            away.append(f"본문의 그림 {len(attached_names) - got}개")
        if unread := len(att_map.keys() - set(attached_names)):
            away.append(f"본문에 그림으로 넣지 않은 첨부 {unread}개")
        comments = children.get("comment") or {}
        if count := len(comments.get("results") or []):
            more = " 이상" if (comments.get("_links") or {}).get("next") else ""
            away.append(f"댓글 {count}개{more}는 읽지 않음")
        self.answer = data
        self.left_out = tuple(away)
        facts = {"page_id": page_id, LEFT_OUT: ", ".join(away)}
        body = with_facts(ensure_structured_unit_body("confluence", raw_body, origin_url=origin_url, extra_meta=facts), facts)

        spec = DesignUnitSpec(
            unit_id=uid,
            title=title,
            unit_kind="page",
            version=version,
            changed_at=moment_of((data.get("version") or {}).get("when")),
            connector="confluence",
            reader=self.reader,
            origin_url=origin_url,
            page_id=page_id,
            space_key=_space_of(data, origin_url),
            links=tuple(links),
            image_sha256=img_sha,
            image_width=width,
            image_height=height,
            cached_image_rel=cached_rel,
            extra_images=tuple(extra_rels),
            keywords=keywords,
            body=body,
        )
        write_unit(source_dir, f"{sanitize_unit_slug(uid)}.unit.md", render_unit_markdown(spec))
        return spec
