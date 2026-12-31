"""Read the files that code evidence cites in one go, before each citation is checked by itself."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.domain.model import Source
from gungye_wiki.ports.protocols import VersionControl


def prefetch_cited(vcs: VersionControl, sources: Mapping[str, Source], evidence: Iterable[dict[str, Any]]) -> None:
    """`sources` are the git sources by name; every file is read at its own commit and at the latest one."""
    wanted: dict[tuple[str, str], set[str]] = {}
    for item in evidence:
        name = str(item["source"])
        if name not in sources:
            continue
        path = json.loads(item["locator_json"]).get("path")
        commit = json.loads(item["anchor_json"]).get("commit")
        if path and commit:
            wanted.setdefault((name, str(commit)), set()).add(str(path))
    cited: dict[str, set[str]] = {}
    for (name, _), paths in wanted.items():
        cited.setdefault(name, set()).update(paths)
    for name, paths in cited.items():
        try:
            wanted.setdefault((name, vcs.head(sources[name])), set()).update(paths)
        except (RuntimeError, OSError):
            continue  # reported for each citation when it is checked
    for name in cited:
        vcs.prefetch_all(sources[name], {commit: sorted(paths) for (n, commit), paths in wanted.items() if n == name})
