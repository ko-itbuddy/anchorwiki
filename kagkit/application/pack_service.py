"""Application service for pack linting and scaffolding."""

from __future__ import annotations

from kagkit.domain.pack_schema import lint_pack, lint_warnings
from kagkit.domain.relation_catalogue import meaning_warnings
from kagkit.ports.protocols import PackLoader


def lint_pack_at(loader: PackLoader, path: str) -> tuple[bool, list[str]]:
    try:
        pack = loader.load(path)
    except Exception as exc:  # noqa: BLE001
        return False, [f"failed to load pack at {path}: {exc}"]
    errors = lint_pack(pack)
    return len(errors) == 0, errors


def pack_warnings_at(loader: PackLoader, path: str) -> list[str]:
    pack = loader.load(path)
    return lint_warnings(pack) + meaning_warnings(pack, loader.catalogue())


def create_pack(loader: PackLoader, name: str, dest: str) -> None:
    loader.scaffold(name, dest)
