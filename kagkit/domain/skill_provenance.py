"""Compare skill content independently of the checkout that produced it."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class RepoStamp:
    origin_url: str
    branch: str
    commit: str
    version: str
    dirty: bool


@dataclass(frozen=True)
class ModelStamp:
    models_sha256: str
    cli_models: dict[str, dict[str, str]]
    skill_overrides: dict[str, dict[str, str]]


@dataclass(frozen=True)
class SkillProvenance:
    name: str
    tier: str
    origin_repo: str
    source_path: str
    source_sha256: str
    enabled: bool
    projected_sha256: dict[str, str]
    cli_overrides: dict[str, str]


@dataclass(frozen=True)
class InstalledSkillState:
    target: str
    name: str
    origin: Literal["anchorwiki", "external"]
    status: Literal["synced", "drifted", "missing", "external"]
    expected_sha256: str
    actual_sha256: str


@dataclass(frozen=True)
class ProvenanceComparison:
    ok: bool
    stamp_state: Literal["missing", "current", "changed"]
    changed_axes: list[str]
    repo: RepoStamp
    recorded_repo: RepoStamp | None
    models: ModelStamp
    recorded_models_sha256: str | None
    skills: list[SkillProvenance]
    targets: list[InstalledSkillState]
    repairs: list[str]


def classify_skill(target: str, name: str, expected: str | None, actual: str | None) -> InstalledSkillState:
    if expected is None:
        return InstalledSkillState(target, name, "external", "external", "", actual or "")
    return InstalledSkillState(target, name, "anchorwiki",
                               "missing" if actual is None else "synced" if actual == expected else "drifted",
                               expected, actual or "")


def compare_provenance(repo: RepoStamp, models: ModelStamp, skills: list[SkillProvenance],
                       targets: list[InstalledSkillState], recorded_repo: RepoStamp | None = None,
                       recorded_models: ModelStamp | None = None, *, strict_stamp: bool = False) -> ProvenanceComparison:
    axes: list[str] = []
    state: Literal["missing", "current", "changed"] = "missing"
    if recorded_repo and recorded_models:
        axes.extend(k for k in ("origin_url", "branch", "commit", "version") if getattr(repo, k) != getattr(recorded_repo, k))
        if models.models_sha256 != recorded_models.models_sha256:
            axes.append("models_sha256")
        for cli in sorted(models.cli_models.keys() | recorded_models.cli_models.keys()):
            if models.cli_models.get(cli) != recorded_models.cli_models.get(cli):
                axes.append(f"cli_models.{cli}")
        if models.skill_overrides != recorded_models.skill_overrides:
            axes.append("skill_overrides")
        state = "changed" if axes else "current"

    broken = [t for t in targets if t.origin == "anchorwiki" and t.status in ("drifted", "missing")]
    repairs = []
    if any(not t.target.startswith("plugin:") for t in broken):
        maintainers = {s.name for s in skills if s.tier == "maintainer" and s.enabled}
        repairs.append("uv run scripts/project.py --maintainer" if maintainers else "uv run scripts/project.py")
    if any(t.target.startswith("plugin:") for t in broken):
        repairs.append("Update the installed AnchorWiki plugin and check again.")
    if state != "current" and not broken:
        repairs.append("uv run scripts/skill_share.py provenance --stamp")
    ok = not broken and (not strict_stamp or state == "current")
    return ProvenanceComparison(ok, state, axes, repo, recorded_repo, models,
                                recorded_models.models_sha256 if recorded_models else None, skills, targets, repairs)
