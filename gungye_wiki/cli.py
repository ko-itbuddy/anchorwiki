"""Console script for the installed Python distribution."""

import argparse
import sys
import sysconfig
from pathlib import Path

from scripts.gye import _start, retire_legacy_setup


def _in_site_packages() -> bool:
    here = Path(__file__).resolve()
    return any(
        here.is_relative_to(Path(path).resolve())
        for key in ("purelib", "platlib") if (path := sysconfig.get_path(key))
    )


def _setup(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="gye setup", description="Verify the package-installed gye launcher and retire any legacy anc shim."
    )
    parser.add_argument("--remove", action="store_true", help="show how to uninstall a package-managed gye launcher")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    launcher = Path(sys.argv[0]).absolute()
    if args.remove:
        print(
            f"FAIL gye was installed as a Python package ({launcher}); remove it with your package installer "
            "(for example: uv tool uninstall gungye-wiki or pipx uninstall gungye-wiki)",
            file=sys.stderr,
        )
        return 1
    print(f"ok gye is installed at {launcher}")
    return retire_legacy_setup()


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["setup"] and _in_site_packages():
        return _setup(args[1:])
    return _start(args)
