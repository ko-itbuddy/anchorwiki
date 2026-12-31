"""Inventory the active skill projections and keep a local record for this checkout."""

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from gungye_wiki.domain.lesson_files import Lesson
from gungye_wiki.domain.skill_provenance import (
    InstalledSkillState, ModelStamp, ProvenanceComparison, RepoStamp, SkillProvenance,
    classify_skill, compare_provenance,
)
from gungye_wiki.ports.protocols import Projection, WorkspaceFS


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _render(src: dict[str, str], projections: list[Projection]) -> dict[str, str]:
    expected: dict[str, str] = {}
    for projection in projections:
        for path, text in projection.render(src).items():
            if path.endswith("/SKILL.md"):
                value = digest(text)
                if expected.setdefault(path, value) != value:
                    raise ValueError(f"conflicting skill projections: {path}")
    return expected


def _inventory(src: dict[str, str], expected: dict[str, str], repo: RepoStamp, models: ModelStamp) -> list[SkillProvenance]:
    skills = []
    for rel, text in sorted(src.items()):
        if not rel.endswith("/skill.src.md"):
            continue
        tier, name, _ = rel.split("/")
        hashes = {path: value for path, value in expected.items() if path.split("/")[-2] == name}
        overrides = {cli: values[name] for cli, values in models.skill_overrides.items() if name in values}
        skills.append(SkillProvenance(name, tier, repo.origin_url, f"agent-src/{rel}", digest(text), bool(hashes), hashes, overrides))
    return skills


def _targets(fs: WorkspaceFS, expected: dict[str, str], known: set[str], prefix: str = "") -> list[InstalledSkillState]:
    found = set(fs.list_projected_skill_files())
    if prefix:
        found = {path for path in found if path.startswith("skills/")}
    # An unrelated user skill does not activate a local installation in a fresh clone.
    roots = {path.rsplit("/", 2)[0] for path in found.intersection(expected)} | {"skills"}
    active = {p for p in expected if p.rsplit("/", 2)[0] in roots}
    existing = fs.read_projected_files(sorted(found.intersection(active)))
    states = []
    for path in sorted(active | found):
        name = path.split("/")[-2]
        if path not in active and name in known:
            continue  # disabled, or not offered in this tier
        actual = digest(existing[path]) if path in existing else None
        states.append(classify_skill(prefix + path, name, expected.get(path), actual))
    return states


def _recorded(text: str) -> tuple[RepoStamp | None, ModelStamp | None]:
    if not text:
        return None, None
    try:
        data = json.loads(text)
        models = ModelStamp(**data["models"])
        if not isinstance(models.cli_models, dict) or not isinstance(models.skill_overrides, dict):
            raise ValueError
        return RepoStamp(**data["repo"]), models
    except (TypeError, ValueError, KeyError):
        raise ValueError("invalid skill provenance stamp") from None


def _transition(repo: RepoStamp, models: ModelStamp) -> dict[str, str]:
    return dict(branch=repo.branch, commit=repo.commit, version=repo.version, models_sha256=models.models_sha256)


@dataclass(frozen=True)
class StampStore:
    fs: WorkspaceFS
    cache_dir: str
    checkout: str

    def path(self, suffix: str) -> str:
        return self.fs.join_path(self.cache_dir, "skill-provenance", digest(self.checkout) + suffix)

    def read(self) -> tuple[RepoStamp | None, ModelStamp | None]:
        path = self.path(".json")
        return _recorded(self.fs.read_text(path) if self.fs.is_file(path) else "")

    def history(self) -> list[dict[str, Any]]:
        path = self.path(".history.jsonl")
        if not self.fs.is_file(path):
            return []
        return [json.loads(line) for line in self.fs.read_text(path).splitlines() if line.strip()]

    def save(self, repo: RepoStamp, models: ModelStamp, skills: list[SkillProvenance]) -> None:
        def update(before: str) -> str:
            old_repo, old_models = _recorded(before)
            previous = _transition(old_repo, old_models) if old_repo and old_models else None
            current = _transition(repo, models)
            if previous != current:
                entry = {"at": datetime.now(timezone.utc).isoformat(), "from": previous, "to": current}
                path = self.path(".history.jsonl")
                history = self.fs.read_text(path) if self.fs.is_file(path) else ""
                self.fs.replace_text(path, history + json.dumps(entry) + "\n")
            return json.dumps({"repo": asdict(repo), "models": asdict(models), "skills": [asdict(s) for s in skills]}, indent=2) + "\n"

        self.fs.change_private(self.path(".json"), update)


def inspect_provenance(store: StampStore, projections: list[Projection], repo: RepoStamp,
                       parse: Callable[[str], dict[str, dict[str, str]]],
                       plugins: Iterable[tuple[str, WorkspaceFS]] = (), *,
                       stamp: bool = False, strict_stamp: bool = False) -> ProvenanceComparison:
    def sections(text: str) -> dict[str, dict[str, str]]:
        # The projection parser uses dict subclasses with required constructor arguments.
        return {name: dict(values) for name, values in parse(text).items()}

    src = store.fs.load_agent_src()
    model_text = src["models.toml"]
    overrides = src.get("skill_overrides.toml", "")
    models = ModelStamp(digest(model_text), sections(model_text), sections(overrides) if overrides.strip() else {})
    expected = _render(src, projections)
    if not expected:
        raise ValueError("no projected skills")
    skills = _inventory(src, expected, repo, models)
    known = {s.name for s in skills}
    targets = _targets(store.fs, expected, known)
    public = {path: value for path, value in expected.items() if path.startswith("skills/")}
    for label, plugin in plugins:
        targets.extend(_targets(plugin, public, known, f"plugin:{label}/"))
    previous = store.read()
    if stamp and compare_provenance(repo, models, skills, targets).ok:
        store.save(repo, models, skills)
        previous = repo, models
    return compare_provenance(repo, models, skills, targets, *previous, strict_stamp=strict_stamp)


@dataclass(frozen=True)
class SkillRewrite:
    before: int
    after: int
    written: bool
    text: str


def promote_sentence(fs: WorkspaceFS, path: str, text: str, lesson: Lesson, *, line: int = 0, apply: bool = False) -> SkillRewrite:
    from gungye_wiki.domain.skill_provenance import rewrite_instruction

    rewritten = rewrite_instruction(text, lesson, line)
    after = rewritten.encode("utf-8")
    before = text.encode("utf-8")
    changed = apply and before != after
    if changed and not fs.exchange_bytes(path, before, after):
        raise ValueError("skill changed; review the current sentence before retrying")
    return SkillRewrite(len(before), len(after), changed, rewritten)
