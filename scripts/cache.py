"""CLI: uv run scripts/cache.py stats|prune|purge [--kb DIR] [--cap BYTES]

purge empties the kept excerpts and images, those of version 0.8.3 too, which fills them again when it needs them."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("cache", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.cache.former_files import clear_former_files  # noqa: E402
from gungye_wiki.adapters.cache.kept_copies import ASSETS, KeptCopies  # noqa: E402
from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache  # noqa: E402
from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache  # noqa: E402
from gungye_wiki.adapters.cache.view_cache import prune_views, view_stats  # noqa: E402
from gungye_wiki.adapters.codec.document_cache import document_cache_stats, purge_document_caches  # noqa: E402
from gungye_wiki.adapters.evidence.design_adapter import DesignImageCache  # noqa: E402
from gungye_wiki.application.cache_uc import cache_stats, prune_cache_for_kb, purge_cache  # noqa: E402
from gungye_wiki.domain.redaction import mask_output  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_cache, make_evidence_adapters  # noqa: E402


@closes_snapshots("cache")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect the source cache and saved views, prune unused copies, or purge source copies.",
        epilog="GUNGYE_WIKI_CACHE_DIR sets the cache location, including its views directory.")
    parser.add_argument("action", choices=["stats", "prune", "purge"])
    add_kb_option(parser, required=False, reads=True, preview=True)
    parser.add_argument("--cap", type=int, default=None, help="Cache cap in bytes")
    args = parser.parse_args(argv)

    cache_name = "sqlite-cache"
    ctx = None
    kb = args.kb if args.action == "prune" else args.kb or "kb"
    if kb is not None and (Path(kb) / "kb.toml").is_file():
        try:
            ctx = load_kb_context(kb, sources="read" if args.action == "prune" else "skip")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL cache {exc}", file=sys.stderr)
            return 1
        cache_name = ctx.cfg.cache

    base = default_cache_dir()
    views_base = base / "views"
    if args.action == "stats":
        cache = make_cache(cache_name, cap_bytes=args.cap)
        data = {
            **cache_stats(cache),
            "views": view_stats(views_base),
            "assets": {"roblox": RobloxAssetCache(base).stats(), "unity": UnityAssetCache(base).stats()},
            "documents": document_cache_stats(views_base),
        }
        print(mask_output(json.dumps(data, ensure_ascii=False, sort_keys=True)))
        return 0

    if args.action == "purge":
        cache = make_cache(cache_name, cap_bytes=args.cap)
        removed = purge_cache(cache) + DesignImageCache().purge()
        removed += purge_document_caches(views_base)
        left = KeptCopies(base, ctx.kb_dir).clear_former() if ctx else [str(path) for path in clear_former_files(base, None)]
        assets = (RobloxAssetCache(base), UnityAssetCache(base))
        results = [asset.clear() for asset in assets]
        removed += sum(count for count, _ in results)
        if not all(ok for _, ok in results):
            left.append(ASSETS)
        if left:
            print(f"FAIL cache purge removed={removed}, but could not empty {' and '.join(left)}: end the programs that use it and run this again", file=sys.stderr)
            return 1
        print(f"ok cache purge removed={removed}; the files of version 0.8.3 are empty too")
        return 0

    if args.action == "prune":
        views, failed = prune_views(views_base, _show_orphans)
        pruned = 0 if ctx is None else prune_cache_for_kb(
            make_cache(cache_name, cap_bytes=args.cap),
            ctx.fs,
            ctx.codec,
            make_evidence_adapters(ctx.kb_dir),
            kb_dir=str(ctx.kb_dir),
            dump_dir=str(ctx.dump_dir),
        )
        if failed:
            print(f"FAIL cache prune could not remove {len(failed)} orphan views", file=sys.stderr)
            return 1
        print(f"ok cache prune removed={pruned} orphan_views_removed={views}")
        return 0

    return 2


def _show_orphans(owners: list[Path]) -> None:
    for owner in owners:
        print(mask_output(f"orphan view: {json.dumps(str(owner), ensure_ascii=False)}"), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
