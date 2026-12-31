"""Read Confluence pages using REST or the signed-in Atlassian MCP tools."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

from gungye_wiki.adapters.cache.image_cache import DesignImageCache
from gungye_wiki.adapters.connectors._atlassian import AtlassianConnector
from gungye_wiki.adapters.connectors._cloud import is_cloud
from gungye_wiki.adapters.connectors._http import NotSetUp, ServiceRefused, same_origin
from gungye_wiki.adapters.connectors._unit import refuse, stored_images, written
from gungye_wiki.domain.confluence_md import confluence_storage_to_markdown, parse_confluence_url
from gungye_wiki.domain.tool_output import confluence_body, confluence_payload, object_of
from gungye_wiki.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    normalize_keywords,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.source_date import moment_of
from gungye_wiki.domain.unit_links import UnitLink, page_at


def _more_labels(page: dict[str, Any], batch: dict[str, Any]) -> bool:
    if (any(page.get(key) is True for key in ("hasMore", "has_more", "incomplete", "partial"))
            or any(page.get(key) is False for key in ("isLast", "is_last"))):
        return True
    total = page.get("total", page.get("totalSize"))
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        return False
    start = page.get("start", page.get("startAt", 0))
    if not isinstance(start, int) or isinstance(start, bool):
        start = 0
    count = page.get("size")
    if not isinstance(count, int) or isinstance(count, bool):
        items = page.get("results", page.get("items", batch.get("results", batch.get("items"))))
        count = len(items) if isinstance(items, list) else None
    return start > 0 or (count is not None and start + count < total)


def _next_cursor(batch: dict[str, Any]) -> tuple[str, bool]:
    pages = (batch, *(object_of(batch.get(key)) for key in ("pagination", "meta", "page")))
    links = object_of(batch.get("_links"))
    next_url = str(links.get("next") or "")
    next_query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(next_url).query))
    cursor = next((str(page[key]) for page in pages for key in ("nextCursor", "next_cursor") if page.get(key)),
                  next_query.get("cursor", ""))
    return cursor, bool(cursor or next_url or any(_more_labels(page, batch) for page in pages))


def _parent(page: dict[str, Any]) -> UnitLink | None:
    """The page right above it. Cloud says its number, and that it is a page and no folder; Data Center all pages above, the nearest last."""
    if above := [one for one in page.get("ancestors") or [] if isinstance(one, dict)]:
        return page_at(str(above[-1].get("id") or ""), title=str(above[-1].get("title") or ""), parent=True)
    return page_at(str(page["parentId"]), parent=True) if page.get("parentId") and page.get("parentType") == "page" else None


def _space_of(page: dict[str, Any], origin_url: str) -> str:
    if key := str((page.get("space") or {}).get("key") or ""):
        return key
    addresses = (str((page.get("_links") or {}).get("webui") or ""), urllib.parse.urlsplit(origin_url).path)
    parts = [urllib.parse.urlsplit(at).path.split("/") for at in addresses]
    return next((
        urllib.parse.unquote(key) for one in parts for before, key, _ in zip(one[1:], one[2:], one[3:])
        if before in ("spaces", "display") and key), "")


class ConfluenceConnector(AtlassianConnector):
    kind = "confluence"
    holds = "Confluence pages"
    reader = "4"  # raise it when the same answer is stored as another text

    def _resolve_base_url(self) -> str:
        base = super()._resolve_base_url()
        return f"{base}/wiki" if is_cloud(base) and not urllib.parse.urlsplit(base).path else base

    def parse_target(self, target: str) -> dict[str, Any]:
        info = parse_confluence_url(target)
        raw = target.strip()
        if raw.startswith(("http://", "https://")):
            info["origin_url"] = raw
        else:
            base = (self._base_url or os.environ.get("CONFLUENCE_BASE_URL", "")).rstrip("/")
            info["origin_url"] = f"{base}/pages/viewpage.action?pageId={info['page_id']}" if base else ""
        return info

    def _list(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        """One part of a list. An answer of another shape is a fault, not the end of the list."""
        answer = self._door.json(url, headers)
        if not isinstance(answer.get("results"), list):
            raise ValueError("the service gave no list where one was asked for, so the list is not complete")
        return answer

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
            answer = self._list(further, headers)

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
        if ((page.get("labels") or {}).get("meta") or {}).get("hasMore"):  # a page brings 50 of them along and names no next part
            page["metadata"] = {"labels": self._list(f"{place}/labels?limit=250", headers)}
        if "children" in expand:
            attached, below, beside = (
                self._list(f"{place}/{kind}?limit=250", headers) for kind in ("attachments", "footer-comments", "inline-comments")
            )
            further = next(filter(None, ((part.get("_links") or {}).get("next") for part in (below, beside))), None)
            comments = [*(below.get("results") or []), *(beside.get("results") or [])]
            page["children"] = {"attachment": attached, "comment": {"results": comments, "_links": {"next": further}}}
        return page

    def _page_revision(self, page_id: str) -> str | None:
        ver = (self._page(page_id, self._resolve_base_url(), self._headers(), "version").get("version") or {}).get("number")
        return str(ver) if ver is not None else None

    def _mcp_page(self, target: dict[str, Any]) -> dict[str, Any]:
        pid = str(target["page_id"])
        raw = self._mcp_call(target, "getConfluenceContent", content_id=pid, detail="full", content_format="html")
        page = confluence_payload(raw)
        body = confluence_body(page)
        if str(page.get("id") or page.get("contentId") or "") != pid or body is None:
            raise ValueError("Atlassian MCP did not return the requested Confluence page and its full body")
        version = page.get("version")
        if not isinstance(version, dict):
            version = {"number": version}
        children = object_of(page.get("children"))
        metadata = object_of(page.get("metadata"))
        missing = [key for key in ("space", "ancestors") if key not in page]
        if "labels" not in metadata:
            missing.append("labels")
        missing.extend(key for key in ("attachment", "comment") if key not in children)
        if version.get("number") is None:
            missing.append("version")
        self.left_out = tuple(f"MCP에 {field} 필드 없음" for field in missing)
        if "labels" in metadata:
            metadata = {**metadata, "labels": self._mcp_labels(target, pid, object_of(metadata["labels"]))}
        text, fmt = body
        return {**page, "metadata": metadata, "version": {**version, "when": version.get("when") or version.get("createdAt")},
                "body": {"markdown" if fmt == "markdown" else "storage": {"value": text}}}

    def _mcp_labels(self, target: dict[str, Any], page_id: str, batch: dict[str, Any]) -> dict[str, Any]:
        labels: list[dict[str, Any]] = []
        seen: set[str] = set()
        try:
            for _ in range(100):
                items = batch.get("results", batch.get("items"))
                if not isinstance(items, list):
                    break
                labels.extend(item for item in items if isinstance(item, dict))
                cursor, more = _next_cursor(batch)
                if not more:
                    return {"results": labels}
                if not cursor or cursor in seen or len(seen) == 99:
                    break
                seen.add(cursor)
                batch = self._mcp_call(target, "getConfluenceContentLabels", content_id=page_id, cursor=cursor)
        except (ValueError, OSError, NotSetUp):
            pass
        self.left_out += ("MCP에서 Confluence 라벨 전체를 가져오지 못했습니다",)
        return {"results": labels}

    def _mcp_list(self, target: dict[str, Any]) -> Iterator[dict[str, Any]]:
        space = self._mcp_call(target, "getConfluenceSpace", spaceKey=str(target["space_key"]))
        space_id = (object_of(space.get("space")) or space).get("id")
        if not space_id:
            raise ValueError("Atlassian MCP did not return the requested space")
        cursor, seen = "", set()
        while True:
            params = {"cursor": cursor} if cursor else {}
            batch = self._mcp_call(target, "listConfluenceContent", spaceId=str(space_id), type="page", limit=250, **params)
            items = batch.get("results", batch.get("items"))
            if not isinstance(items, list):
                raise ValueError("Atlassian MCP did not return a list of pages")
            yield from (item for item in items if isinstance(item, dict))
            cursor, more = _next_cursor(batch)
            if not cursor and more:
                raise ValueError("Atlassian MCP named another page of results without a cursor")
            if not cursor:
                return
            if cursor in seen:
                raise ValueError("Atlassian MCP repeated the page list cursor")
            seen.add(cursor)

    def _pages_of(self, space_key: str, base: str, headers: dict[str, str]) -> Iterator[dict[str, Any]]:
        if is_cloud(base):
            key = urllib.parse.quote(space_key)
            spaces = self._list(f"{base}/api/v2/spaces?keys={key}", headers)["results"]
            if not spaces:
                raise ValueError("there is no space with this key, or this account may not see it")
            first = f"{base}/api/v2/spaces/{spaces[0]['id']}/pages?limit=250&status=current"
        else:
            asked = urllib.parse.urlencode({"spaceKey": space_key, "type": "page", "limit": 200, "expand": "version"})
            first = f"{base}/rest/api/content?{asked}"
        return self._all_results(self._list(first, headers), base, headers)

    def current_revision(self, target: dict[str, Any] | Source, doc_id: str = "") -> str | None:
        if isinstance(target, Source):
            page_id = parse_confluence_url(doc_id)["page_id"]
        else:
            page_id = str(target["page_id"])
        if not page_id:
            return None
        if self._mcp is not None and isinstance(target, dict):
            ver = self._mcp_page(target)["version"].get("number")
            return str(ver) if ver is not None else None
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
        base = self._mcp_base(target) if self._mcp is not None else self._resolve_base_url()
        space_key = str(target.get("space_key") or "")
        page_id = str(target.get("page_id") or "")
        if page_id or not space_key:
            rev = self.current_revision(target) if self._mcp is not None else self._page_revision(page_id)
            origin_url = str(target.get("origin_url") or f"{base}/pages/viewpage.action?pageId={page_id}")
            return [{"page_id": page_id, "title": target.get("slug") or page_id, "origin_url": origin_url, "unit_kind": "page", "version": f"v{rev}" if rev else "v1"}]
        out: list[dict[str, Any]] = []
        pages = self._mcp_list(target) if self._mcp is not None else self._pages_of(space_key, base, self._headers())
        for item in pages:
            pid = str(item.get("id") or "")
            raw_ver = item.get("version")
            ver = (raw_ver or {}).get("number") if self._mcp is None else (object_of(raw_ver).get("number") if isinstance(raw_ver, dict) else raw_ver)
            if self._mcp is not None and ver is None:
                self.left_out = ("MCP 페이지 목록에 version 필드 없음",)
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
        base = self._mcp_base(target) if self._mcp is not None else self._resolve_base_url()
        headers = {} if self._mcp is not None else self._headers()
        data = self._mcp_page(target) if self._mcp is not None else self._page(
            page_id, base, headers, "body.storage,version,space,ancestors,metadata.labels,children.attachment,children.comment",
        )
        title = " ".join(str(data.get("title") or f"Page {page_id}").split())  # one line: what is below the title is the header
        ver_num = (data.get("version") or {}).get("number")
        version = f"v{ver_num}" if ver_num is not None else "v1"
        uid = unit_id.strip() or sanitize_unit_slug(str(target.get("slug") or f"confluence-{page_id}"))

        api_links = data.get("_links") or {}
        api_webui = str(api_links.get("webui") or "")
        api_base = base if is_cloud(base) else str(api_links.get("base") or base).rstrip("/")
        raw_origin = str(target.get("origin_url") or "")
        if not raw_origin:
            raw_origin = f"{api_base}{api_webui}" if api_webui.startswith("/") else f"{base}/pages/viewpage.action?pageId={page_id}"
        origin_url = resolve_and_validate_origin_url("confluence", raw_origin, page_id=page_id)

        raw_storage = str(((data.get("body") or {}).get("storage") or {}).get("value") or "")
        body, fmt = (confluence_body(data) or ("", "storage")) if self._mcp is not None else (raw_storage, "storage")
        away = list(self.left_out) if self._mcp is not None else []
        links: list[UnitLink] = []
        place = urllib.parse.urlsplit(origin_url)
        raw_body, attached_names = (
            (body, []) if fmt == "markdown" else confluence_storage_to_markdown(body, away, links, f"{place.scheme}://{place.netloc}")
        )
        if above := _parent(data):
            links.insert(0, above)
        named = "\n".join(filter(None, (part for link in links for part in (link.title, link.url))))
        refuse(source_name, uid, f"{title}\n{raw_body}\n{named}")
        label_page = (data.get("metadata") or {}).get("labels") or {}
        label_rows = self._all_results(label_page, base, headers) if self._mcp is None else label_page.get("results") or []
        labels = [str(lb.get("name") or "") for lb in label_rows]
        keywords = normalize_keywords(sorted(labels))  # the two calls give them in different orders

        children = data.get("children") or {}
        images = self._page_images(
            children.get("attachment") or {}, attached_names, base, headers, source_name, uid, version, max_px, away,
        )
        comments = children.get("comment") or {}
        if count := len(comments.get("results") or []):
            more = " 이상" if (comments.get("_links") or {}).get("next") else ""
            away.append(f"댓글 {count}개{more}는 읽지 않음")
        self.answer = data
        return written(
            self, source_dir, uid=uid, origin_url=origin_url, raw_body=raw_body, facts={"page_id": page_id}, left_out=away,
            title=title,
            unit_kind="page",
            version=version,
            changed_at=moment_of((data.get("version") or {}).get("when")),
            page_id=page_id,
            space_key=_space_of(data, origin_url),
            links=tuple(links),
            keywords=keywords,
            **images,
        )

    def _page_images(
        self, attachment: dict[str, Any], names: list[str] | tuple[str, ...], base: str, headers: dict[str, str],
        source: str, uid: str, version: str, max_px: int, away: list[str],
    ) -> dict[str, Any]:
        if self._mcp is not None:
            if names or attachment.get("results"):
                away.append("MCP의 첨부 파일 본체")
            return {}
        att_map: dict[str, str] = {}
        for att in self._all_results(attachment, base, headers):
            fname = str(att.get("title") or "")
            dl = str((att.get("_links") or {}).get("download") or att.get("downloadLink") or "")
            if fname and dl:
                att_map[fname] = f"{base}{dl}" if dl.startswith("/") else dl
        pictures = (
            (number, self._door.bytes(att_map[name], headers, base), Path(name).suffix.lower() or ".png")
            for number, name in enumerate(names) if att_map.get(name)
        )
        images = stored_images(self._cache or DesignImageCache(), source, uid, pictures, version=version, max_px=max_px)
        got = 1 + len(images["extra_images"]) if images["cached_image_rel"] else 0
        if got < len(names):
            away.append(f"본문의 그림 {len(names) - got}개")
        if unread := len(att_map.keys() - set(names)):
            away.append(f"본문에 그림으로 넣지 않은 첨부 {unread}개")
        return images
