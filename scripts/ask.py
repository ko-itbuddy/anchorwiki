"""CLI: uv run scripts/ask.py [--kb FOLDER|NAME] [--json] "question"

`answer.py` that says in the first line which KB answered and why, and in the last which Gungye Wiki it was.
Without --kb: the KB of the folder you are in, then your default (`gye default`). All options of answer.py work."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("ask", packages=True)  # before an import that such a Python cannot do

from scripts._output import plain_output  # noqa: E402
from scripts import answer  # noqa: E402


@plain_output()
def main(argv: list[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    return answer.main([part for word in words for part in (("--format", "json") if word == "--json" else (word,))], asked=True)


if __name__ == "__main__":
    raise SystemExit(main())
