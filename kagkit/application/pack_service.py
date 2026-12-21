"""Application service for pack linting and scaffolding."""

from __future__ import annotations

from kagkit.domain.pack_schema import lint_pack
from kagkit.ports.protocols import PackLoader


def lint_pack_at(loader: PackLoader, path: str) -> tuple[bool, list[str]]:
    try:
        pack = loader.load(path)
    except Exception as exc:  # noqa: BLE001
        return False, [f"failed to load pack at {path}: {exc}"]
    errors = lint_pack(pack)
    return len(errors) == 0, errors


def create_pack(loader: PackLoader, name: str, dest: str) -> None:
    loader.scaffold(name, dest)
