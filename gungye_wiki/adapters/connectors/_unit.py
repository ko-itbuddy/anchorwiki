"""What the connectors do alike when they take in a unit: refuse, keep its pictures, write what was read and what was not."""

from __future__ import annotations

from typing import Any, Iterable

from gungye_wiki.adapters.vcs.inside import write_unit
from gungye_wiki.domain.design_unit import DesignUnitSpec, ensure_structured_unit_body, render_unit_markdown, sanitize_unit_slug
from gungye_wiki.domain.redaction import RefusedContent, refusal_for
from gungye_wiki.ports.protocols import BinaryAssetCachePort

LEFT_OUT = "가져오지 않은 것"


def refuse(source: str, uid: str, text: str) -> None:
    if refusal := refusal_for(source, uid, uid, text):
        raise RefusedContent(refusal)


def stored_images(
    cache: BinaryAssetCachePort, source: str, uid: str, images: Iterable[tuple[int, bytes, str]], *, version: str, max_px: int
) -> dict[str, Any]:
    """Every picture as `(its number, bytes, ending)`, fetched and stored one by one; number 0 is the picture of the unit."""
    first, extra = ("", "", 0, 0), []
    for number, data, ext in images:
        stored = cache.store_image(source, uid if number == 0 else f"{uid}-{number}", data, ext, version=version, max_px=max_px)
        if number == 0:
            first = stored
        else:
            extra.append(stored[0])
    rel, sha, width, height = first
    return {"cached_image_rel": rel, "image_sha256": sha, "image_width": width, "image_height": height, "extra_images": tuple(extra)}


def written(
    connector: Any, source_dir: str, *, uid: str, origin_url: str, raw_body: str, facts: dict[str, str], left_out: Iterable[str], **about: Any
) -> DesignUnitSpec:
    """The unit as a file. What was left out is said below its text; the template leaves facts out when the text already has all its headings."""
    connector.left_out = tuple(left_out)
    facts = {**facts, LEFT_OUT: ", ".join(connector.left_out)}
    body = ensure_structured_unit_body(connector.kind, raw_body, origin_url=origin_url, extra_meta=facts)
    lines = [f"- {name}: {value}" for name, value in facts.items() if value]
    if away := [line for line in lines if line not in body]:
        body = "\n".join([body, "", *away])
    spec = DesignUnitSpec(unit_id=uid, connector=connector.kind, reader=connector.reader, origin_url=origin_url, body=body, **about)
    write_unit(source_dir, f"{sanitize_unit_slug(uid)}.unit.md", render_unit_markdown(spec))
    return spec
