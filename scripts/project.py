"""CLI: uv run scripts/project.py [--check] [--maintainer]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("project", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.projection._frontmatter import CloneProjection  # noqa: E402
from gungye_wiki.application.project_uc import project_agents  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts.skill_share import refresh_stamp  # noqa: E402
from scripts._wiring import make_projections  # noqa: E402


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render or check agent projections from agent-src/.")
    parser.add_argument("--check", action="store_true", help="Check tracked files and installed local skills")
    parser.add_argument("--maintainer", action="store_true", help="Also install or require all six local maintainer skills")
    args = parser.parse_args(argv)

    fs = LocalFS(ROOT)
    projections = make_projections()
    if args.maintainer:
        for projection in projections:
            if isinstance(projection, CloneProjection):
                projection.include_maintainer = True
    res = project_agents(fs, projections, check_only=args.check)
    if not res.ok:
        for d in res.diffs:
            print(f"FAIL project {d}", file=sys.stderr)
        return 1
    if not args.check and not args.maintainer:
        fs.remove_maintainer_skills()
    if not args.check:
        try:
            refresh_stamp(ROOT, fs, projections)
        except (OSError, ValueError, KeyError) as exc:
            print(f"FAIL project provenance {exc}", file=sys.stderr)
            return 1
    mode = "check" if args.check else "write"
    print(f"ok project {mode} files={res.files}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
