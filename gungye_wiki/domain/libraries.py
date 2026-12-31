"""Libraries that the code uses against those that a reader reads: what is used and known, and not read, is said."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

_SEPARATOR = {"npm": "/", "python": ".", "java": ".", "php": "\\"}


@dataclass(frozen=True)
class Library:
    name: str
    eco: str  # npm | python | java | php
    does: str  # routes | http | db | queue | schedule
    imports: tuple[str, ...]  # names in the code, also of what stands below them
    packages: tuple[str, ...]  # names in a manifest


@dataclass(frozen=True)
class Missing:
    """A known library that the source uses and no reader reads."""

    name: str
    does: str
    files: int  # that import it; 0 = only a manifest declares it
    path: str
    line: int
    places: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Libraries:
    """What one source uses beyond what is read."""

    missing: tuple[Missing, ...] = ()
    unknown: int = 0  # declared libraries that are not on the list
    not_read: tuple[str, ...] = ()  # manifests


def _holder(known: Sequence[Library], eco: str, module: str) -> Library | None:
    """The library with the longest name that `module` is or stands below."""
    sep = _SEPARATOR[eco]
    found = [(len(name), one) for one in known if one.eco == eco for name in one.imports
             if module == name or module.startswith(name + sep)]
    return max(found, key=lambda item: item[0])[1] if found else None


def compare(
    known: Sequence[Library],
    read: Mapping[str, Collection[str]],
    imports: Sequence[tuple[str, str, str, int]],  # (eco, module, path, line)
    declared: Sequence[tuple[str, str, str, int]],  # (eco, package, manifest, line)
    not_read: Collection[str] = (),
) -> Libraries:
    places: dict[Library, list[tuple[str, int]]] = {}
    holder = {key: _holder(known, *key) for key in {(eco, module) for eco, module, _, _ in imports}}  # one look for each name
    for eco, module, path, line in imports:
        if one := holder[eco, module]:
            places.setdefault(one, []).append((path, line))
    listed: dict[Library, tuple[str, int]] = {}
    unknown: set[tuple[str, str]] = set()
    for eco, package, manifest, line in sorted(declared, key=lambda item: item[2:]):
        holders = [one for one in known if one.eco == eco and package in one.packages]
        if not holders:
            unknown.add((eco, package))
        for one in holders:
            listed.setdefault(one, (manifest, line))
    missing = []
    for one in {*places, *listed}:
        if set(read.get(one.eco, ())) & {*one.imports, *one.packages}:
            continue
        found = sorted(places.get(one, ()))
        path, line = found[0] if found else listed[one]
        per_file: dict[str, int] = {}
        for file, number in found:
            per_file.setdefault(file, number)
        missing.append(Missing(one.name, one.does, len(per_file), path, line, tuple(per_file.items())))
    return Libraries(tuple(sorted(missing, key=lambda m: m.name)), len(unknown), tuple(sorted(not_read)))
