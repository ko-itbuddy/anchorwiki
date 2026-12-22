"""Run one part of the test files: `python tests/shard.py 2/4` (CI).

Every tests/test_*.py is listed from the disk, so a new file is always in one part.
Files are dealt largest first to the lightest part; size stands in for duration.
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent


def weight(path: Path) -> int:
    # The same on a CRLF checkout.
    return len(path.read_bytes().replace(b"\r\n", b"\n"))


def split(total: int, tests_dir: Path = TESTS) -> list[list[str]]:
    """Module names of each of the `total` parts."""
    parts: list[list[str]] = [[] for _ in range(total)]
    loads = [0] * total
    for size, name in sorted((-weight(p), p.stem) for p in tests_dir.glob("test_*.py")):
        lightest = loads.index(min(loads))
        parts[lightest].append(name)
        loads[lightest] -= size
    return [sorted(part) for part in parts]


class TimedSuite(unittest.TestSuite):
    """One test file, with the seconds it took."""

    seconds = 0.0

    def run(self, result, debug=False):
        start = time.monotonic()
        try:
            return super().run(result, debug)
        finally:
            self.seconds = time.monotonic() - start


def main(argv: list[str], tests_dir: Path = TESTS) -> int:
    try:
        index, total = (int(x) for x in argv[0].split("/"))
    except (IndexError, ValueError):
        index, total = 0, 0
    if not 1 <= index <= total:
        print("usage: python tests/shard.py INDEX/TOTAL (1 <= INDEX <= TOTAL)", file=sys.stderr)
        return 2
    names = split(total, tests_dir)[index - 1]
    # The imports `unittest discover -s tests` allows: `test_x` and `tests.x`.
    for entry in (str(tests_dir.parent), str(tests_dir)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    loader = unittest.TestLoader()
    files = {name: TimedSuite([loader.loadTestsFromName(name)]) for name in names}
    runner = unittest.TextTestRunner(warnings=None if sys.warnoptions else "default")
    result = runner.run(unittest.TestSuite(files.values()))
    for name, suite in sorted(files.items(), key=lambda item: -item[1].seconds):
        print(f"{suite.seconds:8.1f}s {name}", file=sys.stderr)
    print(f"shard {index}/{total}: {len(names)} files, {result.testsRun} tests ran", file=sys.stderr)
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
