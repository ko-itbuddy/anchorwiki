"""CLI: uv run scripts/project.py [--check]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.projection.agy_proj import AgyProjection  # noqa: E402
from kagkit.adapters.projection.claude_proj import ClaudeProjection  # noqa: E402
from kagkit.adapters.projection.codex_proj import CodexProjection  # noqa: E402
from kagkit.application.project_uc import project_agents  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render or check agent projections from agent-src/.")
    parser.add_argument("--check", action="store_true", help="Fail if committed projections drift")
    args = parser.parse_args(argv)

    fs = LocalFS(ROOT)
    projections = [ClaudeProjection(), CodexProjection(), AgyProjection()]
    res = project_agents(fs, projections, check_only=args.check)
    if not res.ok:
        for d in res.diffs:
            print(f"FAIL project {d}", file=sys.stderr)
        return 1
    mode = "check" if args.check else "write"
    print(f"ok project {mode} files={res.files}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
