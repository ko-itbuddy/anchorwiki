"""CLI: uv run scripts/pack.py new NAME | lint PATH"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("pack")  # before an import that such a Python cannot do

from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from kagkit.application.pack_service import create_pack, lint_pack_at, pack_warnings_at  # noqa: E402


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create or lint a domain pack.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Scaffold a new domain pack")
    p_new.add_argument("name", help="Pack name (e.g. my-domain)")
    p_new.add_argument("--dest", default=None, help="Destination directory (default: packs/<name>)")

    p_lint = sub.add_parser("lint", help="Lint a domain pack")
    p_lint.add_argument("path", help="Path to pack directory")

    args = parser.parse_args(argv)
    loader = TomlPackLoader()

    if args.cmd == "new":
        dest = args.dest or str(ROOT / "packs" / args.name)
        try:
            create_pack(loader, args.name, dest)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL pack new {exc}", file=sys.stderr)
            return 1
        print(f"ok pack new {dest}")
        return 0

    if args.cmd == "lint":
        ok, errors = lint_pack_at(loader, args.path)
        if not ok:
            for err in errors:
                print(f"FAIL pack lint {err}")
            return 1
        for warning in pack_warnings_at(loader, args.path):
            print(f"WARN pack lint {warning}")
        print(f"ok pack lint {args.path}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
