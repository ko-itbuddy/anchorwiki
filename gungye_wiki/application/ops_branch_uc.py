"""Compare operational source refs and check an observation's provenance."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from gungye_wiki.domain.model import Source
from gungye_wiki.ports.protocols import VersionControl


def _branch_name(branch: str) -> str:
    return branch.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/").removeprefix("origin/")


def check_default_branch_drift(configured_branch: str, remote_default_branch: str) -> str:
    configured, remote = _branch_name(configured_branch), _branch_name(remote_default_branch)
    if configured and remote and configured != remote:
        return f"원격 기본 브랜치는 {remote}이며, 위키는 {configured} 브랜치를 읽고 있습니다."
    return ""


@dataclass(frozen=True)
class BranchDiff:
    added: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()


def compare_branch_refs(vcs: VersionControl, src: Source, deployed_ref: str, other_ref: str) -> BranchDiff:
    deployed, other = vcs.head(src, deployed_ref), vcs.head(src, other_ref)
    if deployed == other:
        return BranchDiff()
    old, new = set(vcs.list_files(src, deployed)), set(vcs.list_files(src, other))
    changed = (path for path in old & new if vcs.blob_sha(src, deployed, path) != vcs.blob_sha(src, other, path))
    return BranchDiff(tuple(sorted(new - old)), tuple(sorted(changed)), tuple(sorted(old - new)))


def measurement_problem(attrs: Mapping[str, Any]) -> str:
    for key in ("measured_on", "method", "environment"):
        value = attrs.get(key)
        if not isinstance(value, str) or not value.strip():
            return f"measurement.{key} 값을 입력하세요."
    measured = str(attrs["measured_on"])
    try:
        if date.fromisoformat(measured).isoformat() != measured:
            raise ValueError
    except ValueError:
        return "measurement.measured_on에 YYYY-MM-DD 날짜가 필요합니다."
    if attrs.get("precision") not in ("counted", "estimated"):
        return "measurement.precision에는 counted 또는 estimated가 필요합니다."
    return ""
