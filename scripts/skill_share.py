"""Thin CLI driving adapter: uv run scripts/skill_share.py budget [--max-bytes N] | profile ..."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("skill_share", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.system.on_path import on_path  # noqa: E402
from kagkit.adapters.projection._frontmatter import (  # noqa: E402
    is_skill_ignored,
    parse_frontmatter,
    parse_skillignore,
)
from kagkit.application.config_uc import load_effective_kag_config  # noqa: E402
from kagkit.application.project_uc import project_agents  # noqa: E402
from kagkit.application.skill_budget_uc import (  # noqa: E402
    DEFAULT_MAX_ALWAYS_BYTES,
    PROFILES,
    compute_skill_budget,
    plan_skill_profile,
)
from scripts._output import plain_output  # noqa: E402
from scripts._wiring import make_projections  # noqa: E402


def _compute_budget(root: Path, max_bytes: int) -> dict[str, object]:
    skills_dir = root / "agent-src" / "skills"
    skillignore_path = root / ".skillignore"
    ignored = (
        parse_skillignore(skillignore_path.read_text(encoding="utf-8"))
        if skillignore_path.is_file()
        else set()
    )
    inst_path = root / "agent-src" / "instructions.md"
    inst_bytes = len(inst_path.read_bytes()) if inst_path.is_file() else 0

    skills: list[tuple[str, str, str]] = []
    for smd in sorted(skills_dir.glob("*/skill.src.md")):
        meta, body = parse_frontmatter(smd.read_text(encoding="utf-8"))
        skills.append((smd.parent.name, meta.get("description", ""), body))

    report = compute_skill_budget(
        instructions_bytes=inst_bytes,
        skills=skills,
        ignored=ignored,
        is_ignored_fn=is_skill_ignored,
        max_always_bytes=max_bytes,
    )
    ss_bin = on_path("skillshare")
    ss_info: dict[str, object] = {"installed": ss_bin is not None}
    if ss_bin is not None:
        cp = subprocess.run(
            [ss_bin, "analyze", "-p", "--json"],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        ss_info["rc"] = cp.returncode
    report["skillshare_cli"] = ss_info
    return report


def _apply_profile(root: Path, profile: str) -> None:
    skills_dir = root / "agent-src" / "skills"
    all_skills = sorted(p.parent.name for p in skills_dir.glob("*/skill.src.md"))
    si_path = root / ".skillignore"
    disabled, content = plan_skill_profile(all_skills, profile)

    if not content:
        if si_path.exists():
            si_path.unlink()
    else:
        si_path.write_text(content, encoding="utf-8", newline="\n")

    for proj_base in (
        root / ".claude" / "skills",
        root / ".agents" / "skills",
        root / ".gemini" / "skills",
        root / "skills",
    ):
        for d in disabled:
            target = proj_base / d
            if target.is_dir():
                shutil.rmtree(target)

    fs = LocalFS(root)
    res = project_agents(fs, make_projections(), check_only=False)
    if not res.ok:
        raise RuntimeError("; ".join(res.diffs))


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure and trim startup skill context via skillshare-compatible .skillignore profiles."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("budget", help="Report always-loaded vs on-demand context bytes.")
    p_b.add_argument("--max-bytes", type=int, default=None)

    p_p = sub.add_parser("profile", help="Switch active skill profile and re-project agents.")
    p_p.add_argument("name", choices=sorted(PROFILES.keys()))

    args = parser.parse_args(argv)
    if args.cmd == "budget":
        max_bytes = args.max_bytes
        if max_bytes is None:
            cfg, errs = load_effective_kag_config(LocalFS(ROOT), str(ROOT / "kag.yaml"))
            max_bytes = int(cfg["context"]["max_always_bytes"]) if not errs else DEFAULT_MAX_ALWAYS_BYTES
        report = _compute_budget(ROOT, max_bytes)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    if args.cmd == "profile":
        try:
            _apply_profile(ROOT, args.name)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL skill_share profile {exc}", file=sys.stderr)
            return 1
        print(f"ok skill_share profile {args.name}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
