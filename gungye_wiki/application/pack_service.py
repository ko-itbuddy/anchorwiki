"""Application service for pack linting and scaffolding."""

from __future__ import annotations

from gungye_wiki.domain.pack_schema import lint_pack, lint_warnings
from gungye_wiki.domain.relation_catalogue import meaning_warnings
from gungye_wiki.ports.protocols import PackLoader

TEAM_PACKS: dict[str, tuple[str, ...]] = {
    "marketing": ("code-repo", "marketing"),
    "product": ("code-repo", "github-projects", "policy-docs"),
    "support": ("code-repo", "policy-docs"),
    "data": ("code-repo",),
    "qa": ("code-repo", "policy-docs"),
    "infra": ("code-repo",),
    "dev": ("code-repo",),
}


def packs_for_team(teams: str) -> tuple[str, ...]:
    chosen: dict[str, None] = {}
    for name in teams.split(","):
        name = name.strip().lower()
        if name not in TEAM_PACKS:
            raise ValueError(f"unknown team {name!r}; choose from {', '.join(TEAM_PACKS)}")
        chosen.update(dict.fromkeys(TEAM_PACKS[name]))
    return tuple(chosen)


def lint_pack_at(loader: PackLoader, path: str) -> tuple[bool, list[str]]:
    try:
        pack = loader.load(path)
    except Exception as exc:  # noqa: BLE001
        return False, [f"failed to load pack at {path}: {exc}"]
    errors = lint_pack(pack)
    return len(errors) == 0, errors


def pack_warnings_at(loader: PackLoader, path: str) -> list[str]:
    pack = loader.load(path)
    return lint_warnings(pack) + meaning_warnings(pack)


def create_pack(loader: PackLoader, name: str, dest: str) -> None:
    loader.scaffold(name, dest)
