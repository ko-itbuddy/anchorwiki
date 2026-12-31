"""Pure application use case for Figma/Confluence/Jira `.unit.md` management."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.sources import own_sources
from gungye_wiki.domain.redaction import Refusal, refusal_for
from gungye_wiki.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    VALID_UNIT_KINDS,
    DesignUnitSpec,
    ensure_structured_unit_body,
    normalize_keywords,
    parse_unit_markdown,
    render_unit_markdown,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from gungye_wiki.domain.yaml_config import lint_unit_against_conventions
from gungye_wiki.ports.protocols import BinaryAssetCachePort, DumpCodec, WorkspaceFS


@dataclass(frozen=True)
class UnitOpOutcome:
    ok: bool
    exit_code: int
    message: str = ""
    data: dict[str, Any] | None = None
    refused: tuple[Refusal, ...] = ()


def resolve_source_dir(
    fs: WorkspaceFS, codec: DumpCodec, kb_dir: str, dump_dir: str, source_name: str
) -> str:
    with codec.look(dump_dir, "source") as look:
        sources = own_sources(look.find("source", name=source_name))
    for raw in sources:
        if str(raw["name"]) == source_name:
            return fs.resolve_path(kb_dir, str(raw["location"]))
    raise KeyError(f"source not registered in KB: {source_name!r}")


def _refused(
    source_name: str, unit_id: str, text: str, written: tuple[str, ...],
    tells_of_others: Callable[[str, str, Iterable[str]], Refusal | None] | None,
) -> UnitOpOutcome | None:
    """Why this unit must not be written: a secret in title or body, or something of another knowledge base."""
    if refusal := refusal_for(source_name, unit_id, unit_id, text):
        return UnitOpOutcome(False, 1, "refused_secret", refused=(refusal,))
    if tells_of_others and (refusal := tells_of_others(source_name, unit_id, written)):
        return UnitOpOutcome(False, 1, "it tells of another knowledge base", refused=(refusal,))
    return None


@dataclass(frozen=True)
class _Images:
    """The pictures of a unit as the cache keeps them; size and hash are those of the first."""

    cached_rel: str = ""
    sha256: str = ""
    width: int = 0
    height: int = 0
    extra: tuple[str, ...] = ()


def _stored_images(
    asset_cache: BinaryAssetCachePort, source_name: str, unit_id: str, pictures: tuple[tuple[bytes, str], ...],
    version: str, max_px: int,
) -> _Images:
    first, ext = pictures[0]
    cached_rel, sha256, width, height = asset_cache.store_image(source_name, unit_id, first, ext, version=version, max_px=max_px)
    extra = tuple(
        asset_cache.store_image(source_name, f"{unit_id}-{idx}", more, more_ext, version=version, max_px=max_px)[0]
        for idx, (more, more_ext) in enumerate(pictures[1:], start=1)
    )
    return _Images(cached_rel, sha256, width, height, extra)


def _write_unit(fs: WorkspaceFS, source_dir: str, unit_slug: str, spec: DesignUnitSpec) -> UnitOpOutcome:
    fs.mkdir(source_dir)
    unit_name = f"{unit_slug}.unit.md"
    fs.write_text(fs.join_path(source_dir, unit_name), render_unit_markdown(spec))
    return UnitOpOutcome(
        True,
        0,
        f"unit={spec.unit_id} file={unit_name}",
        data={"unit_id": spec.unit_id, "file": unit_name, "origin_url": spec.origin_url},
    )


def save_unit(
    fs: WorkspaceFS,
    asset_cache: BinaryAssetCachePort,
    *,
    source_name: str,
    source_dir: str,
    unit_id: str,
    title: str,
    unit_kind: str = "screen",
    version: str = "v1",
    connector: str = "",
    origin_url: str = "",
    file_key: str = "",
    node_id: str = "",
    page_id: str = "",
    ticket_key: str = "",
    ticket_status: str = "",
    parent_unit_id: str = "",
    keywords: Any = (),
    body: str = "",
    extra_images: tuple[tuple[bytes, str], ...] = (),
    image_bytes: bytes | None = None,
    image_ext: str = ".png",
    max_px: int = MAX_UNIT_DIMENSION_PX,
    cfg: dict[str, Any] | None = None,
    tells_of_others: Callable[[str, str, Iterable[str]], Refusal | None] | None = None,
) -> UnitOpOutcome:
    if unit_kind not in VALID_UNIT_KINDS:
        return UnitOpOutcome(False, 2, f"invalid --unit-kind: {unit_kind!r}")
    if max_px < 1:
        return UnitOpOutcome(False, 2, "--max-px must be >= 1")
    try:
        unit_slug = sanitize_unit_slug(unit_id)
        norm_origin = resolve_and_validate_origin_url(
            connector,
            origin_url,
            file_key=file_key,
            node_id=node_id,
            page_id=page_id,
            ticket_key=ticket_key,
        )
    except ValueError as exc:
        return UnitOpOutcome(False, 2, str(exc))

    written = (
        unit_id, title, body, version, connector, origin_url, file_key, node_id, page_id, ticket_key, ticket_status,
        parent_unit_id, *normalize_keywords(keywords),
    )
    if refused := _refused(source_name, unit_id, f"{title}\n{body}", written, tells_of_others):
        return refused
    try:
        images = _Images() if image_bytes is None else _stored_images(
            asset_cache, source_name, unit_id, ((image_bytes, image_ext), *extra_images), version, max_px)
    except ValueError as exc:
        return UnitOpOutcome(False, 1, str(exc))

    final_body = ensure_structured_unit_body(
        connector,
        body,
        cfg=cfg,
        origin_url=norm_origin,
        extra_meta={
            "node_id": f"{file_key}/{node_id}" if (file_key and node_id) else "",
            "page_id": page_id,
            "ticket_key": ticket_key,
            "status": ticket_status,
        },
    )
    spec = DesignUnitSpec(
        unit_id=unit_id.strip(),
        title=title.strip(),
        unit_kind=unit_kind,
        version=(version or "v1").strip(),
        connector=connector.strip(),
        origin_url=norm_origin,
        file_key=file_key.strip(),
        node_id=node_id.strip(),
        page_id=page_id.strip(),
        ticket_key=ticket_key.strip().upper(),
        ticket_status=ticket_status.strip(),
        parent_unit_id=parent_unit_id.strip(),
        image_sha256=images.sha256,
        image_width=images.width,
        image_height=images.height,
        cached_image_rel=images.cached_rel,
        extra_images=images.extra,
        keywords=normalize_keywords(keywords),
        body=final_body,
    )
    if cfg is not None:
        conv_errs = lint_unit_against_conventions(spec, cfg, strict_sections=False)
        if conv_errs:
            return UnitOpOutcome(False, 1, "; ".join(conv_errs))

    return _write_unit(fs, source_dir, unit_slug, spec)


def get_unit_status(
    fs: WorkspaceFS,
    *,
    source_dir: str,
    unit_id: str,
    expected_version: str | None = None,
    candidate_image_sha256: str | None = None,
) -> UnitOpOutcome:
    try:
        unit_slug = sanitize_unit_slug(unit_id)
    except ValueError as exc:
        return UnitOpOutcome(False, 2, str(exc))
    unit_name = f"{unit_slug}.unit.md"
    unit_path = fs.join_path(source_dir, unit_name)
    if not fs.exists(unit_path):
        return UnitOpOutcome(
            True,
            0,
            data={
                "status": "missing",
                "unit_file": unit_name,
                "version": "",
                "origin_url": "",
                "image_sha256": "",
            },
        )
    spec = parse_unit_markdown(fs.read_text(unit_path), fallback_unit_id=unit_id)
    stale = False
    if expected_version and spec.version != expected_version:
        stale = True
    if candidate_image_sha256 and candidate_image_sha256 != spec.image_sha256:
        stale = True
    return UnitOpOutcome(
        True,
        0,
        data={
            "status": "stale" if stale else "unchanged",
            "unit_file": unit_name,
            "version": spec.version,
            "origin_url": spec.origin_url,
            "image_sha256": spec.image_sha256,
        },
    )


def lint_kb_units(
    fs: WorkspaceFS,
    codec: DumpCodec,
    kb_dir: str,
    dump_dir: str,
    cfg: dict[str, Any],
    *,
    source_name: str | None = None,
    strict: bool = True,
) -> UnitOpOutcome:
    """Validate all `.unit.md` files in registered KB sources against `kag.yaml` conventions."""
    with codec.look(dump_dir) as look:
        rows = look.everything()
    issues: list[dict[str, str]] = []
    seen_ids: dict[tuple[str, str], str] = {}
    scanned = 0

    for raw in own_sources(rows.table("source")):
        sname = str(raw["name"])
        if source_name and sname != source_name:
            continue
        src_dir = fs.resolve_path(kb_dir, str(raw["location"]))
        for path in fs.list_files(src_dir, "*.unit.md"):
            scanned += 1
            text = fs.read_text(path)
            fallback = path.replace("\\", "/").rsplit("/", 1)[-1].split(".", 1)[0]
            spec = parse_unit_markdown(text, fallback_unit_id=fallback)
            key = (sname, spec.unit_id)
            if key in seen_ids:
                issues.append(
                    {"file": path, "source": sname, "issue": f"duplicate unit_id {spec.unit_id!r} (also in {seen_ids[key]})"}
                )
            else:
                seen_ids[key] = path
            if spec.connector:
                try:
                    resolve_and_validate_origin_url(
                        spec.connector,
                        spec.origin_url,
                        file_key=spec.file_key,
                        node_id=spec.node_id,
                        page_id=spec.page_id,
                        ticket_key=spec.ticket_key,
                    )
                except ValueError as exc:
                    issues.append({"file": path, "source": sname, "issue": str(exc)})
            for err in lint_unit_against_conventions(spec, cfg, strict_sections=strict):
                issues.append({"file": path, "source": sname, "issue": err})

    ok = len(issues) == 0
    return UnitOpOutcome(
        ok=ok,
        exit_code=0 if ok else 1,
        message=f"scanned={scanned} issues={len(issues)}",
        data={"ok": ok, "scanned": scanned, "issues": issues},
    )
