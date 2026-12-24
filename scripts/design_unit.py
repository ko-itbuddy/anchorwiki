"""Thin CLI driving adapter: uv run scripts/design_unit.py parse-url|status|save|import-dir|export-bundle ..."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("design_unit", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.vcs.inside import inside, refuse_link_out, write_unit  # noqa: E402
from kagkit.application.config_uc import load_effective_kag_config  # noqa: E402
from kagkit.application.unit_uc import get_unit_status, lint_kb_units, resolve_source_dir, save_unit  # noqa: E402
from kagkit.domain.design_unit import (  # noqa: E402
    ALLOWED_IMAGE_EXTS,
    MAX_UNIT_DIMENSION_PX,
    parse_figma_url,
    parse_unit_markdown,
    sanitize_unit_slug,
)
from kagkit.domain.redaction import Refusal  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context, make_asset_cache, report_refused  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tells_of_others(ctx: KBContext) -> Callable[[str, str, Iterable[str]], Refusal | None]:
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows = unit.everything().copy()  # asked after the unit has ended
    return lambda source, unit_id, texts: ctx.peers.refuse_unit(rows, source, unit_id, texts) if ctx.peers else None


def _cmd_parse_url(args: argparse.Namespace) -> int:
    try:
        info = parse_figma_url(args.url)
    except ValueError as exc:
        print(f"FAIL design_unit parse-url {exc}", file=sys.stderr)
        return 2
    print(json.dumps(info, ensure_ascii=False, sort_keys=True))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb)
        src_dir = resolve_source_dir(ctx.fs, ctx.codec, str(ctx.kb_dir), str(ctx.dump_dir), args.source)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit status {exc}", file=sys.stderr)
        return 1

    cand_sha = None
    if args.image:
        img_p = Path(args.image)
        if not img_p.is_file():
            print(f"FAIL design_unit status image not found: {img_p}", file=sys.stderr)
            return 2
        cand_sha = _sha256_file(img_p)

    res = get_unit_status(
        ctx.fs,
        source_dir=src_dir,
        unit_id=args.unit_id,
        expected_version=args.version,
        candidate_image_sha256=cand_sha,
    )
    if not res.ok:
        print(f"FAIL design_unit status {res.message}", file=sys.stderr)
        return res.exit_code
    print(json.dumps(res.data, ensure_ascii=False, sort_keys=True))
    return 0


def _cmd_save(args: argparse.Namespace) -> int:
    if args.text is not None and args.text_file is not None:
        print("FAIL design_unit save cannot specify both --text and --text-file", file=sys.stderr)
        return 2

    file_key = args.file_key or ""
    node_id = args.node_id or ""
    origin_url = (args.origin_url or "").strip()
    connector = (args.connector or "").strip()
    if args.url:
        try:
            url_info = parse_figma_url(args.url)
        except ValueError as exc:
            print(f"FAIL design_unit save {exc}", file=sys.stderr)
            return 2
        file_key = file_key or str(url_info["file_key"])
        node_id = node_id or str(url_info["node_id"])
        origin_url = origin_url or args.url.strip()
        connector = connector or "figma"
    elif args.ticket_key and not connector:
        connector = "jira"
    elif args.page_id and not connector:
        connector = "confluence"
    elif not connector and file_key:
        connector = "figma"

    body = ""
    if args.text_file is not None:
        tf = Path(args.text_file)
        if not tf.is_file():
            print(f"FAIL design_unit save text file not found: {tf}", file=sys.stderr)
            return 2
        body = tf.read_text(encoding="utf-8")
    elif args.text is not None:
        body = args.text

    img_bytes = None
    img_ext = ".png"
    if args.image:
        img_p = Path(args.image)
        if not img_p.is_file():
            print(f"FAIL design_unit save image not found: {img_p}", file=sys.stderr)
            return 2
        img_bytes = img_p.read_bytes()
        img_ext = img_p.suffix

    try:
        ctx = load_kb_context(args.kb, sources="verify")
        src_dir = resolve_source_dir(ctx.fs, ctx.codec, str(ctx.kb_dir), str(ctx.dump_dir), args.source)
        cfg, cfg_errs = load_effective_kag_config(
            ctx.fs, str(ROOT / "kag.yaml"), str(ctx.kb_dir / "kag.yaml")
        )
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit save {exc}", file=sys.stderr)
        return 1
    if cfg_errs:
        for e in cfg_errs:
            print(f"FAIL design_unit config {e}", file=sys.stderr)
        return 2

    res = save_unit(
        ctx.fs,
        make_asset_cache(),
        source_name=args.source,
        source_dir=src_dir,
        unit_id=args.unit_id,
        title=args.title,
        unit_kind=args.unit_kind,
        version=args.version,
        connector=connector,
        origin_url=origin_url,
        file_key=file_key,
        node_id=node_id,
        page_id=args.page_id or "",
        ticket_key=args.ticket_key or "",
        ticket_status=args.ticket_status or "",
        parent_unit_id=args.parent_unit_id or "",
        keywords=args.keywords,
        body=body,
        image_bytes=img_bytes,
        image_ext=img_ext,
        max_px=args.max_px,
        cfg=cfg,
        tells_of_others=_tells_of_others(ctx),
    )
    if not res.ok:
        report_refused(res.refused)
        print(f"FAIL design_unit save {res.message}", file=sys.stderr)
        return res.exit_code
    print(f"ok design_unit save {res.message}")
    return 0


def _cmd_import_dir(args: argparse.Namespace) -> int:
    export_dir = Path(args.export_dir)
    if not export_dir.is_dir():
        print(f"FAIL design_unit import-dir directory not found: {export_dir}", file=sys.stderr)
        return 1

    bundle_dirs = sorted(p for p in export_dir.iterdir() if p.is_dir() and (p / "doc.md").is_file())
    images = sorted(p for p in export_dir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_IMAGE_EXTS)
    if not bundle_dirs and not images:
        print("FAIL design_unit import-dir empty input", file=sys.stderr)
        return 1

    manifest_units: dict[str, dict[str, Any]] = {}
    manifest_path = export_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("units"), dict):
                manifest_units = {str(k): v for k, v in loaded["units"].items() if isinstance(v, dict)}
        except ValueError as exc:
            print(f"FAIL design_unit import-dir invalid manifest.json: {exc}", file=sys.stderr)
            return 2

    try:
        ctx = load_kb_context(args.kb, sources="verify")
        src_dir = resolve_source_dir(ctx.fs, ctx.codec, str(ctx.kb_dir), str(ctx.dump_dir), args.source)
        cfg, cfg_errs = load_effective_kag_config(
            ctx.fs, str(ROOT / "kag.yaml"), str(ctx.kb_dir / "kag.yaml")
        )
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit import-dir {exc}", file=sys.stderr)
        return 1
    if cfg_errs:
        for e in cfg_errs:
            print(f"FAIL design_unit config {e}", file=sys.stderr)
        return 2

    cache = make_asset_cache()
    tells_of_others = _tells_of_others(ctx)
    imported = 0
    refused: list[Any] = []

    for bdir in bundle_dirs:
        meta: dict[str, Any] = {}
        mp = bdir / "meta.json"
        if mp.is_file():
            meta = json.loads(mp.read_text(encoding="utf-8"))
        body = (bdir / "doc.md").read_text(encoding="utf-8")
        # Preserve explicit meta.json["images"] order; else ensure `image.*` precedes `image-1.*`.
        meta_imgs = meta.get("images")
        imgs: list[Path] = []
        if isinstance(meta_imgs, list) and meta_imgs:
            for entry in meta_imgs:
                fname = str(entry).strip()
                if not fname or "/" in fname or "\\" in fname or ".." in fname:
                    print(f"FAIL design_unit import-dir unsafe image filename in {bdir.name}/meta.json: {fname!r}", file=sys.stderr)
                    return 2
                cand = bdir / fname
                if cand.is_file() and cand.suffix.lower() in ALLOWED_IMAGE_EXTS:
                    imgs.append(cand)
        if not imgs:
            imgs = sorted(
                (p for p in bdir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_IMAGE_EXTS),
                key=lambda p: (0 if p.stem == "image" else 1, p.name),
            )
        img_bytes = imgs[0].read_bytes() if imgs else None
        img_ext = imgs[0].suffix if imgs else ".png"
        extra_imgs = tuple((p.read_bytes(), p.suffix) for p in imgs[1:])
        unit_id = str(meta.get("unit_id") or bdir.name)
        res = save_unit(
            ctx.fs,
            cache,
            source_name=args.source,
            source_dir=src_dir,
            unit_id=unit_id,
            title=str(meta.get("title") or unit_id),
            unit_kind=str(meta.get("unit_kind") or args.unit_kind),
            version=str(meta.get("version") or args.version),
            connector=str(meta.get("connector") or "local"),
            origin_url=str(meta.get("origin_url") or ""),
            file_key=str(meta.get("file_key") or ""),
            node_id=str(meta.get("node_id") or ""),
            page_id=str(meta.get("page_id") or ""),
            ticket_key=str(meta.get("ticket_key") or ""),
            ticket_status=str(meta.get("ticket_status") or ""),
            parent_unit_id=str(meta.get("parent_unit_id") or ""),
            keywords=meta.get("keywords") or (),
            body=body,
            image_bytes=img_bytes,
            image_ext=img_ext,
            extra_images=extra_imgs,
            max_px=args.max_px,
            cfg=cfg,
            tells_of_others=tells_of_others,
        )
        if res.refused:
            refused.extend(res.refused)
            continue
        if not res.ok:
            print(f"FAIL design_unit import-dir {bdir.name}: {res.message}", file=sys.stderr)
            return res.exit_code
        imported += 1

    for img_path in images:
        stem = img_path.stem
        meta = manifest_units.get(stem, {})
        body = str(meta.get("body") or "")
        for side_ext in (".md", ".txt"):
            sc = export_dir / f"{stem}{side_ext}"
            if sc.is_file():
                body = sc.read_text(encoding="utf-8")
                break
        unit_id = str(meta.get("unit_id") or stem)
        res = save_unit(
            ctx.fs,
            cache,
            source_name=args.source,
            source_dir=src_dir,
            unit_id=unit_id,
            title=str(meta.get("title") or unit_id.replace("-", " ").replace("_", " ")),
            unit_kind=str(meta.get("unit_kind") or args.unit_kind),
            version=str(meta.get("version") or args.version),
            connector=str(meta.get("connector") or ("figma" if meta.get("file_key") else "local")),
            origin_url=str(meta.get("origin_url") or ""),
            file_key=str(meta.get("file_key") or ""),
            node_id=str(meta.get("node_id") or ""),
            page_id=str(meta.get("page_id") or ""),
            ticket_key=str(meta.get("ticket_key") or ""),
            ticket_status=str(meta.get("ticket_status") or ""),
            parent_unit_id=str(meta.get("parent_unit_id") or ""),
            keywords=meta.get("keywords") or (),
            body=body,
            image_bytes=img_path.read_bytes(),
            image_ext=img_path.suffix,
            max_px=args.max_px,
            cfg=cfg,
            tells_of_others=tells_of_others,
        )
        if res.refused:
            refused.extend(res.refused)
            continue
        if not res.ok:
            print(f"FAIL design_unit import-dir {stem}: {res.message}", file=sys.stderr)
            return res.exit_code
        imported += 1

    status = "FAIL" if refused else "ok"
    print(f"{status} design_unit import-dir imported={imported} refused={len(refused)}")
    return report_refused(refused)


def _cmd_export_bundle(args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb)
        src_dir = Path(resolve_source_dir(ctx.fs, ctx.codec, str(ctx.kb_dir), str(ctx.dump_dir), args.source))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit export-bundle {exc}", file=sys.stderr)
        return 1

    unit_files = sorted(inside(src_dir, src_dir.rglob("*.unit.md")))
    if args.unit_id:
        try:
            want = sanitize_unit_slug(args.unit_id)
        except ValueError as exc:
            print(f"FAIL design_unit export-bundle {exc}", file=sys.stderr)
            return 2
        unit_files = [p for p in unit_files if p.name == f"{want}.unit.md"]
    if not unit_files:
        print("FAIL design_unit export-bundle empty input", file=sys.stderr)
        return 1

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    cache = make_asset_cache()
    exported = 0

    for ufile in unit_files:
        spec = parse_unit_markdown(ufile.read_text(encoding="utf-8"), fallback_unit_id=ufile.stem)
        slug = sanitize_unit_slug(spec.unit_id)
        bdir = out_root / slug
        refuse_link_out(out_root, bdir)
        bdir.mkdir(parents=True, exist_ok=True)
        write_unit(bdir, "doc.md", spec.body.rstrip() + "\n" if spec.body else "")
        copied_images: list[str] = []
        for idx, rel in enumerate([spec.cached_image_rel, *spec.extra_images]):
            copied = cache.copy_to(rel, str(bdir), "image" if idx == 0 else f"image-{idx}")
            if copied:
                copied_images.append(copied)
        meta = {
            "unit_id": spec.unit_id,
            "title": spec.title,
            "unit_kind": spec.unit_kind,
            "version": spec.version,
            "connector": spec.connector,
            "origin_url": spec.origin_url,
            "file_key": spec.file_key,
            "node_id": spec.node_id,
            "page_id": spec.page_id,
            "ticket_key": spec.ticket_key,
            "ticket_status": spec.ticket_status,
            "parent_unit_id": spec.parent_unit_id,
            "image_sha256": spec.image_sha256,
            "image_width": spec.image_width,
            "image_height": spec.image_height,
            "images": copied_images,
            "keywords": list(spec.keywords),
        }
        write_unit(bdir, "meta.json", json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        exported += 1

    print(f"ok design_unit export-bundle exported={exported} out={out_root}")
    return 0


@closes_snapshots("design_unit")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Manage unit-level Figma/Confluence/Jira images (external cache) and .unit.md bundles."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_url = sub.add_parser("parse-url", help="Parse a Figma URL into file_key and node_id JSON.")
    p_url.add_argument("url", help="Figma design/file/board/proto URL")

    p_status = sub.add_parser("status", help="Check whether a unit is missing, unchanged, or stale.")
    add_kb_option(p_status)
    p_status.add_argument("--source", required=True, help="Registered source name")
    p_status.add_argument("--unit-id", required=True, help="Unit identifier")
    p_status.add_argument("--version", default=None, help="Expected version")
    p_status.add_argument("--image", default=None, help="Optional candidate image path")

    p_save = sub.add_parser("save", help="Validate, externally cache image, and write .unit.md spec.")
    add_kb_option(p_save)
    p_save.add_argument("--source", required=True, help="Registered source name")
    p_save.add_argument("--unit-id", required=True, help="Unit identifier")
    p_save.add_argument("--title", required=True, help="Human-readable unit title")
    p_save.add_argument("--unit-kind", default="screen", help="screen | component | section | page | ticket")
    p_save.add_argument("--connector", default="", help="figma | confluence | jira | local")
    p_save.add_argument("--origin-url", default="", help="Mandatory source link for figma/confluence/jira")
    p_save.add_argument("--url", default=None, help="Optional Figma URL to extract file_key/node_id/origin_url")
    p_save.add_argument("--file-key", default=None, help="Optional Figma file key")
    p_save.add_argument("--node-id", default=None, help="Optional Figma node id")
    p_save.add_argument("--page-id", default=None, help="Optional Confluence page id")
    p_save.add_argument("--ticket-key", default=None, help="Optional Jira ticket key (e.g. PROJ-101)")
    p_save.add_argument("--ticket-status", default=None, help="Optional Jira status (e.g. In Review)")
    p_save.add_argument("--version", default="v1", help="Version identifier")
    p_save.add_argument("--parent-unit-id", default=None, help="Optional parent unit id")
    p_save.add_argument("--image", default=None, help="Optional per-unit screenshot path")
    p_save.add_argument("--keywords", default="", help="Optional comma-separated keywords")
    p_save.add_argument("--text", default=None, help="Specification body text")
    p_save.add_argument("--text-file", default=None, help="Path to specification body text file")
    p_save.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit width/height px")

    p_imp = sub.add_parser("import-dir", help="Batch-import image+doc bundles or flat exported images.")
    p_imp.add_argument("export_dir", help="Directory containing <unit>/doc.md+images or flat per-unit images")
    add_kb_option(p_imp)
    p_imp.add_argument("--source", required=True, help="Registered source name")
    p_imp.add_argument("--unit-kind", default="screen", help="Default unit kind")
    p_imp.add_argument("--version", default="v1", help="Default version identifier")
    p_imp.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit width/height px")

    p_exp = sub.add_parser("export-bundle", help="Export .unit.md units and cached images as portable bundles.")
    add_kb_option(p_exp)
    p_exp.add_argument("--source", required=True, help="Registered source name")
    p_exp.add_argument("--out", required=True, help="Output bundle root directory")
    p_exp.add_argument("--unit-id", default=None, help="Optional single unit ID to export")

    p_lint = sub.add_parser("lint", help="Validate all .unit.md files against kag.yaml conventions and origin_url rules.")
    add_kb_option(p_lint)
    p_lint.add_argument("--source", default=None, help="Optional source name filter")
    p_lint.add_argument("--strict", action="store_true", help="Require configured template H2 sections")

    args = parser.parse_args(argv)
    if args.cmd == "parse-url":
        return _cmd_parse_url(args)
    if args.cmd == "status":
        return _cmd_status(args)
    if args.cmd == "save":
        return _cmd_save(args)
    if args.cmd == "import-dir":
        return _cmd_import_dir(args)
    if args.cmd == "export-bundle":
        return _cmd_export_bundle(args)
    if args.cmd == "lint":
        try:
            ctx = load_kb_context(args.kb)
            cfg, cfg_errs = load_effective_kag_config(
                ctx.fs, str(ROOT / "kag.yaml"), str(ctx.kb_dir / "kag.yaml")
            )
            if cfg_errs:
                for e in cfg_errs:
                    print(f"FAIL design_unit config {e}", file=sys.stderr)
                return 2
            res = lint_kb_units(
                ctx.fs,
                ctx.codec,
                str(ctx.kb_dir),
                str(ctx.dump_dir),
                cfg,
                source_name=args.source,
                strict=args.strict,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL design_unit lint {exc}", file=sys.stderr)
            return 1
        print(json.dumps(res.data, ensure_ascii=False, indent=2))
        return res.exit_code
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
