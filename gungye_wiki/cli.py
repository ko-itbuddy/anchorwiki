"""Console script for the installed Python distribution."""

import argparse
import sys
from pathlib import Path

from gungye_wiki.adapters.parser_packages import is_installed_wheel
from scripts.gye import _set_bytecode_cache, _start, retire_legacy_setup

ROOT = Path(__file__).resolve().parents[1]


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
            "(for example: uv tool uninstall gungye-wiki, pipx uninstall gungye-wiki, or pip uninstall gungye-wiki)",
            file=sys.stderr,
        )
        return 1
    print(f"ok installed launcher {launcher}")
    return retire_legacy_setup()


def main() -> int:
    _set_bytecode_cache()
    args = sys.argv[1:]
    if args[:1] == ["setup"] and is_installed_wheel(ROOT):
        return _setup(args[1:])
    return _start(args)
