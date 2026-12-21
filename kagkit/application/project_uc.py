"""Projection use case: render or drift-check agent files from `agent-src/`."""

from __future__ import annotations

from dataclasses import dataclass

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
) -> ProjectOutcome:
    agent_src = fs.load_agent_src()
    if not agent_src or not projections:
        return ProjectOutcome(ok=False, files=0, diffs=["empty input"])

    rendered_all: dict[str, str] = {}
    for proj in projections:
        rendered_all.update(proj.render(agent_src))

    if check_only:
        existing = fs.read_projected_files(sorted(rendered_all.keys()))
        diffs: list[str] = []
        for proj in projections:
            rendered = proj.render(agent_src)
            proj_existing = {k: existing[k] for k in rendered if k in existing}
            diffs.extend(proj.diff(rendered, proj_existing))
        return ProjectOutcome(ok=len(diffs) == 0, files=len(rendered_all), diffs=diffs)

    for rel, content in sorted(rendered_all.items()):
        fs.write_text(fs.resolve_path(fs.repo_root if hasattr(fs, "repo_root") else ".", rel), content)  # type: ignore[arg-type]
    return ProjectOutcome(ok=True, files=len(rendered_all), diffs=[])
