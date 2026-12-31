"""Generate or verify the three package manifests for an Gungye Wiki release."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("packaging", packages=True)

from gungye_wiki.domain.packaging_manifests import Asset, manifests  # noqa: E402
from scripts._output import plain_output  # noqa: E402


def _options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "validate"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--brew-url", required=True)
    parser.add_argument("--brew-sha256", required=True)
    parser.add_argument("--sha256sums", required=True, type=Path)
    parser.add_argument("--windows-url", required=True, help="portable EXE or ZIP with the executable at its root")
    parser.add_argument("--windows-sha256", required=True)
    parser.add_argument("--windows-arch", choices=("x64", "arm64", "x86"), default="x64")
    parser.add_argument("--windows-exe", default="gye.exe")
    parser.add_argument("--directory", required=True, type=Path)
    return parser


@plain_output()
def main(argv: list[str] | None = None) -> int:
    args = _options().parse_args(argv)
    try:
        files = manifests(
            args.version, Asset(args.brew_url, args.brew_sha256), Asset(args.windows_url, args.windows_sha256),
            args.sha256sums.read_text(encoding="utf-8"), args.windows_arch, args.windows_exe,
        )
        if args.action == "generate":
            for name in files:
                target = args.directory / name
                if target.exists() or target.is_symlink():
                    raise FileExistsError(target)
        for name, content in files.items():
            target = args.directory / name
            if args.action == "validate":
                if target.read_bytes() != content.encode("utf-8"):
                    raise ValueError(f"{name} does not match the release inputs")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("x", encoding="utf-8", newline="") as out:
                    out.write(content)
            print(name)
    except (OSError, ValueError) as exc:
        print(f"FAIL packaging {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
