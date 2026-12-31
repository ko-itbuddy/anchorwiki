"""Pinned Git pack identity and ordered pack selection."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.signs import is_hex


@dataclass(frozen=True)
class GitPackPin:
    url: str
    commit: str
    digest: str

    @classmethod
    def from_values(cls, values: Mapping[str, object]) -> GitPackPin:
        url, commit, digest = (values.get(key) for key in ("url", "commit", "digest"))
        if not isinstance(url, str) or not url or not isinstance(commit, str) or not (
            is_hex(commit, 40, 40) or is_hex(commit, 64, 64)
        ) or not isinstance(digest, str) or not is_hex(digest, 64, 64):
            raise ValueError("invalid Git pack pin")
        return cls(url, commit, digest)


def replacing_pack(parts: Sequence[Pack], new: Pack, *, upgrade: bool) -> list[Pack]:
    known = any(part.name == new.name for part in parts)
    if upgrade:
        if not known:
            raise ValueError(f"the KB has no pack {new.name!r}")
        return [new if part.name == new.name else part for part in parts]
    if known:
        raise ValueError(f"the KB already has pack {new.name!r}")
    return [*parts, new]
