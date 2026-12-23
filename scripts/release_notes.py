"""CLI: uv run scripts/release_notes.py X.Y.Z --out FILE

Writes the CHANGELOG section of one version as the text of its GitHub release. A release page has no
files beside it, so links into the repository get the full address at the tag. It refuses while the
program calls itself anything else than X.Y.Z, above all X.Y.Z.dev0.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit import __version__  # noqa: E402
from kagkit.adapters.projection.plugin_proj import REPO_URL  # noqa: E402

MAX_CHARS = 125_000  # GitHub refuses a longer release text


def release_notes(changelog: str, version: str) -> str:
    found = re.search(rf"^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    if not found or not found.group(1).strip():
        raise ValueError(f"CHANGELOG.md has no text under '## {version}'")

    def full(link: re.Match[str]) -> str:
        target = link.group(1)
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            return link.group(0)
        path = f"CHANGELOG.md{target}" if target.startswith("#") else target
        return f"]({REPO_URL}/blob/v{version}/{path})"

    text = re.sub(r"\]\(([^)\s]+)\)", full, found.group(1).strip()) + "\n"
    if len(text) > MAX_CHARS:
        raise ValueError(f"the text has {len(text)} characters, GitHub takes {MAX_CHARS}")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the release text of one version from CHANGELOG.md.")
    parser.add_argument("version", help="X.Y.Z, without v")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if __version__ != args.version:
            raise ValueError(f"the program calls itself {__version__}, not {args.version}: do step 1 of docs/releasing.md")
        text = release_notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), args.version)
    except ValueError as exc:
        print(f"FAIL release notes: {exc}", file=sys.stderr)
        return 1
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"ok release notes {args.version} chars={len(text)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
