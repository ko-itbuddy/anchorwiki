"""CLI: uv run scripts/init.py --pack packs/<name> [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.clock import SystemClock  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.gateway import init_kb  # noqa: E402
from scripts._wiring import make_codec, resolve_pack_path  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialize a KB directory.")
    parser.add_argument("--pack", required=True, help="Path to domain pack (e.g. packs/code-repo)")
    parser.add_argument("--kb", default="kb", help="KB directory to create/initialize")
    parser.add_argument("--store", default="sqlite", choices=["sqlite"])
    parser.add_argument("--codec", default="sqldump-2", choices=["sqldump-2", "sqldump"])
    parser.add_argument("--cache", default="sqlite-cache", choices=["sqlite-cache", "null"])
    parser.add_argument("--force", action="store_true", help="Empty an existing knowledge base and start over")
    args = parser.parse_args(argv)

    pack_abs = resolve_pack_path(args.pack)
    if not pack_abs.is_dir():
        print(f"FAIL init unknown pack: {args.pack}", file=sys.stderr)
        return 1

    try:
        pack_rel = pack_abs.relative_to(ROOT).as_posix()
    except ValueError:
        pack_rel = str(pack_abs)

    kb_dir = Path(args.kb).resolve()
    fs = LocalFS(ROOT)
    loader = TomlPackLoader()
    codec = make_codec(args.codec)
    clock = SystemClock()
    try:
        init_kb(
            fs,
            loader,
            codec,
            clock,
            kb_dir=str(kb_dir),
            pack_rel=pack_rel,
            pack_abs=str(pack_abs),
            store_name=args.store,
            codec_name=args.codec,
            cache_name=args.cache,
            overwrite=args.force,
        )
    except ValueError as exc:
        print(f"FAIL init {exc}; nothing changed (--force empties it)", file=sys.stderr)
        return 1
    print(f"ok init {kb_dir} pack={pack_rel} store={args.store} codec={args.codec}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
