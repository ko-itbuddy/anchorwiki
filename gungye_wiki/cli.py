"""Console script for the installed Python distribution."""

import sys
import sysconfig
from pathlib import Path

from scripts.gye import _start


def main() -> int:
    args = sys.argv[1:]
    if args == ["setup"] and Path(__file__).resolve().is_relative_to(Path(sysconfig.get_path("purelib")).resolve()):
        # The installer already placed a launcher that uses this Python environment.
        print(f"ok gye is installed at {Path(sys.argv[0]).absolute()}")
        return 0
    return _start(args)
