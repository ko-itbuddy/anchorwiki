"""Run one part of the test files: `python tests/shard.py 2/4` (CI).

Every tests/test_*.py is listed from the disk, so a new file is always in one part.
Files are dealt slowest first to the part with the least to do. shard_seconds.json holds what each
file took on Windows (2026-12-23; test_id_migration, test_map_write and test_review_fixes are estimates
after they became cheaper); for a file that is not in it, its size stands in. Every run prints the seconds
of its files: copy them from the log of the four Windows jobs when the parts have drifted apart.
"""
from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent


SECONDS = "shard_seconds.json"
BYTES_PER_SECOND = 275  # over all files in the run of 2026-12-23


def weight(path: Path, measured: dict[str, float]) -> float:
    if path.stem in measured:
        return measured[path.stem]
    # The same on a CRLF checkout.
    return len(path.read_bytes().replace(b"\r\n", b"\n")) / BYTES_PER_SECOND


def split(total: int, tests_dir: Path = TESTS) -> list[list[str]]:
    """Module names of each of the `total` parts."""
    table = tests_dir / SECONDS
    measured = json.loads(table.read_text(encoding="utf-8")) if table.is_file() else {}
    parts: list[list[str]] = [[] for _ in range(total)]
    loads = [0.0] * total
    for seconds, name in sorted((-weight(p, measured), p.stem) for p in tests_dir.glob("test_*.py")):
        lightest = loads.index(min(loads))
        parts[lightest].append(name)
        loads[lightest] -= seconds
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
