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

from kagkit.adapters.cache._paths import default_cache_dir  # noqa: E402
from kagkit.adapters.cache.former_files import clear_former_files  # noqa: E402
from kagkit.adapters.cache.kept_copies import KeptCopies  # noqa: E402
from kagkit.adapters.evidence.design_adapter import DesignImageCache  # noqa: E402
from kagkit.application.cache_uc import cache_stats, prune_cache_for_kb, purge_cache  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_cache, make_evidence_adapters  # noqa: E402


@closes_snapshots("cache")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect, prune, or purge the local source cache.")
    parser.add_argument("action", choices=["stats", "prune", "purge"])
    add_kb_option(parser, required=False, reads=True)
    parser.add_argument("--cap", type=int, default=None, help="Cache cap in bytes")
    args = parser.parse_args(argv)

    cache_name = "sqlite-cache"
    ctx = None
    kb_toml = Path(args.kb) / "kb.toml"
    if kb_toml.is_file():
        try:
            ctx = load_kb_context(args.kb, sources="read" if args.action == "prune" else "skip")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL cache {exc}", file=sys.stderr)
            return 1
        cache_name = ctx.cfg.cache

    cache = make_cache(cache_name, cap_bytes=args.cap)

    if args.action == "stats":
        print(json.dumps(cache_stats(cache), ensure_ascii=False, sort_keys=True))
        return 0

    if args.action == "purge":
        removed = purge_cache(cache) + DesignImageCache().purge()
        base = default_cache_dir()
        if left := KeptCopies(base, ctx.kb_dir).clear_former() if ctx else [str(path) for path in clear_former_files(base, None)]:
            print(f"FAIL cache purge removed={removed}, but could not empty {' and '.join(left)}: end the programs that use it and run this again", file=sys.stderr)
            return 1
        print(f"ok cache purge removed={removed}; the files of version 0.8.3 are empty too")
        return 0

    if args.action == "prune":
        if ctx is None:
            print(f"FAIL cache prune kb.toml not found at {kb_toml}", file=sys.stderr)
            return 1
        pruned = prune_cache_for_kb(
            cache,
            ctx.fs,
            ctx.codec,
            make_evidence_adapters(ctx.kb_dir),
            kb_dir=str(ctx.kb_dir),
            dump_dir=str(ctx.dump_dir),
        )
        print(f"ok cache prune removed={pruned}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
