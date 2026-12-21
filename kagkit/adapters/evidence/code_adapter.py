"""`code` evidence adapter: path:line(-line_end)@commit with drift and cache policy."""

from __future__ import annotations

import hashlib
import re
from datetime import date

from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.cache_policy import (
    DEFAULT_CODE_ALLOW_EXTENSIONS,
    check_cache_path_admission,
)
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)

_PARSE_RE = re.compile(
    r"^(?P<path>[^:@]+):(?P<line>\d+)(?:-(?P<line_end>\d+))?(?:@(?P<commit>[0-9a-fA-F]+))?(?:#(?P<symbol>.+))?$"
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _slice_lines(full_text: str, line: int, line_end: int) -> str:
    lines = full_text.replace("\r\n", "\n").split("\n")
    start = max(1, line)
    end = min(len(lines), max(start, line_end))
    return "\n".join(lines[start - 1 : end])


class CodeEvidenceAdapter:
    kind = "code"

    def __init__(self, vcs: GitVersionControl | None = None) -> None:
        self.vcs = vcs or GitVersionControl()

    def parse(self, text: str) -> Locator:
        m = _PARSE_RE.match(text.strip())
        if not m:
            raise ValueError(f"cannot parse code locator: {text!r}")
        line = int(m.group("line"))
        line_end = int(m.group("line_end") or line)
        data: dict[str, object] = {
            "path": m.group("path"),
            "line": line,
            "line_end": line_end,
        }
        if m.group("symbol"):
            data["symbol"] = m.group("symbol")
        if m.group("commit"):
            data["commit"] = m.group("commit")
        return Locator(kind=self.kind, data=data)

    def format(self, loc: Locator, anc: Anchor) -> str:
        path = loc.data.get("path", "")
        line = int(loc.data.get("line", 1))
        commit = str(anc.data.get("commit", loc.data.get("commit", "")))
        short_sha = commit[:7] if commit else "HEAD"
        return f"{path}:{line}@{short_sha}"

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        commit = str(anc.data.get("commit") or self.vcs.head(src))
        rel_path = str(loc.data["path"])
        full = self.vcs.show(src, commit, rel_path)
        line = int(loc.data.get("line", 1))
        line_end = int(loc.data.get("line_end", line))
        snippet = _slice_lines(full, line, line_end)
        return full, snippet

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        requested = str(loc.data.get("commit") or "").strip()
        commit = self.vcs.head(src, requested) if requested else self.vcs.head(src)
        rel_path = str(loc.data["path"])
        full = self.vcs.show(src, commit, rel_path)
        line = int(loc.data.get("line", 1))
        line_end = int(loc.data.get("line_end", line))
        snippet = _slice_lines(full, line, line_end)
        blob = self.vcs.blob_sha(src, commit, rel_path)
        return Anchor(
            kind=self.kind,
            data={
                "commit": commit,
                "blob_sha": blob,
                "sha256": _sha256_text(snippet),
            },
        )

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        rel_path = str(loc.data["path"])
        line = int(loc.data.get("line", 1))
        line_end = int(loc.data.get("line_end", line))
        expected_sha = str(anc.data.get("sha256", ""))
        try:
            tip = self.vcs.head(src)
            full_tip = self.vcs.show(src, tip, rel_path)
        except FileNotFoundError:
            return Drift(status=DriftStatus.GONE, detail=f"{rel_path} not found at {src.main_branch or 'HEAD'}")
        except RuntimeError as exc:
            return Drift(status=DriftStatus.GONE, detail=str(exc))

        cur_snippet = _slice_lines(full_tip, line, line_end)
        if _sha256_text(cur_snippet) == expected_sha:
            return Drift(status=DriftStatus.SAME, detail="unchanged")

        # Search for identical block at different line numbers (moved).
        tip_lines = full_tip.replace("\r\n", "\n").split("\n")
        span = max(1, line_end - line + 1)
        for idx in range(0, max(0, len(tip_lines) - span + 1)):
            candidate = "\n".join(tip_lines[idx : idx + span])
            if _sha256_text(candidate) == expected_sha:
                new_loc = Locator(
                    kind=self.kind,
                    data={**loc.data, "line": idx + 1, "line_end": idx + span},
                )
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"moved from line {line} to {idx + 1}",
                    new_locator=new_loc,
                    new_anchor=Anchor(
                        kind=self.kind,
                        data={
                            "commit": tip,
                            "blob_sha": self.vcs.blob_sha(src, tip, rel_path),
                            "sha256": expected_sha,
                        },
                    ),
                )

        return Drift(status=DriftStatus.CHANGED, detail=f"content differs at {rel_path}:{line}")

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        commit = str(anc.data.get("commit", ""))
        if not commit:
            return False
        return self.vcs.is_ancestor(src, commit, src.main_branch)

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        rel_path = str(loc.data.get("path", ""))
        allow_list = src.settings.get("allow_extensions")
        allow_set = (
            frozenset(e.lower() for e in allow_list)
            if allow_list
            else DEFAULT_CODE_ALLOW_EXTENSIONS
        )
        ok, reason = check_cache_path_admission(rel_path, allow_set)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:code:{rel_path}", reason="ok")
