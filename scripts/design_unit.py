"""CLI: uv run scripts/design_unit.py parse-url|status|save|import-dir|export-bundle ...

Stores unit-level UI/Figma/Confluence screenshots strictly in the external cache
(`$KAG_CACHE_DIR/design-units/` or `~/.cache/kag-harness/design-units/`) with
`0700`/`0600` permissions, and writes lightweight `.unit.md` specs with relative
cache pointers and keyword metadata into the registered source directory.

Portable image+document bundles use `<bundle_dir>/<unit_slug>/doc.md`,
`<unit_slug>/meta.json`, and `<unit_slug>/*.{png,jpg,jpeg,webp,svg}`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.evidence.design_adapter import DesignImageCache  # noqa: E402
from kagkit.domain.cache_policy import has_secret_content  # noqa: E402
from kagkit.domain.design_unit import (  # noqa: E402
    ALLOWED_IMAGE_EXTS,
    MAX_UNIT_DIMENSION_PX,
    VALID_UNIT_KINDS,
    DesignUnitSpec,
    normalize_keywords,
    parse_figma_url,
    parse_unit_markdown,
    render_unit_markdown,
    sanitize_unit_slug,
)
from scripts._wiring import load_kb_context  # noqa: E402


def _resolve_source_dir(kb_arg: str, source_name: str) -> Path:
    ctx = load_kb_context(kb_arg)
    rows = ctx.codec.read(str(ctx.dump_dir))
    for raw in rows.table("source"):
        if str(raw["name"]) == source_name:
            loc = str(raw["location"])
            return Path(ctx.fs.resolve_path(str(ctx.kb_dir), loc))
    raise KeyError(f"source not registered in KB: {source_name!r}")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        unit_slug = sanitize_unit_slug(args.unit_id)
    except ValueError as exc:
        print(f"FAIL design_unit status {exc}", file=sys.stderr)
        return 2
    try:
        src_dir = _resolve_source_dir(args.kb, args.source)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit status {exc}", file=sys.stderr)
        return 1

    unit_file = src_dir / f"{unit_slug}.unit.md"
    if not unit_file.is_file():
        print(
            json.dumps(
                {
                    "status": "missing",
                    "unit_file": f"{unit_slug}.unit.md",
                    "version": "",
                    "image_sha256": "",
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0

    spec = parse_unit_markdown(unit_file.read_text(encoding="utf-8"), fallback_unit_id=args.unit_id)
    stale = False
    if args.version and spec.version != args.version:
        stale = True
    if args.image:
        img_path = Path(args.image)
        if not img_path.is_file():
            print(f"FAIL design_unit status image not found: {img_path}", file=sys.stderr)
            return 2
        if _sha256_file(img_path) != spec.image_sha256:
            stale = True

    print(
        json.dumps(
            {
                "status": "stale" if stale else "unchanged",
                "unit_file": unit_file.name,
                "version": spec.version,
                "image_sha256": spec.image_sha256,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


def _cmd_save(args: argparse.Namespace) -> int:
    if args.unit_kind not in VALID_UNIT_KINDS:
        print(
            f"FAIL design_unit save invalid --unit-kind: {args.unit_kind!r}",
            file=sys.stderr,
        )
        return 2
    if args.text is not None and args.text_file is not None:
        print("FAIL design_unit save cannot specify both --text and --text-file", file=sys.stderr)
        return 2
    if args.max_px < 1:
        print("FAIL design_unit save --max-px must be >= 1", file=sys.stderr)
        return 2

    file_key = args.file_key or ""
    node_id = args.node_id or ""
    connector = (args.connector or "").strip()
    if args.url:
        try:
            url_info = parse_figma_url(args.url)
        except ValueError as exc:
            print(f"FAIL design_unit save {exc}", file=sys.stderr)
            return 2
        file_key = file_key or str(url_info["file_key"])
        node_id = node_id or str(url_info["node_id"])
        connector = connector or "figma"
    elif args.page_id and not connector:
        connector = "confluence"
    elif not connector and file_key:
        connector = "figma"

    try:
        unit_slug = sanitize_unit_slug(args.unit_id)
    except ValueError as exc:
        print(f"FAIL design_unit save {exc}", file=sys.stderr)
        return 2

    body = ""
    if args.text_file is not None:
        tf = Path(args.text_file)
        if not tf.is_file():
            print(f"FAIL design_unit save text file not found: {tf}", file=sys.stderr)
            return 2
        body = tf.read_text(encoding="utf-8")
    elif args.text is not None:
        body = args.text

    if has_secret_content(f"{args.title}\n{body}"):
        print("FAIL design_unit save refused_secret", file=sys.stderr)
        return 1

    try:
        src_dir = _resolve_source_dir(args.kb, args.source)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit save {exc}", file=sys.stderr)
        return 1

    cached_rel = ""
    img_sha = ""
    width = 0
    height = 0
    if args.image:
        img_path = Path(args.image)
        if not img_path.is_file():
            print(f"FAIL design_unit save image not found: {img_path}", file=sys.stderr)
            return 1
        try:
            data = img_path.read_bytes()
            cached_rel, img_sha, width, height = DesignImageCache().store_image(
                args.source,
                args.unit_id,
                data,
                img_path.suffix,
                version=args.version,
                max_px=args.max_px,
            )
        except (ValueError, OSError) as exc:
            print(f"FAIL design_unit save {exc}", file=sys.stderr)
            return 1

    spec = DesignUnitSpec(
        unit_id=args.unit_id.strip(),
        title=args.title.strip(),
        unit_kind=args.unit_kind,
        version=(args.version or "v1").strip(),
        connector=connector,
        file_key=file_key.strip(),
        node_id=node_id.strip(),
        page_id=(args.page_id or "").strip(),
        parent_unit_id=(args.parent_unit_id or "").strip(),
        image_sha256=img_sha,
        image_width=width,
        image_height=height,
        cached_image_rel=cached_rel,
        keywords=normalize_keywords(args.keywords),
        body=body,
    )
    rendered = render_unit_markdown(spec)
    src_dir.mkdir(parents=True, exist_ok=True)
    unit_path = src_dir / f"{unit_slug}.unit.md"
    unit_path.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"ok design_unit save unit={spec.unit_id} file={unit_path.name}")
    return 0


def _import_bundle_subdir(
    bundle_dir: Path,
    *,
    source: str,
    src_dir: Path,
    default_kind: str,
    default_version: str,
    max_px: int,
    cache: DesignImageCache,
) -> tuple[bool, int, str]:
    meta: dict[str, Any] = {}
    meta_path = bundle_dir / "meta.json"
    if meta_path.is_file():
        loaded = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            meta = loaded
    doc_path = bundle_dir / "doc.md"
    if not doc_path.is_file():
        return False, 2, f"{bundle_dir.name}: missing doc.md"
    body = doc_path.read_text(encoding="utf-8")
    unit_id = str(meta.get("unit_id") or bundle_dir.name).strip()
    title = str(meta.get("title") or unit_id.replace("-", " ").replace("_", " ")).strip()
    unit_kind = str(meta.get("unit_kind") or default_kind).strip()
    if unit_kind not in VALID_UNIT_KINDS:
        return False, 2, f"{bundle_dir.name}: invalid unit_kind {unit_kind!r}"
    version = str(meta.get("version") or default_version or "v1").strip()
    keywords = normalize_keywords(meta.get("keywords"))
    if has_secret_content(f"{title}\n{body}"):
        return False, 1, f"refused_secret ({bundle_dir.name})"

    imgs = sorted(
        p for p in bundle_dir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_IMAGE_EXTS
    )
    cached_rel = ""
    img_sha = ""
    width = 0
    height = 0
    extra_rels: list[str] = []
    for idx, img_path in enumerate(imgs):
        data = img_path.read_bytes()
        rel, sha, w, h = cache.store_image(
            source,
            unit_id if idx == 0 else f"{unit_id}-{idx}",
            data,
            img_path.suffix,
            version=version,
            max_px=max_px,
        )
        if idx == 0:
            cached_rel, img_sha, width, height = rel, sha, w, h
        else:
            extra_rels.append(rel)

    unit_slug = sanitize_unit_slug(unit_id)
    spec = DesignUnitSpec(
        unit_id=unit_id,
        title=title,
        unit_kind=unit_kind,
        version=version,
        connector=str(meta.get("connector") or "local").strip(),
        file_key=str(meta.get("file_key") or "").strip(),
        node_id=str(meta.get("node_id") or "").strip(),
        page_id=str(meta.get("page_id") or "").strip(),
        parent_unit_id=str(meta.get("parent_unit_id") or "").strip(),
        image_sha256=img_sha,
        image_width=width,
        image_height=height,
        cached_image_rel=cached_rel,
        extra_images=tuple(extra_rels),
        keywords=keywords,
        body=body,
    )
    (src_dir / f"{unit_slug}.unit.md").write_text(
        render_unit_markdown(spec), encoding="utf-8", newline="\n"
    )
    return True, 0, ""


def _cmd_import_dir(args: argparse.Namespace) -> int:
    if args.unit_kind not in VALID_UNIT_KINDS:
        print(
            f"FAIL design_unit import-dir invalid --unit-kind: {args.unit_kind!r}",
            file=sys.stderr,
        )
        return 2
    export_dir = Path(args.export_dir)
    if not export_dir.is_dir():
        print(f"FAIL design_unit import-dir directory not found: {export_dir}", file=sys.stderr)
        return 1

    bundle_dirs = sorted(
        p for p in export_dir.iterdir() if p.is_dir() and (p / "doc.md").is_file()
    )
    images = sorted(
        p for p in export_dir.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_IMAGE_EXTS
    )
    if not bundle_dirs and not images:
        print("FAIL design_unit import-dir empty input", file=sys.stderr)
        return 1

    manifest_units: dict[str, dict[str, Any]] = {}
    manifest_path = export_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("units"), dict):
                manifest_units = {
                    str(k): v for k, v in loaded["units"].items() if isinstance(v, dict)
                }
        except ValueError as exc:
            print(f"FAIL design_unit import-dir invalid manifest.json: {exc}", file=sys.stderr)
            return 2

    try:
        src_dir = _resolve_source_dir(args.kb, args.source)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit import-dir {exc}", file=sys.stderr)
        return 1

    cache = DesignImageCache()
    src_dir.mkdir(parents=True, exist_ok=True)
    imported = 0

    for bdir in bundle_dirs:
        try:
            ok, rc, err = _import_bundle_subdir(
                bdir,
                source=args.source,
                src_dir=src_dir,
                default_kind=args.unit_kind,
                default_version=args.version,
                max_px=args.max_px,
                cache=cache,
            )
        except (ValueError, OSError) as exc:
            print(f"FAIL design_unit import-dir {bdir.name}: {exc}", file=sys.stderr)
            return 1
        if not ok:
            print(f"FAIL design_unit import-dir {err}", file=sys.stderr)
            return rc
        imported += 1

    for img_path in images:
        stem = img_path.stem
        meta = manifest_units.get(stem, {})
        unit_id = str(meta.get("unit_id") or stem).strip()
        title = str(meta.get("title") or unit_id.replace("-", " ").replace("_", " ")).strip()
        unit_kind = str(meta.get("unit_kind") or args.unit_kind).strip()
        if unit_kind not in VALID_UNIT_KINDS:
            print(
                f"FAIL design_unit import-dir invalid unit_kind {unit_kind!r} for {stem}",
                file=sys.stderr,
            )
            return 2
        version = str(meta.get("version") or args.version or "v1").strip()
        connector = str(meta.get("connector") or ("figma" if meta.get("file_key") else "local")).strip()
        file_key = str(meta.get("file_key") or "").strip()
        node_id = str(meta.get("node_id") or "").strip()
        page_id = str(meta.get("page_id") or "").strip()
        parent_unit_id = str(meta.get("parent_unit_id") or "").strip()
        keywords = normalize_keywords(meta.get("keywords"))

        body = str(meta.get("body") or "")
        for side_ext in (".md", ".txt"):
            sidecar = export_dir / f"{stem}{side_ext}"
            if sidecar.is_file():
                body = sidecar.read_text(encoding="utf-8")
                break

        if has_secret_content(f"{title}\n{body}"):
            print(f"FAIL design_unit import-dir refused_secret ({stem})", file=sys.stderr)
            return 1

        try:
            unit_slug = sanitize_unit_slug(unit_id)
            data = img_path.read_bytes()
            cached_rel, img_sha, width, height = cache.store_image(
                args.source,
                unit_id,
                data,
                img_path.suffix,
                version=version,
                max_px=args.max_px,
            )
        except (ValueError, OSError) as exc:
            print(f"FAIL design_unit import-dir {stem}: {exc}", file=sys.stderr)
            return 1

        spec = DesignUnitSpec(
            unit_id=unit_id,
            title=title,
            unit_kind=unit_kind,
            version=version,
            connector=connector,
            file_key=file_key,
            node_id=node_id,
            page_id=page_id,
            parent_unit_id=parent_unit_id,
            image_sha256=img_sha,
            image_width=width,
            image_height=height,
            cached_image_rel=cached_rel,
            keywords=keywords,
            body=body,
        )
        (src_dir / f"{unit_slug}.unit.md").write_text(
            render_unit_markdown(spec), encoding="utf-8", newline="\n"
        )
        imported += 1

    print(f"ok design_unit import-dir imported={imported}")
    return 0


def _cmd_export_bundle(args: argparse.Namespace) -> int:
    try:
        src_dir = _resolve_source_dir(args.kb, args.source)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL design_unit export-bundle {exc}", file=sys.stderr)
        return 1

    unit_files = sorted(src_dir.rglob("*.unit.md"))
    if args.unit_id:
        want = sanitize_unit_slug(args.unit_id)
        unit_files = [p for p in unit_files if p.name == f"{want}.unit.md"]
    if not unit_files:
        print("FAIL design_unit export-bundle empty input", file=sys.stderr)
        return 1

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    cache = DesignImageCache()
    exported = 0

    for ufile in unit_files:
        spec = parse_unit_markdown(ufile.read_text(encoding="utf-8"), fallback_unit_id=ufile.stem)
        slug = sanitize_unit_slug(spec.unit_id)
        bdir = out_root / slug
        bdir.mkdir(parents=True, exist_ok=True)
        (bdir / "doc.md").write_text(spec.body.rstrip() + "\n" if spec.body else "", encoding="utf-8", newline="\n")
        copied_images: list[str] = []
        for idx, rel in enumerate([spec.cached_image_rel, *spec.extra_images]):
            if not rel:
                continue
            cached_path = cache.resolve(rel)
            if cached_path.is_file():
                ext = cached_path.suffix.lower()
                dest_name = f"image{ext}" if idx == 0 else f"image-{idx}{ext}"
                shutil.copy2(cached_path, bdir / dest_name)
                copied_images.append(dest_name)
        meta = {
            "unit_id": spec.unit_id,
            "title": spec.title,
            "unit_kind": spec.unit_kind,
            "version": spec.version,
            "connector": spec.connector,
            "file_key": spec.file_key,
            "node_id": spec.node_id,
            "page_id": spec.page_id,
            "parent_unit_id": spec.parent_unit_id,
            "image_sha256": spec.image_sha256,
            "image_width": spec.image_width,
            "image_height": spec.image_height,
            "images": copied_images,
            "keywords": list(spec.keywords),
        }
        (bdir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        exported += 1

    print(f"ok design_unit export-bundle exported={exported} out={out_root}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Manage unit-level Figma/Confluence/UI design images (external cache) and .unit.md bundles."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_url = sub.add_parser("parse-url", help="Parse a Figma URL into file_key and node_id JSON.")
    p_url.add_argument("url", help="Figma design/file/board/proto URL")

    p_status = sub.add_parser("status", help="Check whether a design unit is missing, unchanged, or stale.")
    p_status.add_argument("--kb", default="kb", help="KB directory")
    p_status.add_argument("--source", required=True, help="Registered source name")
    p_status.add_argument("--unit-id", required=True, help="Unit identifier")
    p_status.add_argument("--version", default=None, help="Expected design version")
    p_status.add_argument("--image", default=None, help="Optional candidate image path")

    p_save = sub.add_parser("save", help="Validate, externally cache image, and write .unit.md spec.")
    p_save.add_argument("--kb", default="kb", help="KB directory")
    p_save.add_argument("--source", required=True, help="Registered source name")
    p_save.add_argument("--unit-id", required=True, help="Unit identifier")
    p_save.add_argument("--title", required=True, help="Human-readable unit title")
    p_save.add_argument("--unit-kind", default="screen", help="screen | component | section | page")
    p_save.add_argument("--connector", default="", help="Optional connector name (figma | confluence | local)")
    p_save.add_argument("--url", default=None, help="Optional Figma URL to extract file_key/node_id")
    p_save.add_argument("--file-key", default=None, help="Optional Figma file key")
    p_save.add_argument("--node-id", default=None, help="Optional Figma node id")
    p_save.add_argument("--page-id", default=None, help="Optional Confluence page id")
    p_save.add_argument("--version", default="v1", help="Design version identifier")
    p_save.add_argument("--parent-unit-id", default=None, help="Optional parent unit id")
    p_save.add_argument("--image", default=None, help="Optional per-unit screenshot path")
    p_save.add_argument("--keywords", default="", help="Optional comma-separated keywords")
    p_save.add_argument("--text", default=None, help="Specification body text")
    p_save.add_argument("--text-file", default=None, help="Path to specification body text file")
    p_save.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit width/height px")

    p_imp = sub.add_parser("import-dir", help="Batch-import a local folder of image+doc bundles or exported images.")
    p_imp.add_argument("export_dir", help="Directory containing <unit>/doc.md+images or flat per-unit images")
    p_imp.add_argument("--kb", default="kb", help="KB directory")
    p_imp.add_argument("--source", required=True, help="Registered source name")
    p_imp.add_argument("--unit-kind", default="screen", help="Default unit kind (screen|component|section|page)")
    p_imp.add_argument("--version", default="v1", help="Default version identifier")
    p_imp.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit width/height px")

    p_exp = sub.add_parser("export-bundle", help="Export .unit.md units and cached images as portable bundles.")
    p_exp.add_argument("--kb", default="kb", help="KB directory")
    p_exp.add_argument("--source", required=True, help="Registered source name")
    p_exp.add_argument("--out", required=True, help="Output bundle root directory")
    p_exp.add_argument("--unit-id", default=None, help="Optional single unit ID to export")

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
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
