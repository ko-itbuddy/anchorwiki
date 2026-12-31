"""Type errors only become fewer: mypy, pinned in the `dev` group, reads gungye_wiki/ and scripts/ once.

`mypy_errors.json` holds how many errors a file has; a file that is not in it has none. More than that fails.
After taking some out: uv run --group dev --extra map --extra ddl tests/test_mypy_errors.py --write"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

KNOWN = Path(__file__).with_name("mypy_errors.json")
# Without one of these mypy is missing or cannot see the types of what is imported, and counts other errors.
NEEDED = ("mypy", "markdown_it", "peewee", "pydantic", "sqlglot", "tree_sitter", "tree_sitter_html", "tree_sitter_java", "tree_sitter_php", "tree_sitter_typescript")


def found() -> dict[str, list[str]]:
    """The errors mypy sees, by file. No cache, so that no earlier run has a say."""
    done = subprocess.run([sys.executable, "-m", "mypy", "--cache-dir", os.devnull, "--output", "json"],
                          cwd=ROOT, capture_output=True, encoding="utf-8")
    if done.returncode not in (0, 1):  # 2: mypy could not read the program, so there is nothing to count
        raise RuntimeError(f"mypy stopped with {done.returncode}: {done.stderr}{done.stdout}"[:3000])
    errors: dict[str, list[str]] = {}
    if done.returncode == 0:  # without an error mypy says so in a sentence, which is no JSON
        return errors
    for row in map(json.loads, done.stdout.splitlines()):
        if row["severity"] == "error":
            errors.setdefault(row["file"].replace("\\", "/"), []).append(f"{row['line']}: {row['message']}")
    return errors


class MypyErrorsTest(unittest.TestCase):
    def test_no_file_has_more_errors_than_written(self) -> None:
        missing = [name for name in NEEDED if importlib.util.find_spec(name) is None]
        if missing:
            why = f"not checked, {', '.join(missing)} not installed: uv run --group dev --extra map --extra ddl"
            if os.environ.get("CI"):
                self.fail(why)
            self.skipTest(why)
        known = json.loads(KNOWN.read_text(encoding="utf-8"))
        more = {name: lines for name, lines in found().items() if len(lines) > known.get(name, 0)}
        self.assertFalse(more, "new type errors: " + "; ".join(f"{name} {known.get(name, 0)} -> {len(lines)}: {lines}" for name, lines in sorted(more.items())))


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        counts = {name: len(lines) for name, lines in sorted(found().items())}
        KNOWN.write_text(json.dumps(counts, indent=1) + "\n", encoding="utf-8")
        print(f"ok {sum(counts.values())} in {len(counts)} files")
    else:
        unittest.main()
