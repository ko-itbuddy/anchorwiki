"""Thin CLI driving adapter: uv run scripts/skill_share.py budget [--max-bytes N] | profile ... | provenance"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("skill_share", packages=True)  # before an import that such a Python cannot do

from gungye_wiki import __version__  # noqa: E402
from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.program import installed_plugins  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import run_git  # noqa: E402
from gungye_wiki.domain.model import SourceUnreachableError  # noqa: E402
from gungye_wiki.adapters.projection._frontmatter import (  # noqa: E402
    CloneProjection,
    parse_models_toml_text,
    is_skill_ignored,
    parse_frontmatter,
    parse_skillignore,
)
from gungye_wiki.application.config_uc import load_effective_kag_config  # noqa: E402
from gungye_wiki.application.project_uc import project_agents  # noqa: E402
from gungye_wiki.application.skill_budget_uc import (  # noqa: E402
    DEFAULT_MAX_ALWAYS_BYTES,
    PROFILES,
    compute_skill_budget,
    plan_skill_profile,
)
from gungye_wiki.application.skill_provenance_uc import StampStore, inspect_provenance  # noqa: E402
from gungye_wiki.domain.skill_provenance import RepoStamp  # noqa: E402
from gungye_wiki.ports.protocols import Projection  # noqa: E402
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


def repo_stamp(root: Path) -> RepoStamp:
    def git(*args: str) -> str:
        try:
            result = run_git(root, list(args), text=True, encoding="utf-8", errors="replace")
            return result.stdout.strip() if result.returncode == 0 else ""
        except SourceUnreachableError:
            return ""

    if not (root / ".git").exists():
        return RepoStamp("", "", "", __version__, False)
    origin = git("config", "--get", "remote.origin.url").split("?", 1)[0].split("#", 1)[0]
    scheme, marker, rest = origin.partition("://")
    if marker:
        host, slash, path = rest.partition("/")
        origin = f"{scheme}://{host.rpartition('@')[2]}{slash}{path}"
    return RepoStamp(origin, git("symbolic-ref", "--quiet", "--short", "HEAD"), git("rev-parse", "HEAD"),
                     __version__, bool(git("status", "--porcelain")))


def refresh_stamp(root: Path, fs: LocalFS, projections: list[Projection]) -> None:
    store = StampStore(fs, str(default_cache_dir()), str(root.resolve()))
    result = inspect_provenance(store, projections, repo_stamp(root), parse_models_toml_text, stamp=True)
    if not result.ok:
        raise ValueError("projected skills differ from source, provenance stamp unchanged")


def _provenance(root: Path, args: argparse.Namespace) -> int:
    fs = LocalFS(root)
    store = StampStore(fs, str(default_cache_dir()), str(root.resolve()))
    projections = make_projections()
    maintainers = {p.parent.name for p in (root / "agent-src/maintainer").glob("*/skill.src.md")}
    if any(p.startswith(".") and p.split("/")[-2] in maintainers for p in fs.list_projected_skill_files()):
        for projection in projections:
            if isinstance(projection, CloneProjection):
                projection.include_maintainer = True
    plugins = ((f"{tool}@{version}#{index}", LocalFS(path))
               for index, (tool, path, version) in enumerate(installed_plugins()) if path.resolve() != root.resolve()) if args.plugins else ()
    result = inspect_provenance(store, projections, repo_stamp(root), parse_models_toml_text, plugins,
                                stamp=args.stamp, strict_stamp=args.strict_stamp)
    history = store.history() if args.history else []
    if args.json:
        report = asdict(result)
        if args.history:
            report["history"] = history
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        repo = result.repo
        print(f"{'ok' if result.ok else 'FAIL'} provenance {repo.origin_url} {repo.branch} {repo.commit} {repo.version}")
        print(f"stamp={result.stamp_state} dirty={repo.dirty} models={result.models.models_sha256}")
        for axis in result.changed_axes:
            print(f"changed {axis}")
        for target in result.targets:
            if not args.check or target.status in ("drifted", "missing"):
                print(f"{target.status} {target.target}")
        for repair in result.repairs:
            print(repair)
        for entry in history:
            print(json.dumps(entry, ensure_ascii=False))
    return int(not result.ok and (args.check or args.strict_stamp or args.stamp))


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check skill provenance, measure startup context and choose a .skillignore profile."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("budget", help="Report always-loaded vs on-demand context bytes.")
    p_b.add_argument("--max-bytes", type=int, default=None)

    p_p = sub.add_parser("profile", help="Switch active skill profile and re-project agents.")
    p_p.add_argument("name", choices=sorted(PROFILES.keys()))

    provenance = sub.add_parser("provenance", help="Compare projected and installed skills with their sources.")
    provenance.add_argument("--json", action="store_true", help="Print the full inventory as JSON")
    provenance.add_argument("--check", action="store_true", help="Fail on missing or altered Gungye Wiki skills")
    provenance.add_argument("--strict-stamp", action="store_true", help="Require the current repository and model stamp")
    provenance.add_argument("--stamp", action="store_true", help="Record this checkout if all active skills match")
    provenance.add_argument("--history", action="store_true", help="Include transitions recorded for this checkout")
    provenance.add_argument("--plugins", action="store_true", help="Also check installed plugins")
    args = parser.parse_args(argv)
    if args.cmd == "provenance":
        try:
            return _provenance(ROOT, args)
        except (OSError, ValueError, KeyError) as exc:
            print(f"FAIL skill_share provenance {exc}", file=sys.stderr)
            return 1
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
