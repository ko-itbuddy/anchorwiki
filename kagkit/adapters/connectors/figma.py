"""Figma REST connector implementing `ConnectorPort` (uses `BinaryAssetCachePort`)."""

from __future__ import annotations

import os
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._facts import LEFT_OUT, with_facts
from kagkit.adapters.connectors._http import NotSetUp, safe_get_bytes, safe_get_json
from kagkit.adapters.vcs.inside import write_unit
from kagkit.domain.redaction import RefusedContent, refusal_for
from kagkit.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    ensure_structured_unit_body,
    normalize_keywords,
    parse_figma_url,
    render_unit_markdown,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from kagkit.domain.source_date import moment_of
from kagkit.domain.struck import strike
from kagkit.domain.unit_links import screen_at
from kagkit.ports.protocols import BinaryAssetCachePort

JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def _default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def _default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)


_STRUCK = "STRIKETHROUGH"
_NOT_READABLE = frozenset({"EMBED", "LINK_UNFURL", "WIDGET"})
_UNITS = frozenset({"FRAME", "COMPONENT", "COMPONENT_SET", "SECTION"})
_LEADS_ON = frozenset({"NAVIGATE", "OVERLAY", "SWAP"})  # the others scroll or change a part of the same screen
_IDS_AT_ONCE = 50
_NAMES_AT_MOST = 20
_CLICKED_AT_MOST = 40


def _children(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [child for child in node.get("children") or [] if isinstance(child, dict)]


def _is_hidden(node: dict[str, Any]) -> bool:
    return node.get("visible") is False


def _words(node: dict[str, Any]) -> str:
    """The text of a layer. What is struck through on the screen stands between `~~`."""
    chars = str(node.get("characters") or "")
    base = (node.get("style") or {}).get("textDecoration") == _STRUCK
    table = node.get("styleOverrideTable") or {}
    overrides = node.get("characterStyleOverrides") or []
    wide = len(overrides) != len(chars)  # Figma counts a character outside the basic plane, such as an emoji, as two
    out, run, struck, at = [], "", base, 0
    for char in chars:
        style = table.get(str(overrides[at])) if at < len(overrides) else None
        now = style["textDecoration"] == _STRUCK if style and "textDecoration" in style else base
        if now != struck:
            out.append(strike(run) if struck else run)
            run, struck = "", now
        run += char
        at += 2 if wide and ord(char) > 0xFFFF else 1
    out.append(strike(run) if struck else run)
    return "".join(out).strip()


def _collect_texts(node: dict[str, Any], shown: list[str], away: Counter[str], hidden: bool = False) -> None:
    """Every text below a layer in its order. `away` counts what is hidden and what the answer does not hold."""
    hidden = hidden or _is_hidden(node)
    texts = [_words(node)]
    texts += [f"(주석) {str(note.get('label') or note.get('labelMarkdown') or '').strip()}" for note in node.get("annotations") or []
              if isinstance(note, dict) and (note.get("label") or note.get("labelMarkdown"))]
    for text in filter(None, texts):
        if hidden:
            away["hidden"] += 1
        else:
            shown.append(text)
    if node.get("type") in _NOT_READABLE and not hidden:
        away["unreadable"] += 1
    for child in _children(node):
        _collect_texts(child, shown, away, hidden)


def _collect_parts(node: dict[str, Any], found: dict[str, None]) -> None:
    """The component of every instance that is shown, also of one inside another instance."""
    if _is_hidden(node):
        return
    if node.get("type") == "INSTANCE" and node.get("componentId"):
        found[str(node["componentId"])] = None
    for child in _children(node):
        _collect_parts(child, found)


def _destinations(actions: list[Any]) -> list[str]:
    """The nodes that the actions of a click open, also those under a condition."""
    found = []
    for action in (one for one in actions or [] if isinstance(one, dict)):
        if action.get("type") == "NODE" and action.get("navigation") in _LEADS_ON and action.get("destinationId"):
            found.append(str(action["destinationId"]))
        for block in action.get("conditionalBlocks") or []:
            found += _destinations(block.get("actions") or [])
    return found


def _collect_moves(node: dict[str, Any], found: dict[str, str], inside: bool = False) -> set[str]:
    """Node that a click below this layer leads to -> what is clicked. Gives back the nodes of the layer itself."""
    if _is_hidden(node):
        return set()
    if node.get("interactions"):
        leads = [to for one in node["interactions"] if isinstance(one, dict) for to in _destinations(one.get("actions") or [])]
    else:
        leads = [str(node["transitionNodeID"])] if node.get("transitionNodeID") else []
    if leads:
        texts: list[str] = []
        _collect_texts(node, texts, Counter())
        for to in leads:
            found.setdefault(to, (texts[0] if texts else str(node.get("name") or ""))[:_CLICKED_AT_MOST] if inside else "")
    own = {str(node.get("id") or "")}
    for child in _children(node):
        own |= _collect_moves(child, found, True)
    return own


def _some(names: list[str]) -> str:
    """Each name once; of many the first ones and how many more there are."""
    each = list(dict.fromkeys(" ".join(name.split()) for name in names))
    return ", ".join(each[:_NAMES_AT_MOST]) + (f" 외 {len(each) - _NAMES_AT_MOST}개" if len(each) > _NAMES_AT_MOST else "")


def _kind_from_figma_type(ftype: str) -> str:
    up = ftype.upper()
    if up in ("COMPONENT", "COMPONENT_SET", "INSTANCE"):
        return "component"
    if up == "SECTION":
        return "section"
    return "screen"


class FigmaConnector:
    kind = "figma"
    reader = "4"  # raise it when the same answer is stored as another text

    def __init__(
        self,
        *,
        token: str | None = None,
        api_base: str = "https://api.figma.com/v1",
        http_get_json: JsonGetter | None = None,
        http_get_bytes: BytesGetter | None = None,
        image_cache: BinaryAssetCachePort | None = None,
    ) -> None:
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._get_json = http_get_json or _default_get_json
        self._get_bytes = http_get_bytes or _default_get_bytes
        self._cache = image_cache
        self.left_out: tuple[str, ...] = ()
        self.answer: dict[str, Any] = {}

    def keep_images_in(self, folder: Path) -> None:
        self._cache = DesignImageCache(folder)

    def _headers(self) -> dict[str, str]:
        tok = self._token if self._token is not None else os.environ.get("FIGMA_TOKEN", "")
        if not tok and self._get_json is _default_get_json:
            raise NotSetUp(
                "FIGMA_TOKEN environment variable is not set; export FIGMA_TOKEN in a terminal window of your own "
                "or use the zero-token `figma-read` MCP / local export workflow."
            )
        return {"X-Figma-Token": tok} if tok else {}

    def parse_target(self, target: str) -> dict[str, Any]:
        raw = target.strip()
        if raw.startswith(("http://", "https://")):
            info = parse_figma_url(raw)
            info["origin_url"] = raw
            return info
        if raw.lower().startswith("figma:"):
            raw = raw[6:].strip()
        if "/" in raw:
            fk, nid = raw.split("/", 1)
            fk = fk.strip()
            nid_raw = nid.strip()
            nid_norm = nid_raw.replace("-", ":") if nid_raw.count("-") == 1 and ":" not in nid_raw and all(p.isdigit() for p in nid_raw.split("-")) else nid_raw
            safe_nid = sanitize_unit_slug(nid_norm)
            return {
                "file_key": fk,
                "node_id": nid_norm,
                "safe_node_id": safe_nid,
                "has_node_id": True,
                "origin_url": f"https://www.figma.com/design/{fk}/unit?node-id={safe_nid}",
            }
        return {
            "file_key": raw,
            "node_id": "",
            "safe_node_id": "",
            "has_node_id": False,
            "origin_url": f"https://www.figma.com/design/{raw}",
        }

    def current_revision(self, target: dict[str, Any]) -> str | None:
        file_key = str(target["file_key"])
        data = self._get_json(f"{self._api_base}/files/{file_key}?depth=1", self._headers())
        ver = data.get("version")
        return str(ver) if ver is not None else None

    def list_units(
        self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX
    ) -> list[dict[str, Any]]:
        file_key = str(target["file_key"])
        headers = self._headers()
        data = self._get_json(f"{self._api_base}/files/{file_key}?depth=2", headers)
        units: list[dict[str, Any]] = []
        away: Counter[str] = Counter()
        sections: dict[str, tuple[str, str]] = {}

        def take(layers: list[dict[str, Any]], page: str, section: str) -> None:
            for layer in layers:
                kind = str(layer.get("type") or "")
                if _is_hidden(layer):
                    away["hidden"] += 1
                    continue
                if kind not in _UNITS:
                    away["other"] += 1
                    continue
                bbox = layer.get("absoluteBoundingBox") or {}
                width = int(round(float(bbox.get("width") or 0)))
                height = int(round(float(bbox.get("height") or 0)))
                nid = str(layer.get("id") or "")
                name = str(layer.get("name") or nid)
                unit = {
                    "page": page,
                    "node_id": nid,
                    "name": name,
                    "unit_kind": _kind_from_figma_type(kind),
                    "width": width,
                    "height": height,
                    "within_unit_limit": (width <= max_px and height <= max_px),
                    "origin_url": f"https://www.figma.com/design/{file_key}/unit?node-id={sanitize_unit_slug(nid) if nid else ''}",
                }
                if section:
                    unit["section"] = section
                units.append(unit)
                if kind == "SECTION" and nid:
                    sections[nid] = (page, f"{section} / {name}" if section else name)

        for page in _children(data.get("document") or {}):
            take(_children(page), str(page.get("name") or ""), "")
        asked: set[str] = set()
        while waiting := [nid for nid in sections if nid not in asked][:_IDS_AT_ONCE]:
            asked.update(waiting)
            ids = urllib.parse.quote(",".join(waiting), safe="")
            nodes = self._get_json(f"{self._api_base}/files/{file_key}/nodes?ids={ids}&depth=1", headers).get("nodes") or {}
            for nid in waiting:
                document = (nodes.get(nid) or {}).get("document")
                if document:
                    take(_children(document), *sections[nid])
                else:
                    away["closed"] += 1
        self.left_out = tuple(
            text.format(away[why])
            for why, text in (
                ("hidden", "숨긴 화면이나 층 {}개"),
                ("other", "화면, 컴포넌트, 섹션이 아닌 층 {}개"),
                ("closed", "열지 못한 섹션 {}개"),
            )
            if away[why]
        )
        return units

    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        file_key = str(target["file_key"])
        node_id = str(target.get("node_id") or "")
        if not node_id:
            raise ValueError("Figma node_id is required; run list_units first and choose a Frame/Component")

        origin_url = resolve_and_validate_origin_url(
            "figma",
            str(target.get("origin_url") or ""),
            file_key=file_key,
            node_id=node_id,
        )
        headers = self._headers()
        enc_id = urllib.parse.quote(node_id, safe="")
        meta = self._get_json(f"{self._api_base}/files/{file_key}/nodes?ids={enc_id}", headers)
        ver = str(meta.get("version") or "v1")
        node_entry = (meta.get("nodes") or {}).get(node_id) or {}
        doc = node_entry.get("document") or {}
        if not doc:
            raise FileNotFoundError(f"Figma node not found: {file_key}/{node_id}")

        title = str(doc.get("name") or node_id).strip()
        raw_type = str(doc.get("type") or "FRAME").upper()
        if raw_type in ("CANVAS", "DOCUMENT"):
            raise ValueError(
                f"Figma node {file_key}/{node_id} is type {raw_type}; select a unit SECTION/FRAME/COMPONENT/COMPONENT_SET instead"
            )
        bbox = doc.get("absoluteBoundingBox") or {}
        if bbox:
            bw = int(round(float(bbox.get("width") or 0)))
            bh = int(round(float(bbox.get("height") or 0)))
            if bw > max_px or bh > max_px:
                raise ValueError(
                    f"Figma node {file_key}/{node_id} bounding box {bw}x{bh} exceeds max_px ({max_px})"
                )
        unit_kind = _kind_from_figma_type(raw_type)
        uid = unit_id.strip() or sanitize_unit_slug(f"{title}-{node_id}")
        about = {**(node_entry.get("components") or {}), **(node_entry.get("componentSets") or {})}.get(node_id) or {}
        snippets = list(filter(None, [str(doc.get("description") or about.get("description") or "").strip()]))
        away: Counter[str] = Counter()
        _collect_texts(doc, snippets, away)
        shown: dict[str, None] = {}
        _collect_parts(doc, shown)
        known, sets = node_entry.get("components") or {}, node_entry.get("componentSets") or {}
        parts, names, elsewhere, unknown = [], [], [], 0
        for part in shown:
            one = known.get(part) or {}
            group = str(one.get("componentSetId") or "")
            name = str((sets.get(group) or {}).get("name") or one.get("name") or part)
            if not one:
                unknown += 1
            elif one.get("remote"):
                elsewhere.append(name)
            else:
                parts.append((part, group))
                names.append(name)
        raw_body = "\n".join(f"- {s}" for s in snippets) if snippets else f"Figma node {node_id}"
        moves: dict[str, str] = {}
        own = _collect_moves(doc, moves)
        of_a_section = len(moves) if raw_type == "SECTION" else 0  # they belong to the screens in it, which are units of their own
        links = [] if of_a_section else [link for to, by in moves.items() if to not in own and (link := screen_at(file_key, to, by))]
        clicked = "\n".join(link.by for link in links if link.by)
        refusal = refusal_for(source_name, uid, uid, f"{title}\n{raw_body}\n{clicked}")
        if refusal:
            raise RefusedContent(refusal)

        img_resp = self._get_json(f"{self._api_base}/images/{file_key}?ids={enc_id}&format=png", headers)
        img_url = (img_resp.get("images") or {}).get(node_id)
        cached_rel = ""
        img_sha = ""
        width = 0
        height = 0
        if img_url:
            png_bytes = self._get_bytes(str(img_url), {})
            cache = self._cache or DesignImageCache()
            cached_rel, img_sha, width, height = cache.store_image(
                source_name, uid, png_bytes, ".png", version=ver, max_px=max_px
            )

        self.answer = node_entry
        self.left_out = tuple(filter(None, (
            f"숨긴 글자 {away['hidden']}개" if away["hidden"] else "",
            f"글자를 알 수 없는 끼워 넣은 층 {away['unreadable']}개" if away["unreadable"] else "",
            "" if img_url else "화면 그림",
            f"다른 파일의 부품 {len(elsewhere)}개 ({_some(elsewhere)})" if elsewhere else "",
            f"무엇인지 답에 없는 부품 {unknown}개" if unknown else "",
            f"섹션 안 화면 이동 {of_a_section}개 (그 화면을 가져오면 저장됨)" if of_a_section else "",
        )))
        facts = {"node_id": f"{file_key}/{node_id}", "쓰인 부품": _some(names), LEFT_OUT: ", ".join(self.left_out)}
        body = with_facts(ensure_structured_unit_body("figma", raw_body, origin_url=origin_url, extra_meta=facts), facts)

        keywords = normalize_keywords([title, unit_kind, *(s for s in snippets[:3] if len(s) <= 24 and "~~" not in s)])
        spec = DesignUnitSpec(
            unit_id=uid,
            title=title,
            unit_kind=unit_kind,
            version=ver,
            changed_at=moment_of(meta.get("lastModified")),
            connector="figma",
            reader=self.reader,
            origin_url=origin_url,
            file_key=file_key,
            node_id=node_id,
            image_sha256=img_sha,
            image_width=width,
            image_height=height,
            cached_image_rel=cached_rel,
            keywords=keywords,
            parts=tuple(parts),
            links=tuple(links),
            body=body,
        )
        write_unit(source_dir, f"{sanitize_unit_slug(uid)}.unit.md", render_unit_markdown(spec))
        return spec
