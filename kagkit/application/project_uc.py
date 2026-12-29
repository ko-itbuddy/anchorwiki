"""Projection use case: render or drift-check agent files from `agent-src/`."""

from __future__ import annotations

from dataclasses import dataclass

from kagkit.domain import shared_settings
from kagkit.ports.protocols import Projection, WorkspaceFS


@dataclass(frozen=True)
class ProjectOutcome:
    ok: bool
    files: int
    diffs: list[str]


def project_agents(
    fs: WorkspaceFS,
    projections: list[Projection],
    *,
    check_only: bool = False,
    shared: bool = False,
) -> ProjectOutcome:
    """`shared`: in a settings file that other tools write too, only our own part is held against what we would write."""
    agent_src = fs.load_agent_src()
    if not agent_src or not projections:
        return ProjectOutcome(ok=False, files=0, diffs=["empty input"])

    rendered_all: dict[str, str] = {}
    conflicts: list[str] = []
    results = [(proj, proj.render(agent_src)) for proj in projections]
    for proj, files in results:
        for rel, content in files.items():
            if rel in rendered_all and rendered_all[rel] != content:
                conflicts.append(f"conflict: {rel}")
            rendered_all[rel] = content
    if conflicts:
        return ProjectOutcome(ok=False, files=len(rendered_all), diffs=conflicts)

    if check_only:
        # Local copies can be absent in a fresh clone, or include opt-in skills.
        # Always check the public tree, including unexpected files.
        local = (".agents/skills/", ".claude/skills/", ".gemini/skills/")
        optional = {p.split("/")[1] for p in agent_src if p.startswith("maintainer/") and p.endswith("/skill.src.md")}
        active_skill_roots = {k.rsplit("/", 2)[0] + "/" for k in rendered_all if k.endswith("/SKILL.md")}
        scoped_existing_skills = [
            p
            for p in fs.list_projected_skill_files()
            if any(p.startswith(prefix) for prefix in active_skill_roots)
        ]
        all_keys = sorted(set(rendered_all.keys()) | set(scoped_existing_skills))
        existing = fs.read_projected_files(all_keys)
        diffs: list[str] = []
        rendered_skill_keys = {k for k in rendered_all if k.endswith("/SKILL.md")}
        for proj, files in results:
            rendered = {k: v for k, v in files.items() if not k.startswith(local) or k in existing}
            proj_existing = {k: existing[k] for k in rendered if k in existing}
            if shared:
                for k in [k for k in shared_settings.SHARED if k in rendered and k in proj_existing]:
                    text, found = rendered.pop(k), proj_existing.pop(k)
                    diffs.extend(f"drift in projected file: {k}: {why}" for why in shared_settings.problems(text, found))
            diffs.extend(proj.diff(rendered, proj_existing))
        for k in sorted(existing.keys()):
            if k.startswith(local) and k.split("/")[2] in optional:
                continue
            if k.endswith("/SKILL.md") and k not in rendered_skill_keys:
                diffs.append(f"extra: {k}")
        return ProjectOutcome(ok=len(diffs) == 0, files=len(rendered_all), diffs=diffs)

    for rel, content in sorted(rendered_all.items()):
        fs.write_projected_file(rel, content)
    return ProjectOutcome(ok=True, files=len(rendered_all), diffs=[])
