"""Compare skill content independently of the checkout that produced it."""

from dataclasses import dataclass
from typing import Literal

from gungye_wiki.domain.lesson_files import Lesson
from gungye_wiki.domain.workflow_steps import one_line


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
    origin: Literal["gungye-wiki", "external"]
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
    return InstalledSkillState(target, name, "gungye-wiki",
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

    broken = [t for t in targets if t.origin == "gungye-wiki" and t.status in ("drifted", "missing")]
    repairs = []
    if any(not t.target.startswith("plugin:") for t in broken):
        maintainers = {s.name for s in skills if s.tier == "maintainer" and s.enabled}
        repairs.append("uv run scripts/project.py --maintainer" if maintainers else "uv run scripts/project.py")
    if any(t.target.startswith("plugin:") for t in broken):
        repairs.append("Update the installed Gungye Wiki plugin and check again.")
    if state != "current" and not broken:
        repairs.append("uv run scripts/skill_share.py provenance --stamp")
    ok = not broken and (not strict_stamp or state == "current")
    return ProvenanceComparison(ok, state, axes, repo, recorded_repo, models,
                                recorded_models.models_sha256 if recorded_models else None, skills, targets, repairs)


def instruction_lines(text: str) -> list[tuple[int, str]]:
    """Markdown body lines where an instruction could stand, with their disk line numbers."""
    lines = []
    front = text.startswith("---\n")
    fence = ""
    for number, line in enumerate(text.splitlines(), start=1):
        if front:
            front = number == 1 or line.strip() != "---"
            continue
        clean = line.strip()
        if clean.startswith(("```", "~~~")):
            mark = clean[:3]
            fence = "" if fence == mark else fence or mark
            continue
        if not fence and clean and not clean.startswith(("#", "|", "<!--", ">")):
            lines.append((number, _body(clean).partition(" <!-- gungye-wiki-lesson:")[0]))
    return lines


def _body(line: str) -> str:
    if line.startswith(("- ", "* ", "+ ")):
        return line[2:]
    marker, space, body = line.partition(" ")
    if space and marker.endswith((".", ")")) and marker[:-1].isdecimal():
        return body
    return line


def promoted_line(lesson: Lesson) -> str:
    sentence = one_line(lesson.sentence, "lesson sentence")
    if "<!--" in sentence or "-->" in sentence:
        raise ValueError("lesson sentence contains a Markdown comment delimiter")
    return f"{sentence} <!-- gungye-wiki-lesson:{lesson.id} -->"


def promotion_is_present(text: str, lesson: Lesson) -> bool:
    marker = promoted_line(lesson)
    body_lines = {number for number, _ in instruction_lines(text)}
    return any(number in body_lines and _body(line.strip()) == marker for number, line in enumerate(text.splitlines(), start=1))


def rewrite_instruction(text: str, lesson: Lesson, line: int = 0) -> str:
    from gungye_wiki.domain.log_lessons import instruction_difference

    if promotion_is_present(text, lesson):
        return text
    matches = {number: kind for number, sentence in instruction_lines(text)
               if (kind := instruction_difference(sentence, lesson.sentence))}
    if not line and (len(matches) > 1 or "different" in matches.values()):
        raise ValueError("review the overlapping instructions and specify --line <N>")
    if line and line not in matches:
        raise ValueError("--line must identify a matching instruction; verify its current line")
    if not matches:
        return text.rstrip("\r\n") + f"\n\n- {promoted_line(lesson)}\n"
    lines = text.splitlines(keepends=True)
    selected = line or next(iter(matches))
    at = selected - 1
    original = lines[at].rstrip("\r\n")
    trimmed = original.lstrip()
    start = len(original) - len(trimmed) + len(trimmed) - len(_body(trimmed))
    lines[at] = original[:start] + promoted_line(lesson) + lines[at][len(original):]
    rewritten = "".join(lines)
    if any(number != selected and instruction_difference(sentence, lesson.sentence)
           for number, sentence in instruction_lines(rewritten)):
        raise ValueError("another skill line still overlaps with the lesson")
    return rewritten
